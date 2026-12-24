"""The signed-in user's own account.

GET    /api/me          profile
PATCH  /api/me          {timezone?, ai_summary_opt_in?, animations_off?, location?: {latitude, longitude, place_name,
                        region?, country_code?, country_name?} | null}
DELETE /api/me          {confirm: true}  deletes the account and all of its data
GET    /api/me/export   everything we hold about the user, as JSON (sign-ins listed without their tokens)
"""
import re
from zoneinfo import available_timezones

from flask import Blueprint, jsonify, request

from ..auth import current_user, login_required, set_session_cookie, uses_bearer
from ..extensions import limiter
from ..models import AiSummary, AuthToken, DailyWeather, MoodEntry, Tag, db, utcnow
from .auth import forget_sign_in_data

bp = Blueprint("account", __name__, url_prefix="/api/me")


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
        if not isinstance(tz, str) or tz not in available_timezones():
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
            place = loc.get("place_name")
            if lat is None or lon is None:
                return jsonify(error="latitude and longitude must be numbers in range."), 400
            if place is not None and (not isinstance(place, str) or len(place) > 120):
                return jsonify(error="place_name must be text up to 120 characters."), 400
            region, code, country = loc.get("region"), loc.get("country_code"), loc.get("country_name")
            for value in (region, country):
                if value is not None and (not isinstance(value, str) or len(value) > 120):
                    return jsonify(error="region and country_name must be text up to 120 characters."), 400
            if code is not None and (not isinstance(code, str) or not re.fullmatch(r"[A-Za-z]{2}", code)):
                return jsonify(error="country_code must be two letters."), 400
            user.latitude, user.longitude = lat, lon
            user.place_name = place.strip() if place else None
            user.region = region.strip() or None if region else None
            user.country_code = code.upper() if code else None
            user.country_name = country.strip() or None if country else None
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
