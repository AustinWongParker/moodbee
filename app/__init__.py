"""Moodbee server. `create_app()` builds the Flask app; `wsgi.py` runs it."""
import ipaddress

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import api, auth, config, pages, pwa, security
from .banner import banner_text
from .extensions import limiter, migrate
from .models import db


class ClientIPFromCloudflare:
    """Use Cloudflare's CF-Connecting-IP as the client address when it holds a valid IP. Production only."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        raw = environ.get("HTTP_CF_CONNECTING_IP", "").strip()
        try:
            environ["REMOTE_ADDR"] = str(ipaddress.ip_address(raw))
        except ValueError:
            pass
        return self.wsgi_app(environ, start_response)


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.update(config.load(overrides))
    app.config["BANNER"] = banner_text(app.config["MOODBEE_ENV"])
    app.config["DATA_DIR"].mkdir(parents=True, exist_ok=True)

    if app.config["MOODBEE_ENV"] == "production":
        # Render puts one proxy in front of the app: trust its X-Forwarded-* headers (client IP, https).
        # Render's proxy keeps whatever X-Forwarded-For the visitor sent, so its entries can be faked (checked live on
        # 2026-12-22: a faked header changed the per-IP limit). Render sits behind Cloudflare, which overwrites
        # CF-Connecting-IP with the real visitor address, so that header wins when present. ClientIPFromCloudflare is
        # inside ProxyFix, so it runs after it and has the last word on REMOTE_ADDR.
        app.wsgi_app = ProxyFix(ClientIPFromCloudflare(app.wsgi_app), x_for=1, x_proto=1, x_host=1)

    db.init_app(app)
    migrate.init_app(app, db, directory=str(config.ROOT / "app" / "migrations"), render_as_batch=True)
    limiter.init_app(app)

    app.before_request(security.check_host)
    app.before_request(security.check_request)
    app.after_request(security.add_headers)
    app.after_request(auth.refresh_session_cookie)
    api.register(app)
    app.register_blueprint(pwa.bp)
    app.register_blueprint(pages.bp)

    @app.errorhandler(HTTPException)
    def http_error(err):
        if request.path.startswith("/api/"):
            message = "Too many tries. Please wait a little and try again." if err.code == 429 else err.description
            return jsonify(error=message), err.code
        return err

    @app.errorhandler(Exception)
    def server_error(err):
        app.logger.exception("Unhandled error")
        db.session.rollback()
        if request.path.startswith("/api/"):
            return jsonify(error="Something went wrong on our side."), 500
        return "Something went wrong on our side.", 500

    return app
