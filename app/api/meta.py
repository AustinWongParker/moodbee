"""GET /api/meta: public facts about this server (environment and banner text)."""
from flask import Blueprint, current_app, jsonify

bp = Blueprint("meta", __name__, url_prefix="/api")


@bp.get("/meta")
def meta():
    return jsonify(
        env=current_app.config["MOODBEE_ENV"],
        banner=current_app.config["BANNER"],
        dev_mail=current_app.config["MAIL_BACKEND"] == "log",  # sign-in codes go to data/dev-mail.log
    )


# TEMPORARY (2026-12-22): shows the caller how the server sees their own request's address, to set the client-IP rule
# behind Render + Cloudflare. It only reflects the caller's own request path. Remove once the rule is settled.
_IP_HEADERS = ("CF-Connecting-IP", "True-Client-IP", "X-Real-IP", "X-Client-IP", "Forwarded", "CF-Ray")


@bp.get("/meta/whoami-ip")
def whoami_ip():
    from flask import request

    orig = request.environ.get("werkzeug.proxy_fix.orig", {})
    raw_xff = orig.get("HTTP_X_FORWARDED_FOR", request.headers.get("X-Forwarded-For", ""))
    return jsonify(
        seen_as=request.remote_addr,
        socket_peer=orig.get("REMOTE_ADDR", request.environ.get("REMOTE_ADDR")),
        x_forwarded_for=[p.strip() for p in raw_xff.split(",") if p.strip()],
        headers={h: request.headers.get(h) for h in _IP_HEADERS if request.headers.get(h) is not None},
    )
