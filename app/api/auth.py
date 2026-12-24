"""Passwordless sign-in: email -> 6-digit code -> signed in.

POST /api/auth/start   {email, turnstile?}      always answers the same, whether or not the account exists
POST /api/auth/verify  {email, code, timezone?} creates the account if new, then signs in
     Web: sets the HttpOnly session cookie (a fresh one: any old session in this browser is revoked).
     Phone app: send header `X-Moodbee-Client: app` (optionally {label}) and get {token} back for
     `Authorization: Bearer <token>`.
POST /api/auth/signout             ends this session / revokes this token
POST /api/auth/signout-everywhere  ends every session and token of this account
GET  /api/auth/session              {user} or {user: null}
GET  /api/auth/csrf                the CSRF token (also readable from the mb_csrf cookie)

Limits. The short per-IP and per-address-and-IP limits below live in memory, so a restart clears them. These live in
the database (`SignInEvent`) and survive restarts. Rows are keyed by HMACs (of the email, of the network, or of
both), never the email or IP itself:
- at most IP_CODES_PER_DAY codes sent from one network in 24 hours,
- at most CODES_PER_DAY codes sent to one address in 24 hours,
- wrong codes: at most FAILS_PER_NETWORK for one address from one network, and FAILS_PER_DAY for one address in
  all, in 24 hours, across every code sent (a right code clears them),
- at most SIGNIN_EMAIL_DAILY_CAP sign-in emails for the whole site in 24 hours (cost and sender reputation).
  New sign-ups stop at NEW_SIGNUP_SHARE of it, so people who already have an account can still get a code.
If TURNSTILE_SITE_KEY and TURNSTILE_SECRET_KEY are set, /start also needs a passed Cloudflare Turnstile check.
"""
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
from datetime import timedelta
from zoneinfo import ZoneInfo, available_timezones

import requests
from flask import Blueprint, current_app, has_request_context, jsonify, request

from .. import mail
from ..auth import current_token, current_user, issue_token, login_required, set_session_cookie, uses_bearer
from ..extensions import limiter
from ..models import AuthToken, LoginCode, SignInEvent, User, db, seed_starter_tags, utcnow
from ..security import APP_CLIENT_HEADER, csrf_token

bp = Blueprint("auth", __name__, url_prefix="/api/auth")

CODE_LIFETIME = timedelta(minutes=10)
MAX_ATTEMPTS = 5              # wrong tries per code
IP_CODES_PER_DAY = 10         # codes sent from one network per 24 hours, to any addresses
CODES_PER_DAY = 30            # codes sent to one address per 24 hours, from all networks
# Wrong codes. A guess is right with a chance of 1 in 1,000,000 (6 digits, a fresh random code each time).
# - FAILS_PER_NETWORK counts one address from one network, so a stranger's wrong guesses don't stop the owner,
#   who signs in from another network.
# - FAILS_PER_DAY counts one address from everywhere. It caps guessing at 30 a day: at most a 0.003% chance a day,
#   about 1% over a whole year of non-stop guessing. That would also take 3 or more networks every day, and
#   6 or more codes emailed to the owner every day (5 tries per code), whose inbox would show it.
FAILS_PER_NETWORK = 10
FAILS_PER_DAY = 30
DEFAULT_EMAIL_DAILY_CAP = 100  # sign-in emails per 24 hours for the whole site (Resend's free plan: 100 a day)
NEW_SIGNUP_SHARE = 0.8         # new addresses may use this share of it; the rest is kept for existing accounts
CLEANUP_EVERY = timedelta(hours=1)
DAY = timedelta(hours=24)
TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
# Plain addresses only: letters, digits and . _ % + ' - before the @, and a normal domain name after it.
EMAIL_RE = re.compile(
    r"^[a-z0-9._%+'-]{1,64}@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$"
)
SENT_MESSAGE = "If that address can receive email, a 6-digit code is on its way. It expires in 10 minutes."
EXPIRED_MESSAGE = "That code has expired or was used too many times. Ask for a new code."
BUSY_MESSAGE = "moodbee is very busy right now. Please try again in a few hours."
TIMEZONES = frozenset(available_timezones())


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


def network() -> str:
    """The visitor's network: the IPv4 address, or the /64 an IPv6 address belongs to (one home or phone gets a
    whole /64, so counting single IPv6 addresses would count nothing)."""
    raw = request.remote_addr or ""
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def _email_key() -> str:
    """Rate-limit key: the email in the request body together with the network (falls back to the network)."""
    email = normalize_email(_json().get("email"))
    return f"email:{email}|net:{network()}" if email else f"net:{network()}"


