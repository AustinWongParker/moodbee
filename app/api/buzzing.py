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
"""
import math
import hashlib
import hmac
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, jsonify, request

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
# When each check-in was felt, roughly, in the user's own time zone (see estimated_time).
SLOT_TIMES = {"morning": time(9), "afternoon": time(15), "night": time(21)}


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


def grid_point(latitude: float, longitude: float) -> tuple[float, float]:
    """A place snapped to the GRID: the most anything here knows about where someone is."""
    return round(round(latitude / GRID) * GRID, 1), round(round(longitude / GRID) * GRID, 1)


def coarse_point(entry_id: int, latitude: float, longitude: float, secret: str) -> tuple[float, float]:
    """The rough spot shown on the map: snapped to GRID, then a stable jitter of at most JITTER."""
    digest = hmac.new(secret.encode(), f"buzzing:{entry_id}".encode(), hashlib.sha256).digest()
    jx = (int.from_bytes(digest[:4], "big") / 0xFFFFFFFF * 2 - 1) * JITTER
    jy = (int.from_bytes(digest[4:8], "big") / 0xFFFFFFFF * 2 - 1) * JITTER
    glat, glon = grid_point(latitude, longitude)
    lat = round(glat + jy, 3)
    lon = round(glon + jx, 3)
    return max(-85.0, min(85.0, lat)), ((lon + 180) % 360) - 180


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


def heat_levels(found) -> list[dict]:
    """For each size in HEAT_SIZES, the hexagons with at least HEAT_MIN_BEES users: check-ins and users in each."""
    levels = []
    for size in HEAT_SIZES:
        cells: dict[tuple[int, int], dict] = {}
        for _moment, entry, owner in found:
            key = hex_cell(*grid_point(owner.latitude, owner.longitude), size)
            cell = cells.setdefault(key, {"checkins": 0, "users": set()})
            cell["checkins"] += 1
            cell["users"].add(owner.id)
        levels.append({
            "size": size,
            "cells": [
                {"ring": hex_ring(q, r, size), "checkins": c["checkins"], "bees": len(c["users"])}
                for (q, r), c in sorted(cells.items()) if len(c["users"]) >= HEAT_MIN_BEES
            ],
        })
    return levels


# --- Hives ---

def hive_key(owner: User) -> tuple[str, str]:
    return rough_place(owner), owner.country_code or ""


def find_hives(found, now) -> tuple[list[dict], dict]:
    """Places with at least HIVE_MIN_BEES different users, busiest first, and {hive_key: hive id}."""
    groups: dict[tuple[str, str], list] = {}
    for row in found:
        groups.setdefault(hive_key(row[2]), []).append(row)
    hives = []
    for key, rows in groups.items():
        owners = {owner.id: owner for _m, _e, owner in rows}
        if len(owners) < HIVE_MIN_BEES:
            continue
        spots = [grid_point(o.latitude, o.longitude) for o in owners.values()]
        moods = [entry.mood for _m, entry, _o in rows]
        average = sum(moods) / len(moods)
        notes = []
        for moment, entry, owner in rows:  # newest first, as found is sorted
            note = entry.note.strip()
            if not note:
                continue
            if len(note) > NOTE_PREVIEW:
                note = note[:NOTE_PREVIEW - 1].rstrip() + "…"
            notes.append({"mood": entry.mood, "face": f"{MOODS[entry.mood]}{entry.mood}", "slot": entry.slot,
                          "note": note, "minutes_ago": int((now - moment).total_seconds() // 300) * 5,
                          "simulated": owner.is_bot})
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


def rough_place(user: User) -> str:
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

    query = (
        db.select(MoodEntry, User)
        .join(User, MoodEntry.user_id == User.id)
        .where(MoodEntry.is_public.is_(True), User.latitude.is_not(None), User.longitude.is_not(None))
    )
    if scope == "local":
        if not (user.region and user.country_code):
            return jsonify(error="Set your area in Settings to see your region."), 400
        query = query.where(User.region == user.region, User.country_code == user.country_code)
    elif scope == "country":
        if not user.country_code:
            return jsonify(error="Set your area in Settings to see your country."), 400
        query = query.where(User.country_code == user.country_code)

    now = utcnow()
    since = now - timedelta(hours=hours)
    # Local dates run up to 14 hours ahead of UTC and 12 behind: take a day either side, then check exactly.
    first_day = (since - timedelta(days=1)).date()
    query = query.where(MoodEntry.date >= first_day).order_by(MoodEntry.date.desc()).limit(SCAN_LIMIT)

    found = []
    for entry, owner in db.session.execute(query):
        moment = estimated_time(entry, owner)
        if since <= moment <= now:
            found.append((moment, entry, owner))
    found.sort(key=lambda row: row[0], reverse=True)
    total = len(found)

    hives, hive_ids = find_hives(found, now)
    secret = current_app.config["SECRET_KEY"]
    points = []
    for moment, entry, owner in found[:MAX_POINTS]:
        lat, lon = coarse_point(entry.id, owner.latitude, owner.longitude, secret)
        note = entry.note.strip()
        if len(note) > NOTE_PREVIEW:
            note = note[:NOTE_PREVIEW - 1].rstrip() + "…"
        points.append({
            "lat": lat,
            "lon": lon,
            "mood": entry.mood,
            "face": f"{MOODS[entry.mood]}{entry.mood}",
            "slot": entry.slot,
            "note": note,
            "minutes_ago": int((now - moment).total_seconds() // 300) * 5,
            "place": rough_place(owner),
            "region": owner.region,
            "country_code": owner.country_code,
            "simulated": owner.is_bot,
            "hive": hive_ids.get(hive_key(owner)),
        })

    return jsonify(
        scope=scope,
        hours=hours,
        viewer=viewer_area(user),
        points=points,
        total=total,
        capped=total > len(points),
        limit=MAX_POINTS,
        simulated=sum(1 for p in points if p["simulated"]),
        heat={"min_bees": HEAT_MIN_BEES, "levels": heat_levels(found)},
        hives=hives,
        hive_min_bees=HIVE_MIN_BEES,
    )
