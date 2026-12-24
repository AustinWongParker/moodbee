"""What's buzzing: where people's public check-ins came from, roughly, for the map at /buzzing.

GET /api/buzzing?scope=local|country|global&hours=24|168

Privacy, because notes are shown to other users:
- Only check-ins the owner marked public (MoodEntry.is_public), from users with an area.
- Locations are coarsened here, never in the browser: rounded to a 0.1° grid (about 11 km), then moved by a
  small jitter that is fixed for each check-in (an HMAC of its id), so markers don't stack and reloading
  doesn't move them. Averaging many check-ins only finds the grid square, which is already public.
- The response has no email, user id or check-in id, and times are rounded to 5 minutes.
- At most MAX_POINTS points, the most recent first.

How busy it is (`heat`) and hives (`hives`) are counted here from every check-in in the window, not only the
points sent, because points carry no user id on purpose:
- Heat: honeycomb hexagons in Web Mercator (so they look regular on the map) at a few sizes, HEAT_SIZES
  degrees across at the equator; the page draws the size that suits its zoom. Each cell counts check-ins and
  distinct users. A cell with fewer than HEAT_MIN_BEES users is left out, so one person's spot never lights up.
- Hives: a town or city (the same "Austin, Texas" place each point already shows, plus the country) where more
  than HIVE_MIN_BEES - 1 different users shared a check-in in the window. Grouping by place rather than by
  hexagon keeps a city's hive in one piece whatever the zoom, area or grid lines, and gives it a name. A hive
  sits at the average of its users' 0.1° grid points and has counts, the average mood, the mood mix and the
  latest few notes, which the map already shows on each face. Each point says which hive it is in, if any.
- Both are counted on the 0.1° grid point, never the exact place.
- Quiet squares: a point from a 0.1° square where fewer than SPARSE_MIN_BEES different users checked in during
  the window is placed in its SPARSE_GRID square instead (about 110 km across, at its centre with a wider
  jitter), so someone alone in a rural square can't be pinned to it.

The answer is the same for everyone who asks for the same area and window, so it is kept for a minute
(app/cache.py) and only the viewer's own area is added to it afterwards.
"""
import math
import hashlib
import hmac
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, jsonify, request

from .. import cache
from ..auth import current_user, login_required
from ..extensions import limiter
from ..models import EVENT_SCOPES, MOODS, MoodEntry, User, db, utcnow

bp = Blueprint("buzzing", __name__, url_prefix="/api/buzzing")

HOURS = (24, 168)            # last day, last week
MAX_POINTS = 500             # most points one response returns
SCAN_LIMIT = 20000           # most rows read before sorting by time (keeps a busy week cheap)
GRID = 0.1                   # degrees; the coarse grid every point snaps to
JITTER = 0.04                # degrees; at most this far from the grid point, in each direction
NOTE_PREVIEW = 280           # characters of the note shown on the map
HEAT_SIZES = (0.5, 1, 2, 4, 8)  # degrees across (at the equator) of each size of heat hexagon
HEAT_MIN_BEES = 3            # a heat cell needs at least this many different users to be shown
HIVE_MIN_BEES = 11           # a hive needs more than 10 different users
HIVE_NOTES = 5               # latest notes shown when a hive is opened
SPARSE_MIN_BEES = 3          # fewer different users than this in a 0.1° square: place its points coarser
SPARSE_GRID = 1.0            # degrees; the square those points are placed in instead
SPARSE_JITTER = 0.4          # degrees; their jitter around that square's centre
# When each check-in was felt, roughly, in the user's own time zone (see estimated_time).
SLOT_TIMES = {"morning": time(9), "afternoon": time(15), "night": time(21)}


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


def grid_point(latitude: float, longitude: float) -> tuple[float, float]:
    """A place snapped to the GRID: the most anything here knows about where someone is."""
    return round(round(latitude / GRID) * GRID, 1), round(round(longitude / GRID) * GRID, 1)


def _jitter(entry_id: int, secret: str, size: float) -> tuple[float, float]:
    """A stable offset of at most size degrees in each direction, the same every time for one check-in."""
    digest = hmac.new(secret.encode(), f"buzzing:{entry_id}".encode(), hashlib.sha256).digest()
    jx = (int.from_bytes(digest[:4], "big") / 0xFFFFFFFF * 2 - 1) * size
    jy = (int.from_bytes(digest[4:8], "big") / 0xFFFFFFFF * 2 - 1) * size
    return jy, jx


