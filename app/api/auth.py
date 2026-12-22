"""Passwordless sign-in: email -> 6-digit code -> signed in.

POST /api/auth/start   {email}                  always answers the same, whether or not the account exists
POST /api/auth/verify  {email, code, timezone?} creates the account if new, then signs in
     Web: sets the HttpOnly session cookie (a fresh one: any old session in this browser is revoked).
     Phone app: send header `X-Moodbee-Client: app` (optionally {label}) and get {token} back for
     `Authorization: Bearer <token>`.
POST /api/auth/signout             ends this session / revokes this token
POST /api/auth/signout-everywhere  ends every session and token of this account
GET  /api/auth/session              {user} or {user: null}
GET  /api/auth/csrf                the CSRF token (also readable from the mb_csrf cookie)

Limits. The per-IP and short per-email limits below live in memory, so a restart clears them. These live in the
database (`SignInEvent`, keyed by an HMAC of the email, never the email or IP) and survive restarts:
- at most CODES_PER_DAY codes sent to one address in 24 hours,
- at most FAILS_PER_DAY wrong codes for one address in 24 hours, across every code sent (a right code clears them),
- at most SIGNIN_EMAIL_DAILY_CAP sign-in emails for the whole site in 24 hours (cost and sender reputation).
"""
import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta
from zoneinfo import ZoneInfo, available_timezones

from flask import Blueprint, current_app, jsonify, request

from .. import mail
from ..auth import current_token, current_user, issue_token, login_required, set_session_cookie, uses_bearer
from ..extensions import limiter
from ..models import AuthToken, LoginCode, SignInEvent, User, db, seed_starter_tags, utcnow
from ..security import APP_CLIENT_HEADER, csrf_token

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

CODE_LIFETIME = timedelta(minutes=10)
MAX_ATTEMPTS = 5              # wrong tries per code
CODES_PER_DAY = 10            # codes sent per address per 24 hours
FAILS_PER_DAY = 15            # wrong codes per address per 24 hours, across all its codes
DEFAULT_EMAIL_DAILY_CAP = 100  # sign-in emails per 24 hours for the whole site (Resend's free plan: 100 a day)
DAY = timedelta(hours=24)
# Plain addresses only: letters, digits and . _ % + ' - before the @, and a normal domain name after it.
EMAIL_RE = re.compile(
    r"^[a-z0-9._%+'-]{1,64}@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$"
)
SENT_MESSAGE = "If that address can receive email, a 6-digit code is on its way. It expires in 10 minutes."


def _json() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def normalize_email(value) -> str | None:
    if not isinstance(value, str):
        return None
    email = value.strip().lower()
    if len(email) > 254 or not EMAIL_RE.match(email):
        return None
    return email


def _email_key() -> str:
    """Rate-limit key: the email in the request body (falls back to the IP)."""
    email = normalize_email(_json().get("email"))
    return f"email:{email}" if email else f"ip:{request.remote_addr}"


def throttle_key(email: str) -> str:
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, f"throttle:{email}".encode(), hashlib.sha256).hexdigest()


def email_daily_cap() -> int:
    configured = current_app.config.get("SIGNIN_EMAIL_DAILY_CAP") or os.environ.get("SIGNIN_EMAIL_DAILY_CAP")
    try:
        return max(0, int(configured)) if configured is not None else DEFAULT_EMAIL_DAILY_CAP
    except ValueError:
        return DEFAULT_EMAIL_DAILY_CAP


def _count_events(kind: str, email: str | None = None) -> int:
    q = db.select(db.func.count(SignInEvent.id)).where(SignInEvent.kind == kind,
                                                       SignInEvent.created_at > utcnow() - DAY)
    if email is not None:
        q = q.where(SignInEvent.email_key == throttle_key(email))
    return db.session.execute(q).scalar_one()


def _record_event(kind: str, email: str) -> None:
    db.session.add(SignInEvent(email_key=throttle_key(email), kind=kind, created_at=utcnow()))


def forget_sign_in_data(email: str) -> None:
    """Remove codes and limit rows for this address (account deleted). The caller commits."""
    db.session.execute(db.delete(LoginCode).where(LoginCode.email == email))
    db.session.execute(db.delete(SignInEvent).where(SignInEvent.email_key == throttle_key(email)))


def hash_code(email: str, code: str) -> str:
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, f"login:{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _valid_timezone(name) -> str | None:
    if isinstance(name, str) and len(name) <= 64 and name in available_timezones():
        ZoneInfo(name)
        return name
    return None


@bp.get("/session")
def get_session():
    """Who is signed in: {user} or {user: null}. Never a 401, so public pages can ask quietly."""
    user = current_user()
    return jsonify(user=user.to_dict() if user else None)


@bp.get("/csrf")
def get_csrf():
    return jsonify(csrf_token=csrf_token())


