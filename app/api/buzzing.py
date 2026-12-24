"""What's buzzing: where people's public check-ins came from, roughly, for the map at /buzzing.

GET /api/buzzing?scope=local|country|global&hours=24|168

Privacy, because notes are shown to other users:
- Only check-ins the owner marked public (MoodEntry.is_public), from users with an area.
- Locations are coarsened here, never in the browser: rounded to a 0.1° grid (about 11 km), then moved by a
  small jitter that is fixed for each check-in (an HMAC of its id), so markers don't stack and reloading
  doesn't move them. Averaging many check-ins only finds the grid square, which is already public.
- The response has no email, user id or check-in id, and times are rounded to 5 minutes.
- At most MAX_POINTS points, the most recent first.
"""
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
# When each check-in was felt, roughly, in the user's own time zone (see estimated_time).
SLOT_TIMES = {"morning": time(9), "afternoon": time(15), "night": time(21)}


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


def coarse_point(entry_id: int, latitude: float, longitude: float, secret: str) -> tuple[float, float]:
    """The rough spot shown on the map: snapped to GRID, then a stable jitter of at most JITTER."""
    digest = hmac.new(secret.encode(), f"buzzing:{entry_id}".encode(), hashlib.sha256).digest()
    jx = (int.from_bytes(digest[:4], "big") / 0xFFFFFFFF * 2 - 1) * JITTER
    jy = (int.from_bytes(digest[4:8], "big") / 0xFFFFFFFF * 2 - 1) * JITTER
    lat = round(round(latitude / GRID) * GRID + jy, 3)
    lon = round(round(longitude / GRID) * GRID + jx, 3)
    return max(-85.0, min(85.0, lat)), ((lon + 180) % 360) - 180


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
    )