def _place(lat: float, lon: float) -> tuple[float, float]:
    lat, lon = round(lat, 3), round(lon, 3)
    return max(-85.0, min(85.0, lat)), round(((lon + 180) % 360) - 180, 3)


def coarse_point(entry_id: int, latitude: float, longitude: float, secret: str) -> tuple[float, float]:
    """The rough spot shown on the map: snapped to GRID, then a stable jitter of at most JITTER."""
    jy, jx = _jitter(entry_id, secret, JITTER)
    glat, glon = grid_point(latitude, longitude)
    return _place(glat + jy, glon + jx)


def sparse_point(entry_id: int, latitude: float, longitude: float, secret: str) -> tuple[float, float]:
    """The spot for a check-in from a quiet square: the centre of its SPARSE_GRID square (worked out from the
    0.1° grid point, never the exact place), then a stable jitter of at most SPARSE_JITTER."""
    jy, jx = _jitter(entry_id, secret, SPARSE_JITTER)
    glat, glon = grid_point(latitude, longitude)
    clat = (math.floor(glat / SPARSE_GRID) + 0.5) * SPARSE_GRID
    clon = (math.floor(glon / SPARSE_GRID) + 0.5) * SPARSE_GRID
    return _place(clat + jy, clon + jx)


# --- Heat: a honeycomb of pointy-top hexagons in Web Mercator (x = longitude, y = Mercator y, both radians) ---

SQRT3 = math.sqrt(3)


def _mercator(lat: float, lon: float) -> tuple[float, float]:
    lat = max(-85.0, min(85.0, lat))
    return math.radians(lon), math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def _unmercator(x: float, y: float) -> tuple[float, float]:
    return math.degrees(2 * math.atan(math.exp(y)) - math.pi / 2), math.degrees(x)


def hex_cell(lat: float, lon: float, size: float) -> tuple[int, int]:
    """Axial (q, r) of the hexagon holding a place; size is degrees between neighbouring centres at the equator."""
    radius = math.radians(size) / SQRT3
    x, y = _mercator(lat, lon)
    q = (SQRT3 / 3 * x - y / 3) / radius
    r = (2 / 3 * y) / radius
    # Round cube coordinates to the nearest hexagon.
    cx, cz = q, r
    cy = -cx - cz
    rx, ry, rz = round(cx), round(cy), round(cz)
    dx, dy, dz = abs(rx - cx), abs(ry - cy), abs(rz - cz)
    if dx > dy and dx > dz:
        rx = -ry - rz
    elif dy <= dz:
        rz = -rx - ry
    return int(rx), int(rz)


def hex_ring(q: int, r: int, size: float) -> list[list[float]]:
    """The six corners of a hexagon as [lat, lon], ready for the map."""
    radius = math.radians(size) / SQRT3
    x = radius * SQRT3 * (q + r / 2)
    y = radius * 1.5 * r
    ring = []
    for i in range(6):
        angle = math.radians(60 * i - 30)
        lat, lon = _unmercator(x + radius * math.cos(angle), y + radius * math.sin(angle))
        ring.append([round(lat, 3), round(lon, 3)])
    return ring


def squares(found) -> dict[tuple[float, float], dict]:
    """Check-ins and different users in each 0.1° grid square: {grid point: {"checkins": n, "users": {ids}}}."""
    out: dict[tuple[float, float], dict] = {}
    for _moment, row in found:
        square = out.setdefault(grid_point(row.latitude, row.longitude), {"checkins": 0, "users": set()})
        square["checkins"] += 1
        square["users"].add(row.user_id)
    return out