@bp.post("/start")
@limiter.limit("5 per minute; 30 per hour")                       # per IP
@limiter.limit("3 per 10 minutes; 10 per day", key_func=_email_key)  # per email
def start():
    email = normalize_email(_json().get("email"))
    if not email:
        return jsonify(error="Please enter a valid email address."), 400

    db.session.execute(db.delete(SignInEvent).where(SignInEvent.created_at <= utcnow() - DAY))
    if _count_events("sent", email) >= CODES_PER_DAY:
        db.session.commit()
        return jsonify(error="That's a lot of codes for one address today. Please try again tomorrow."), 429
    if _count_events("sent") >= email_daily_cap():
        db.session.commit()
        current_app.logger.warning("Sign-in email cap reached (%s in 24 hours)", email_daily_cap())
        return jsonify(error="moodbee is very busy right now. Please try again in a few hours."), 503

    # One live code per email: a new request replaces the old one.
    db.session.execute(db.delete(LoginCode).where(LoginCode.email == email))
    _record_event("sent", email)
    code = f"{secrets.randbelow(10 ** 6):06d}"
    db.session.add(LoginCode(email=email, code_hash=hash_code(email, code), expires_at=utcnow() + CODE_LIFETIME))
    try:
        mail.send_login_code(email, code)
    except mail.MailNotConfigured:
        db.session.rollback()
        return jsonify(error="Sign-in email isn't set up on this server yet. Please try again later."), 503
    except mail.MailFailed:
        db.session.rollback()
        return jsonify(error="We couldn't send the email just now. Please try again in a minute."), 502
    db.session.commit()
    return jsonify(ok=True, message=SENT_MESSAGE)


@bp.post("/verify")
@limiter.limit("10 per minute; 60 per hour")                       # per IP
@limiter.limit("10 per 10 minutes", key_func=_email_key)            # per email
def verify():
    data = _json()
    email = normalize_email(data.get("email"))
    code = str(data.get("code", "")).strip().replace(" ", "")
    if not email or not re.fullmatch(r"\d{6}", code):
        return jsonify(error="Enter the 6-digit code from the email."), 400

    if _count_events("failed", email) >= FAILS_PER_DAY:
        return jsonify(error="Too many wrong codes for this address today. Please try again tomorrow."), 429

    login = db.session.execute(
        db.select(LoginCode).where(LoginCode.email == email).order_by(LoginCode.id.desc()).limit(1)
    ).scalar_one_or_none()
    if login is None or login.expires_at <= utcnow() or login.attempts >= MAX_ATTEMPTS:
        if login is not None:
            db.session.delete(login)
            db.session.commit()
        return jsonify(error="That code has expired or was used too many times. Ask for a new code."), 400

    if not hmac.compare_digest(login.code_hash, hash_code(email, code)):
        login.attempts += 1
        _record_event("failed", email)
        left = MAX_ATTEMPTS - login.attempts
        if left <= 0:
            db.session.delete(login)
        db.session.commit()
        if left <= 0:
            return jsonify(error="Too many wrong tries. Ask for a new code."), 400
        return jsonify(error=f"That code isn't right. {left} {'try' if left == 1 else 'tries'} left.",
                       tries_left=left), 400

    # Correct: the code is single use, and earlier wrong tries for this address are forgiven.
    db.session.execute(db.delete(LoginCode).where(LoginCode.email == email))
    db.session.execute(db.delete(SignInEvent).where(SignInEvent.email_key == throttle_key(email),
                                                    SignInEvent.kind == "failed"))
    user = db.session.execute(db.select(User).where(User.email == email)).scalar_one_or_none()
    created = user is None
    if created:
        user = User(email=email, timezone=_valid_timezone(data.get("timezone")) or "UTC")
        seed_starter_tags(user)
        db.session.add(user)
    user.last_login_at = utcnow()

    if APP_CLIENT_HEADER in request.headers:
        raw = issue_token(user, "bearer", label=str(data.get("label") or "phone app"))
        db.session.commit()
        return jsonify(user=user.to_dict(), created=created, token=raw)

    # Web: rotate. Whatever session this browser had is revoked and replaced.
    old = current_token()
    if old is not None and old.kind == "web":
        db.session.delete(old)
    raw = issue_token(user, "web", label=request.user_agent.string[:120])
    db.session.commit()
    return set_session_cookie(jsonify(user=user.to_dict(), created=created), raw)


@bp.post("/signout")
def signout():
    token = current_token()
    if token is not None:
        db.session.delete(token)
        db.session.commit()
    response = jsonify(ok=True)
    return response if uses_bearer() else set_session_cookie(response, None)


@bp.post("/signout-everywhere")
@login_required
def signout_everywhere():
    user_id = current_token().user_id
    db.session.execute(db.delete(AuthToken).where(AuthToken.user_id == user_id))
    db.session.commit()
    response = jsonify(ok=True)
    return response if uses_bearer() else set_session_cookie(response, None)
