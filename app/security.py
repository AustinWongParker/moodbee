"""CSRF protection and security headers.

CSRF (double submit, signed): every response gives the browser a `mb_csrf` cookie that scripts can read.
Every POST/PUT/PATCH/DELETE to /api must send the same value in the `X-CSRF-Token` header
(`web/js/api.js` does this). A cross-site page can neither read that cookie nor set that header.
Skipped only for requests that cannot come from a cross-site page:
- with an `Authorization` header (phone app bearer tokens; no cookies are used for those), or
- with an `X-Moodbee-Client` header on the two sign-in routes only (the phone app signing in; custom headers
  need CORS, which is off). Anywhere else the header changes nothing, so it can never stand in for the token.
State-changing API requests must also send JSON (forms can't) and, if the browser sends an Origin, it must be ours.

Host check: requests whose Host header isn't one of ALLOWED_HOSTS (app/config.py) get a 400, so a page on another
site whose name points at this computer can't talk to the local server. GET /api/meta is exempt (health checks).
"""
import hashlib
import hmac
import re
import secrets

from flask import current_app, g, jsonify, request

CSRF_COOKIE = "mb_csrf"
CSRF_HEADER = "X-CSRF-Token"
APP_CLIENT_HEADER = "X-Moodbee-Client"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
APP_SIGN_IN_PATHS = {"/api/auth/start", "/api/auth/verify"}


def _sign(value: str) -> str:
    key = current_app.config["SECRET_KEY"].encode()
    return hmac.new(key, f"csrf:{value}".encode(), hashlib.sha256).hexdigest()[:32]


def new_csrf_token() -> str:
    value = secrets.token_urlsafe(24)
    return f"{value}.{_sign(value)}"


def valid_csrf_token(token: str | None) -> bool:
    if not token or "." not in token or len(token) > 200:
        return False
    value, sig = token.rsplit(".", 1)
    return hmac.compare_digest(sig, _sign(value))


def csrf_token() -> str:
    """The token for this browser (creates one if it has none yet)."""
    if "csrf_token" not in g:
        existing = request.cookies.get(CSRF_COOKIE)
        g.csrf_token = existing if valid_csrf_token(existing) else new_csrf_token()
    return g.csrf_token


def host_allowed(host: str, allowed) -> bool:
    """Host header (with or without a port) against names like "example.org", ".example.org" (any subdomain)
    or "[::1]"."""
    host = (host or "").strip().lower()
    if host.startswith("["):
        name, bracket, rest = host.partition("]")
        if not bracket or (rest and not re.fullmatch(r":\d{1,5}", rest)):
            return False
        name += "]"
    else:
        name, _, port = host.partition(":")
        if port and not port.isdigit():
            return False
    if not name:
        return False
    for ref in allowed:
        if ref.startswith("."):
            if name.endswith(ref) and len(name) > len(ref):
                return True
        elif name == ref:
            return True
    return False


def check_host():
    """before_request hook: refuse unknown Host names."""
    if request.method == "GET" and request.path == "/api/meta":
        return None
    if not host_allowed(request.headers.get("Host", ""), current_app.config["ALLOWED_HOSTS"]):
        return jsonify(error="Unknown host."), 400
    return None


def _same_origin(origin: str) -> bool:
    return origin.rstrip("/") == request.host_url.rstrip("/")


def check_request():
    """before_request hook. Returns an error response to block the request, or None."""
    if request.method not in UNSAFE or not request.path.startswith("/api/"):
        return None
    origin = request.headers.get("Origin")
    if origin and not _same_origin(origin):
        return jsonify(error="Cross-site request blocked."), 403
    if request.content_length and not request.is_json:
        return jsonify(error="Send JSON (Content-Type: application/json)."), 415
    if "Authorization" in request.headers:
        return None  # bearer token: app/auth.py then ignores cookies, so nothing a browser sends by itself counts
    if APP_CLIENT_HEADER in request.headers and request.path in APP_SIGN_IN_PATHS:
        return None
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get(CSRF_HEADER)
    if not (valid_csrf_token(cookie) and header and hmac.compare_digest(cookie, header)):
        return jsonify(error="Missing or invalid CSRF token. Reload the page and try again."), 403
    return None


TURNSTILE_ORIGIN = "https://challenges.cloudflare.com"
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src 'self'",
    "manifest-src 'self'",
    "worker-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
])
# With the Turnstile check on, the sign-in page loads Cloudflare's script and its widget (an iframe).
CSP_WITH_TURNSTILE = CSP.replace("script-src 'self'", f"script-src 'self' {TURNSTILE_ORIGIN}") + \
    f"; frame-src {TURNSTILE_ORIGIN}"


def add_headers(response):
    """after_request hook: security headers and the CSRF cookie."""
    h = response.headers
    h["Content-Security-Policy"] = CSP_WITH_TURNSTILE if current_app.config.get("TURNSTILE_ON") else CSP
    h["X-Frame-Options"] = "DENY"
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "strict-origin-when-cross-origin"
    h["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=(), payment=(), usb=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    if current_app.config["MOODBEE_ENV"] == "production":
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.path.startswith("/api/") or response.mimetype == "text/html":
        # API answers hold personal data. Pages are kept out of the browser's caches too (and its back/forward
        # cache), so after signing out on a shared computer, Back can't bring a diary page back.
        h["Cache-Control"] = "no-store"
    token = csrf_token()
    if request.cookies.get(CSRF_COOKIE) != token:
        response.set_cookie(
            CSRF_COOKIE, token, max_age=60 * 60 * 24 * 365, path="/",
            secure=current_app.config["COOKIE_SECURE"], httponly=False, samesite="Lax",
        )
    return response