def heat_levels(by_square) -> list[dict]:
    """For each size in HEAT_SIZES, the hexagons with at least HEAT_MIN_BEES users: check-ins and users in each.
    by_square is squares(found): every check-in is counted on its grid point, so each point is placed once."""
    levels = []
    for size in HEAT_SIZES:
        cells: dict[tuple[int, int], dict] = {}
        for point, square in by_square.items():
            cell = cells.setdefault(hex_cell(*point, size), {"checkins": 0, "users": set()})
            cell["checkins"] += square["checkins"]
            cell["users"] |= square["users"]
        levels.append({
            "size": size,
            "cells": [
                {"ring": hex_ring(q, r, size), "checkins": c["checkins"], "bees": len(c["users"])}
                for (q, r), c in sorted(cells.items()) if len(c["users"]) >= HEAT_MIN_BEES
            ],
        })
    return levels


# --- Hives ---

def hive_key(owner) -> tuple[str, str]:
    return rough_place(owner), owner.country_code or ""


def preview(note: str) -> str:
    note = note.strip()
    return note[:NOTE_PREVIEW - 1].rstrip() + "…" if len(note) > NOTE_PREVIEW else note


def find_hives(found, now, notes_of) -> tuple[list[dict], dict]:
    """Places with at least HIVE_MIN_BEES different users, busiest first, and {hive_key: hive id}.
    found: [(moment, row)] newest first. notes_of(entry ids) gives {id: note} for the latest notes."""
    groups: dict[tuple[str, str], list] = {}
    for item in found:
        groups.setdefault(hive_key(item[1]), []).append(item)
    hives = []
    for key, rows in groups.items():
        owners = {row.user_id: row for _m, row in rows}
        if len(owners) < HIVE_MIN_BEES:
            continue
        spots = [grid_point(o.latitude, o.longitude) for o in owners.values()]
        moods = [row.mood for _m, row in rows]
        average = sum(moods) / len(moods)
        # Newest first, as found is sorted. A few spare, in case some notes are only spaces.
        latest = [(m, row) for m, row in rows if row.has_note][:HIVE_NOTES * 3]
        texts = notes_of([row.entry_id for _m, row in latest])
        notes = []
        for moment, row in latest:
            note = preview(texts.get(row.entry_id, ""))
            if not note:
                continue
            notes.append({"mood": row.mood, "face": f"{MOODS[row.mood]}{row.mood}", "slot": row.slot,
                          "note": note, "minutes_ago": int((now - moment).total_seconds() // 300) * 5,
                          "simulated": row.is_bot})
            if len(notes) == HIVE_NOTES:
                break
        hives.append({
            "key": key,
            "place": key[0],
            "country_code": key[1] or None,
            "lat": round(sum(s[0] for s in spots) / len(spots), 2),
            "lon": round(sum(s[1] for s in spots) / len(spots), 2),
            "bees": len(owners),
            "checkins": len(rows),
            "mood": round(average, 1),
            "face": f"{MOODS[round(average)]}{round(average)}",
            "mix": {str(m): moods.count(m) for m in MOODS},
            "notes": notes,
            "simulated_bees": sum(1 for o in owners.values() if o.is_bot),
        })
    hives.sort(key=lambda h: (-h["bees"], h["place"]))
    ids = {}
    for i, hive in enumerate(hives):
        ids[hive.pop("key")] = i
        hive["id"] = i
    return hives, ids


def estimated_time(entry: MoodEntry, user: User) -> datetime:
    """When a check-in happened (naive UTC): when it was saved, but never later than its slot's usual time.

    Saving tonight's check-in at 7pm counts as 7pm; filling in yesterday morning today counts as yesterday 9am."""
    try:
        tz = ZoneInfo(user.timezone or "UTC")
    except (KeyError, ValueError):
        tz = ZoneInfo("UTC")
    slot_local = datetime.combine(entry.date, SLOT_TIMES.get(entry.slot, time(12)), tzinfo=tz)
    slot_utc = slot_local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    return min(slot_utc, entry.created_at)


def rough_place(user) -> str:
    """City and region (or country), never more: "Austin, Texas"."""
    city = (user.place_name or "").split(",")[0].strip()
    parts = [p for p in (city, user.region or user.country_name) if p]
    if len(parts) == 2 and parts[0] == parts[1]:
        parts = parts[:1]
    return ", ".join(parts) or "Somewhere"


def viewer_area(user: User) -> dict | None:
    if user.latitude is None:
        return None
    return {"latitude": user.latitude, "longitude": user.longitude, "region": user.region,
            "country_code": user.country_code, "country_name": user.country_name}


@bp.get("")
@login_required
@limiter.limit("60 per minute", key_func=_user_key)
def buzzing():
    user = current_user()
    scope = request.args.get("scope", "global")
    if scope not in EVENT_SCOPES:
        return jsonify(error="scope must be local, country or global."), 400
    try:
        hours = int(request.args.get("hours", 24))
    except ValueError:
        hours = 0
    if hours not in HOURS:
        return jsonify(error="hours must be 24 or 168."), 400

    if scope == "local":
        if not (user.region and user.country_code):
            return jsonify(error="Set your area in Settings to see your region."), 400
        area = (user.country_code, user.region)
    elif scope == "country":
        if not user.country_code:
            return jsonify(error="Set your area in Settings to see your country."), 400
        area = (user.country_code,)
    else:
        area = ()
    data = cache.cached(("buzzing", scope, hours, area), lambda: build(scope, hours, area))
    return jsonify(scope=scope, hours=hours, viewer=viewer_area(user), **data)


# Only what the map needs: no email, and the note text is read later, only for the check-ins that are shown.
COLUMNS = (
    MoodEntry.id.label("entry_id"), MoodEntry.date, MoodEntry.slot, MoodEntry.mood, MoodEntry.created_at,
    (MoodEntry.note != "").label("has_note"),
    User.id.label("user_id"), User.latitude, User.longitude, User.place_name, User.region, User.country_code,
    User.country_name, User.timezone, User.is_bot,
)


def _notes(ids) -> dict[int, str]:
    if not ids:
        return {}
    return dict(db.session.execute(db.select(MoodEntry.id, MoodEntry.note).where(MoodEntry.id.in_(ids))).all())


def build(scope: str, hours: int, area: tuple) -> dict:
    """Everything the map shows for one area and window, the same for every viewer."""
    query = (
        db.select(*COLUMNS)
        .join(User, MoodEntry.user_id == User.id)
        .where(MoodEntry.is_public.is_(True), User.latitude.is_not(None), User.longitude.is_not(None))
    )
    if scope == "local":
        query = query.where(User.country_code == area[0], User.region == area[1])
    elif scope == "country":
        query = query.where(User.country_code == area[0])

    now = utcnow()
    since = now - timedelta(hours=hours)
    # Local dates run up to 14 hours ahead of UTC and 12 behind: take a day either side, then check exactly.
    first_day = (since - timedelta(days=1)).date()
    query = query.where(MoodEntry.date >= first_day).order_by(MoodEntry.date.desc()).limit(SCAN_LIMIT)

    found = []
    for row in db.session.execute(query):
        moment = estimated_time(row, row)
        if since <= moment <= now:
            found.append((moment, row))
    found.sort(key=lambda item: item[0], reverse=True)
    total = len(found)

    by_square = squares(found)
    hives, hive_ids = find_hives(found, now, _notes)
    secret = current_app.config["SECRET_KEY"]
    shown = found[:MAX_POINTS]
    texts = _notes([row.entry_id for _m, row in shown if row.has_note])
    points = []
    for moment, row in shown:
        if len(by_square[grid_point(row.latitude, row.longitude)]["users"]) >= SPARSE_MIN_BEES:
            lat, lon = coarse_point(row.entry_id, row.latitude, row.longitude, secret)
        else:
            lat, lon = sparse_point(row.entry_id, row.latitude, row.longitude, secret)
        points.append({
            "lat": lat,
            "lon": lon,
            "mood": row.mood,
            "face": f"{MOODS[row.mood]}{row.mood}",
            "slot": row.slot,
            "note": preview(texts.get(row.entry_id, "")),
            "minutes_ago": int((now - moment).total_seconds() // 300) * 5,
            "place": rough_place(row),
            "region": row.region,
            "country_code": row.country_code,
            "simulated": row.is_bot,
            "hive": hive_ids.get(hive_key(row)),
        })

    return dict(
        points=points,
        total=total,
        capped=total > len(points),
        limit=MAX_POINTS,
        simulated=sum(1 for p in points if p["simulated"]),
        heat={"min_bees": HEAT_MIN_BEES, "levels": heat_levels(by_square)},
        hives=hives,
        hive_min_bees=HIVE_MIN_BEES,
    )
