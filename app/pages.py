"""Serves the web app in `web/`.

- `web/pages/<name>.html` is served at `/<name>` (`landing.html` at `/`). Add a page by adding a file.
- A page is for signed-in users unless its <body> has `data-auth="public"`; visitors are sent to /signin.
- `/css`, `/js`, `/img` serve those folders of `web/`.
- `<!-- moodbee:banner -->` in a page becomes the environment banner (never in production).
"""
import re

from flask import Blueprint, abort, current_app, redirect, request, send_from_directory, url_for
from werkzeug.security import safe_join

from .auth import current_user
from .banner import MARKER, banner_html
from .config import WEB_DIR

bp = Blueprint("pages", __name__)
PAGE_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
PUBLIC_MARK = 'data-auth="public"'
_cache: dict[str, str] = {}
# Pages that became part of another page: old links and bookmarks still land in the right place.
MOVED = {"community": "/buzzing#community"}


def _read_page(name: str) -> str | None:
    if current_app.config["MOODBEE_ENV"] == "production" and name in _cache:
        return _cache[name]
    path = safe_join(str(WEB_DIR / "pages"), f"{name}.html")
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, TypeError):
        return None
    _cache[name] = text
    return text


def render_page(name: str):
    if not PAGE_NAME.match(name):
        abort(404)
    text = _read_page(name)
    if text is None:
        abort(404)
    if PUBLIC_MARK not in text and current_user() is None:
        return redirect(url_for("pages.page", name="signin", next=request.path))
    text = text.replace(MARKER, banner_html(current_app.config["BANNER"]))
    return current_app.response_class(text, mimetype="text/html")


@bp.get("/")
def index():
    return render_page("landing")


@bp.get("/<name>")
def page(name):
    if name == "landing":
        return redirect(url_for("pages.index"))
    if name in MOVED:
        return redirect(MOVED[name])
    return render_page(name)


@bp.get("/<any(css, js, img):folder>/<path:filename>")
def assets(folder, filename):
    # Outside production, browsers re-check every time, so testers always see the latest files.
    max_age = 300 if current_app.config["MOODBEE_ENV"] == "production" else 0
    return send_from_directory(WEB_DIR / folder, filename, max_age=max_age)