def _hmac(text: str) -> str:
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, text.encode(), hashlib.sha256).hexdigest()


def throttle_key(email: str) -> str:
    """Row key for one address. Plain hex; the network keys below carry a prefix so they can't be mixed up."""
    return _hmac(f"throttle:{email}")


def network_key() -> str:
    return "ip:" + _hmac(f"network:{network()}")[:61]


def address_network_key(email: str) -> str:
    return "an:" + _hmac(f"address-network:{email}|{network()}")[:61]


def email_daily_cap() -> int:
    configured = current_app.config.get("SIGNIN_EMAIL_DAILY_CAP") or os.environ.get("SIGNIN_EMAIL_DAILY_CAP")
    try:
        return max(0, int(configured)) if configured is not None else DEFAULT_EMAIL_DAILY_CAP
    except ValueError:
        return DEFAULT_EMAIL_DAILY_CAP


def _count_events(kind: str, key: str | None = None) -> int:
    """Rows of this kind in the last 24 hours, for one key, or for the whole site (one row per email sent)."""
    q = db.select(db.func.count(SignInEvent.id)).where(SignInEvent.kind == kind,
                                                       SignInEvent.created_at > utcnow() - DAY)
    if key is not None:
        q = q.where(SignInEvent.email_key == key)
    else:
        q = q.where(SignInEvent.email_key.not_like("%:%"))
    return db.session.execute(q).scalar_one()


def _record_event(kind: str, *keys: str) -> None:
    now = utcnow()
    for key in keys:
        db.session.add(SignInEvent(email_key=key, kind=kind, created_at=now))


def forget_sign_in_data(email: str) -> None:
    """Remove codes and limit rows for this address (account deleted). The caller commits."""
    db.session.execute(db.delete(LoginCode).where(LoginCode.email == email))
    keys = [throttle_key(email)] + ([address_network_key(email)] if has_request_context() else [])
    db.session.execute(db.delete(SignInEvent).where(SignInEvent.email_key.in_(keys)))


def clean_up_old_rows(force: bool = False) -> None:
    """Delete expired sessions, expired codes and limit rows older than a day. At most once an hour per server
    (the caller commits)."""
    state = current_app.extensions.setdefault("moodbee_cleanup", {})
    now = utcnow()
    if not force and state.get("last") and now - state["last"] < CLEANUP_EVERY:
        return
    state["last"] = now
    db.session.execute(db.delete(AuthToken).where(AuthToken.expires_at <= now))
    db.session.execute(db.delete(LoginCode).where(LoginCode.expires_at <= now))
    db.session.execute(db.delete(SignInEvent).where(SignInEvent.created_at <= now - DAY))


def hash_code(email: str, code: str) -> str:
    return _hmac(f"login:{email}:{code}")


def _valid_timezone(name) -> str | None:
    if isinstance(name, str) and len(name) <= 64 and name in TIMEZONES:
        ZoneInfo(name)
        return name
    return None


def turnstile_passed(token) -> bool:
    """True when the Turnstile check is off, or Cloudflare confirms this token. Fails closed."""
    secret = current_app.config.get("TURNSTILE_SECRET_KEY")
    if not current_app.config.get("TURNSTILE_ON"):
        return True
    if not isinstance(token, str) or not token or len(token) > 2048:
        return False
    try:
        r = requests.post(TURNSTILE_VERIFY_URL, timeout=8, data={
            "secret": secret, "response": token, "remoteip": request.remote_addr or "",
        })
        return r.status_code == 200 and r.json().get("success") is True
    except (requests.RequestException, ValueError):
        current_app.logger.warning("Turnstile check could not be reached")
        return False


@bp.get("/session")
def get_session():
    """Who is signed in: {user} or {user: null}. Never a 401, so public pages can ask quietly."""
    user = current_user()
    return jsonify(user=user.to_dict() if user else None)


@bp.get("/csrf")
def get_csrf():
    return jsonify(csrf_token=csrf_token())


