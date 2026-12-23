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

