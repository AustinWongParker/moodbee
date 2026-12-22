"""Who is signed in.

Two ways to be signed in, both backed by an `AuthToken` row (only its SHA-256 is stored):
- Web: an opaque token in the HttpOnly `mb_session` cookie.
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


def uses_bearer() -> bool:
    return "Authorization" in request.headers


def _load_token() -> AuthToken | None:
    if uses_bearer():
        raw, kind = bearer_from_request(), "bearer"
    else:
        raw, kind = request.cookies.get(SESSION_COOKIE), "web"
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
    secure = current_app.config["COOKIE_SECURE"]
    if raw is None:
        response.delete_cookie(SESSION_COOKIE, path="/", secure=secure, httponly=True, samesite="Lax")
    else:
        response.set_cookie(
            SESSION_COOKIE, raw, max_age=int(WEB_LIFETIME.total_seconds()), path="/",
            secure=secure, httponly=True, samesite="Lax",
        )
    return response
