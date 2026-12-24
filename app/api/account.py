"""The signed-in user's own account.

GET    /api/me          profile
PATCH  /api/me          {timezone?, ai_summary_opt_in?, animations_off?, location?: <a place from /api/insights/places,
                        sent back unchanged with its signature> | {latitude, longitude} (from the device) | null}
DELETE /api/me          {confirm: true}  deletes the account and all of its data
GET    /api/me/export   everything we hold about the user, as JSON (sign-ins listed without their tokens)
"""
import hashlib
import hmac
import json
import time
from zoneinfo import available_timezones

from flask import Blueprint, current_app, jsonify, request

from ..auth import current_user, login_required, set_session_cookie, uses_bearer
from ..extensions import limiter
from ..models import AiSummary, AuthToken, DailyWeather, MoodEntry, Tag, db, utcnow
from .auth import forget_sign_in_data

bp = Blueprint("account", __name__, url_prefix="/api/me")

TIMEZONES = frozenset(available_timezones())  # reading them from disk is slow: once, when the server starts
PLACE_FIELDS = ("latitude", "longitude", "place_name", "region", "country_code", "country_name")
PLACE_SIGNATURE_SECONDS = 2 * 60 * 60  # a search result can be picked for this long


def _place_mac(place: dict, expires: int) -> str:
    values = [place.get(f) for f in PLACE_FIELDS]
    values[:2] = [float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v for v in values[:2]]
    message = json.dumps([expires, *values], separators=(",", ":"))
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, b"place:" + message.encode(), hashlib.sha256).hexdigest()


def sign_place(place: dict) -> str:
    """A signature over a place search result's area fields, so PATCH /api/me can tell it came from the search."""
    expires = int(time.time()) + PLACE_SIGNATURE_SECONDS
    return f"{expires}.{_place_mac(place, expires)}"


def place_signature_ok(place: dict, signature) -> bool:
    if not isinstance(signature, str) or "." not in signature:
        return False
    expires, _, mac = signature.partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return hmac.compare_digest(mac, _place_mac(place, int(expires)))


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


def _iso(moment):
    return moment.isoformat() + "Z" if moment else None


def round_coordinate(value, limit: float) -> float | None:
    """Round to 2 decimals (about 1 km): we never keep a precise location."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not -limit <= value <= limit:
        return None
    return round(float(value), 2)


@bp.get("")
@login_required
def me():
    return jsonify(user=current_user().to_dict())


@bp.patch("")
@login_required
@limiter.limit("30 per hour", key_func=_user_key)  # each change of area makes weather be fetched again
def update_me():
    user = current_user()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Send a JSON object."), 400

    if "timezone" in data:
        tz = data["timezone"]
        if not isinstance(tz, str) or tz not in TIMEZONES:
            return jsonify(error="Unknown time zone."), 400
        user.timezone = tz
    if "ai_summary_opt_in" in data:
        if not isinstance(data["ai_summary_opt_in"], bool):
            return jsonify(error="ai_summary_opt_in must be true or false."), 400
        user.ai_summary_opt_in = data["ai_summary_opt_in"]
    if "animations_off" in data:
        if not isinstance(data["animations_off"], bool):
            return jsonify(error="animations_off must be true or false."), 400
        user.animations_off = data["animations_off"]
    if "location" in data:
        loc = data["location"]
        old_place = (user.latitude, user.longitude)
        if loc is None:
            user.latitude = user.longitude = user.place_name = None
            user.region = user.country_code = user.country_name = None
        else:
            if not isinstance(loc, dict):
                return jsonify(error="location must be an object or null."), 400
            lat = round_coordinate(loc.get("latitude"), 90)
            lon = round_coordinate(loc.get("longitude"), 180)
            if lat is None or lon is None:
                return jsonify(error="latitude and longitude must be numbers in range."), 400
            # The area's name is shown to everyone, so it must be one the place search gave this server.
            # Without one (the device's own location) only the rounded coordinates are kept.
            named = any(loc.get(f) is not None for f in PLACE_FIELDS[2:])
            if named:
                fields = {f: loc.get(f) for f in PLACE_FIELDS}
                if not place_signature_ok(fields, loc.get("signature")):
                    return jsonify(error="That place couldn't be checked. Search for your town again and pick it "
                                         "from the list."), 400
                user.latitude, user.longitude = lat, lon
                user.place_name = fields["place_name"] or None
                user.region = fields["region"] or None
                user.country_code = fields["country_code"] or None
                user.country_name = fields["country_name"] or None
            else:
                user.latitude, user.longitude = lat, lon
                # No name: a name made from the coordinates would show them to everyone on the map.
                user.place_name = None
                user.region = user.country_code = user.country_name = None
        if (user.latitude, user.longitude) != old_place:
            # Cached weather belongs to the old area; any client (web or phone app) gets fresh weather.
            db.session.execute(db.delete(DailyWeather).where(DailyWeather.user_id == user.id))
    db.session.commit()
    return jsonify(user=user.to_dict())


@bp.delete("")
@login_required
def delete_me():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.get("confirm") is not True:
        return jsonify(error='To delete your account, send {"confirm": true}.'), 400
    user = current_user()
    forget_sign_in_data(user.email)
    db.session.delete(user)
    db.session.commit()
    response = jsonify(ok=True)
    return response if uses_bearer() else set_session_cookie(response, None)


@bp.get("/export")
@login_required
def export():
    user = current_user()

    def rows(model, order):
        return db.session.execute(db.select(model).where(model.user_id == user.id).order_by(*order)).scalars().all()

    sessions = [
        {"kind": t.kind, "label": t.label, "created_at": _iso(t.created_at), "last_used_at": _iso(t.last_used_at),
         "expires_at": _iso(t.expires_at)}
        for t in rows(AuthToken, (AuthToken.created_at,))
    ]
    data = {
        "exported_at": utcnow().isoformat() + "Z",
        "user": {**user.to_dict(), "last_login_at": _iso(user.last_login_at)},
        "sessions": sessions,
        "entries": [e.to_dict() for e in rows(MoodEntry, (MoodEntry.date, MoodEntry.slot))],
        "tags": [t.to_dict() for t in rows(Tag, (Tag.name,))],
        "weather": [w.to_dict() for w in rows(DailyWeather, (DailyWeather.date,))],
        "ai_summaries": [s.to_dict() for s in rows(AiSummary, (AiSummary.period_start,)) if s.text],
    }
    response = jsonify(data)
    response.headers["Content-Disposition"] = 'attachment; filename="moodbee-export.json"'
    return response