@bp.post("/start")
@limiter.limit("5 per minute; 30 per hour")           # per IP
@limiter.limit("3 per 10 minutes", key_func=_email_key)  # per address and network
def start():
    data = _json()
    email = normalize_email(data.get("email"))
    if not email:
        return jsonify(error="Please enter a valid email address."), 400
    if not turnstile_passed(data.get("turnstile")):
        return jsonify(error="Please complete the “I'm human” check and try again.", turnstile=True), 400

    clean_up_old_rows()
    if _count_events("sent", network_key()) >= IP_CODES_PER_DAY:
        db.session.commit()
        return jsonify(error="That's a lot of codes from this network today. Please try again tomorrow."), 429
    if _count_events("sent", throttle_key(email)) >= CODES_PER_DAY:
        db.session.commit()
        return jsonify(error="That's a lot of codes for one address today. Please try again tomorrow."), 429

    user = db.session.execute(db.select(User).where(User.email == email)).scalar_one_or_none()
    if user is not None and user.is_bot:
        db.session.commit()
        return jsonify(ok=True, message=SENT_MESSAGE)  # simulated accounts never get a code; same answer

    cap = email_daily_cap()
    new_signup_cap = int(cap * NEW_SIGNUP_SHARE)
    sent_today = _count_events("sent")
    if sent_today >= cap or (user is None and sent_today >= new_signup_cap):
        db.session.commit()
        current_app.logger.warning("Sign-in email cap reached for %s (%s of %s in 24 hours)",
                                   "everyone" if sent_today >= cap else "new sign-ups", sent_today, cap)
        return jsonify(error=BUSY_MESSAGE), 503

    # One live code per email: a new request replaces the old one.
    db.session.execute(db.delete(LoginCode).where(LoginCode.email == email))
    _record_event("sent", throttle_key(email), network_key())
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
    if sent_today + 1 == new_signup_cap:
        current_app.logger.warning("Sign-in emails at %d%% of the daily cap (%s of %s): new sign-ups pause now",
                                   round(NEW_SIGNUP_SHARE * 100), new_signup_cap, cap)
    return jsonify(ok=True, message=SENT_MESSAGE)


@bp.post("/verify")
@limiter.limit("10 per minute; 60 per hour")             # per IP
@limiter.limit("10 per 10 minutes", key_func=_email_key)  # per address and network
def verify():
    data = _json()
    email = normalize_email(data.get("email"))
    code = str(data.get("code", "")).strip().replace(" ", "")
    if not email or not re.fullmatch(r"\d{6}", code):
        return jsonify(error="Enter the 6-digit code from the email."), 400

    if (_count_events("failed", address_network_key(email)) >= FAILS_PER_NETWORK
            or _count_events("failed", throttle_key(email)) >= FAILS_PER_DAY):
        return jsonify(error="Too many wrong codes for this address today. Please try again tomorrow."), 429

    user = db.session.execute(db.select(User).where(User.email == email)).scalar_one_or_none()
    if user is not None and user.is_bot:
        db.session.execute(db.delete(LoginCode).where(LoginCode.email == email))
        db.session.commit()
        return jsonify(error=EXPIRED_MESSAGE), 400

    login = db.session.execute(
        db.select(LoginCode).where(LoginCode.email == email).order_by(LoginCode.id.desc()).limit(1)
    ).scalar_one_or_none()
    if login is None or login.expires_at <= utcnow() or login.attempts >= MAX_ATTEMPTS:
        if login is not None:
            db.session.delete(login)
            db.session.commit()
        return jsonify(error=EXPIRED_MESSAGE), 400

    if not hmac.compare_digest(login.code_hash, hash_code(email, code)):
        # Counted in the database itself, so two wrong codes sent at the same moment both count.
        db.session.execute(db.update(LoginCode).where(LoginCode.id == login.id)
                           .values(attempts=LoginCode.attempts + 1))
        _record_event("failed", throttle_key(email), address_network_key(email))
        attempts = db.session.execute(db.select(LoginCode.attempts).where(LoginCode.id == login.id)).scalar()
        left = MAX_ATTEMPTS - (attempts if attempts is not None else MAX_ATTEMPTS)
        if left <= 0:
            db.session.execute(db.delete(LoginCode).where(LoginCode.id == login.id))
        db.session.commit()
        if left <= 0:
            return jsonify(error="Too many wrong tries. Ask for a new code."), 400
        return jsonify(error=f"That code isn't right. {left} {'try' if left == 1 else 'tries'} left.",
                       tries_left=left), 400

    # Correct: the code is single use (only the request that deletes it signs in), and earlier wrong tries for
    # this address are forgiven.
    used = db.session.execute(db.delete(LoginCode).where(LoginCode.id == login.id)).rowcount
    if used != 1:
        db.session.rollback()
        return jsonify(error=EXPIRED_MESSAGE), 400
    db.session.execute(db.delete(LoginCode).where(LoginCode.email == email))
    db.session.execute(db.delete(SignInEvent).where(
        SignInEvent.email_key.in_([throttle_key(email), address_network_key(email)]),
        SignInEvent.kind == "failed"))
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
