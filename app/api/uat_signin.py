"""Test-only sign-in shortcut, so pages can be tried on UAT without fetching a code.

POST /api/uat/sign-in   {email?}   signs this browser in as that account (default tester@uat.test),
                                   creating it if needed. A new account gets Austin, Texas as its area.

It answers 404, as if it did not exist, unless all of these hold:
- MOODBEE_ENV is dev or uat (Render runs production, see render.yaml),
- no DATABASE_URL is set (so it never touches a hosted database),
- the request comes from this computer (127.0.0.1 or ::1). Outside production no proxy rewrites that address.
"""
import ipaddress
import os
import re

from flask import Blueprint, abort, current_app, jsonify, request

from ..auth import issue_token, set_session_cookie
from ..models import User, db, seed_starter_tags, utcnow

bp = Blueprint("uat_signin", __name__, url_prefix="/api/uat")

DEFAULT_EMAIL = "tester@uat.test"
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,63}$")
AUSTIN = {"latitude": 30.27, "longitude": -97.74, "place_name": "Austin, Texas, United States",
          "region": "Texas", "country_code": "US", "country_name": "United States", "timezone": "America/Chicago"}


def shortcut_allowed() -> bool:
    if current_app.config["MOODBEE_ENV"] not in ("dev", "uat"):
        return False
    if os.environ.get("DATABASE_URL", "").strip():
        return False
    try:
        return ipaddress.ip_address(request.remote_addr or "").is_loopback
    except ValueError:
        return False


@bp.get("/sign-in")
def available():
    """Whether the sign-in page should offer the shortcut."""
    if not shortcut_allowed():
        abort(404)
    return jsonify(available=True, email=DEFAULT_EMAIL)


@bp.post("/sign-in")
def sign_in():
    if not shortcut_allowed():
        abort(404)
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or DEFAULT_EMAIL).strip().lower()
    if len(email) > 254 or not EMAIL.match(email):
        return jsonify(error="Enter an email address, or leave it empty for the test account."), 400

    user = db.session.execute(db.select(User).where(User.email == email)).scalar_one_or_none()
    created = user is None
    if created:
        user = User(email=email, **AUSTIN)
        seed_starter_tags(user)
        db.session.add(user)
        db.session.flush()
    if user.is_bot:
        return jsonify(error="That's a simulated bee. Use another email."), 400
    user.last_login_at = utcnow()
    raw = issue_token(user, "web", label="UAT sign-in shortcut")
    db.session.commit()
    return set_session_cookie(jsonify(user=user.to_dict(), created=created), raw)
