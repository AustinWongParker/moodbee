"""GET /api/meta: public facts about this server (environment, banner text, sign-in check, gift link)."""
from flask import Blueprint, current_app, jsonify

bp = Blueprint("meta", __name__, url_prefix="/api")


@bp.get("/meta")
def meta():
    return jsonify(
        env=current_app.config["MOODBEE_ENV"],
        banner=current_app.config["BANNER"],
        dev_mail=current_app.config["MAIL_BACKEND"] == "log",  # sign-in codes go to data/dev-mail.log
        # Cloudflare Turnstile site key (public) when the sign-in form needs the "I'm human" check, else null.
        turnstile_site_key=current_app.config["TURNSTILE_SITE_KEY"] if current_app.config.get("TURNSTILE_ON")
        else None,
        donation_url=current_app.config.get("DONATION_URL"),  # https link for one-off gifts, or null
    )

