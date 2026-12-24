"""Installable web app (PWA): the manifest and the service worker.

- `/manifest.webmanifest` serves `web/manifest.webmanifest` as `application/manifest+json`.
- `/sw.js` serves `web/sw.js` from the site root (so it can look after every page), with `no-cache` so browsers
  check for a new one on every visit. The server fills in two things:
  - the cache version: a hash of the app shell's files, so any change to them (a deploy) makes a new cache and
    the old one is deleted;
  - the app shell: the offline page and every file in `web/css`, `web/js` and `web/img`.
  Pages and `/api/` responses are never cached (they can hold personal data); see `web/sw.js`.
"""
import hashlib
import json

from flask import Blueprint, current_app, send_from_directory

from .config import WEB_DIR

bp = Blueprint("pwa", __name__)
SHELL_FOLDERS = ("css", "js", "img")
# Not stored ahead on phones: the What's buzzing map outlines are large and only that page needs them
# (it loads them from the network), and READMEs/licences aren't used by pages.
SHELL_SKIP = ("img/map/",)
SHELL_SKIP_NAMES = ("README.md", "LICENSE")
OFFLINE_PAGE = "/offline"
_cache: dict[str, str] = {}


def shell_files() -> list[str]:
    """URLs of the app shell, sorted."""
    urls = []
    for folder in SHELL_FOLDERS:
        for path in sorted((WEB_DIR / folder).rglob("*")):
            rel = path.relative_to(WEB_DIR).as_posix()
            if path.is_file() and not rel.startswith(SHELL_SKIP) and path.name not in SHELL_SKIP_NAMES:
                urls.append("/" + path.relative_to(WEB_DIR).as_posix())
    return urls


def _build_worker() -> str:
    template = (WEB_DIR / "sw.js").read_text(encoding="utf-8")
    digest = hashlib.sha256(template.encode())
    for name in ("pages/offline.html", *[url.lstrip("/") for url in shell_files()]):
        digest.update(name.encode())
        digest.update((WEB_DIR / name).read_bytes())
    version = digest.hexdigest()[:12]
    shell = [OFFLINE_PAGE, *shell_files()]
    # Outside production, files change while the server runs: the worker fetches them fresh every time and only
    # falls back to its copy when offline, so testers never see an old page after an edit.
    fresh = current_app.config["MOODBEE_ENV"] != "production"
    return (template
            .replace('"__MOODBEE_VERSION__"', json.dumps(version))
            .replace('"__MOODBEE_NETWORK_FIRST__"', json.dumps(fresh))
            .replace('["__MOODBEE_SHELL__"]', json.dumps(shell)))


def worker_source() -> str:
    # Production files never change while it runs; elsewhere rebuild every time, so testers get edits at once.
    if current_app.config["MOODBEE_ENV"] == "production":
        if "sw" not in _cache:
            _cache["sw"] = _build_worker()
        return _cache["sw"]
    return _build_worker()


@bp.get("/sw.js")
def service_worker():
    response = current_app.response_class(worker_source(), mimetype="text/javascript")
    response.headers["Cache-Control"] = "no-cache"
    return response


@bp.get("/manifest.webmanifest")
def manifest():
    response = send_from_directory(WEB_DIR, "manifest.webmanifest", mimetype="application/manifest+json",
                                   max_age=300 if current_app.config["MOODBEE_ENV"] == "production" else 0)
    return response
