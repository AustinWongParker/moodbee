"""Who is signed in.

Two ways to be signed in, both backed by an `AuthToken` row (only its SHA-256 is stored):
- Web: an opaque token in the HttpOnly `mb_session` cookie (`__Host-mb_session` in production: the browser then
  only accepts it over https, for the whole site, from this exact host). While a session is in use its expiry
  slides forward, and the cookie is sent again with the new expiry.
- Phone app: `Authorization: Bearer <token>`.

Use in API routes:

    from app.auth import login_required, current_user

    @bp.get("/things")
    @login_required
    def things():
        user = current_user()
"""
import hashlib
import secrets
from datetime import timedelta
from functools import wraps

from flask import current_app, g, jsonify, request

from .models import AuthToken, User, db, utcnow

SESSION_COOKIE = "mb_session"
PRODUCTION_SESSION_COOKIE = "__Host-mb_session"
WEB_LIFETIME = timedelta(days=30)
BEARER_LIFETIME = timedelta(days=180)
TOUCH_EVERY = timedelta(minutes=10)  # how often last_used_at / sliding expiry is written


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def bearer_from_request() -> str | None:
    header = request.headers.get("Authorization", "")
    if header[:7].lower() == "bearer ":
        return header[7:].strip() or None
    return None


def session_cookie_name() -> str:
    return PRODUCTION_SESSION_COOKIE if current_app.config["MOODBEE_ENV"] == "production" else SESSION_COOKIE


def uses_bearer() -> bool:
    return "Authorization" in request.headers


def _load_token() -> AuthToken | None:
    if uses_bearer():
        raw, kind = bearer_from_request(), "bearer"
    else:
        raw, kind = request.cookies.get(session_cookie_name()), "web"
    if not raw or len(raw) > 200:
        return None
    token = db.session.execute(
        db.select(AuthToken).where(AuthToken.token_hash == hash_token(raw), AuthToken.kind == kind)
    ).scalar_one_or_none()
    if token is None:
        return None
    now = utcnow()
    if token.expires_at <= now:
        db.session.delete(token)
        db.session.commit()
        return None
    if now - token.last_used_at > TOUCH_EVERY:
        token.last_used_at = now
        if kind == "web":
            token.expires_at = now + WEB_LIFETIME  # sliding expiry while in use
            g.refresh_session_cookie = raw         # refresh_session_cookie() sends the cookie again
        db.session.commit()
    return token


def current_token() -> AuthToken | None:
    if "auth_token" not in g:
        g.auth_token = _load_token()
    return g.auth_token


def current_user() -> User | None:
    token = current_token()
    return token.user if token else None


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if current_user() is None:
            return jsonify(error="Please sign in."), 401
        return view(*args, **kwargs)
    return wrapper


def issue_token(user: User, kind: str, label: str | None = None) -> str:
    """Create a session or bearer token and return the raw value (shown once, never stored)."""
    raw = secrets.token_urlsafe(32)
    lifetime = WEB_LIFETIME if kind == "web" else BEARER_LIFETIME
    now = utcnow()
    db.session.add(AuthToken(
        user=user, kind=kind, token_hash=hash_token(raw), label=(label or "")[:120] or None,
        created_at=now, last_used_at=now, expires_at=now + lifetime,
    ))
    return raw


def set_session_cookie(response, raw: str | None):
    name = session_cookie_name()
    secure = current_app.config["COOKIE_SECURE"] or name.startswith("__Host-")
    if raw is None:
        response.delete_cookie(name, path="/", secure=secure, httponly=True, samesite="Lax")
    else:
        response.set_cookie(
            name, raw, max_age=int(WEB_LIFETIME.total_seconds()), path="/",
            secure=secure, httponly=True, samesite="Lax",
        )
    return response


def refresh_session_cookie(response):
    """after_request hook: when this request slid the session's expiry forward, send the cookie again with the
    new expiry, unless the response already sets or clears it (sign-in, sign-out)."""
    raw = g.pop("refresh_session_cookie", None)
    if raw is None:
        return response
    name = session_cookie_name()
    if any(h.startswith(f"{name}=") for h in response.headers.getlist("Set-Cookie")):
        return response
    token = g.get("auth_token")
    if token is None or token not in db.session or token.expires_at <= utcnow():
        return response  # revoked during this request
    return set_session_cookie(response, raw)
