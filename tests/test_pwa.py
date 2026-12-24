"""Installable web app: manifest, icons, service worker, offline page, and the CSP still holding."""
import json
import re

import pytest

from app import config
from conftest import make_app, sign_in

PAGES = sorted(p.stem for p in (config.WEB_DIR / "pages").glob("*.html"))


def test_manifest_served_with_right_type(client):
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200
    assert r.mimetype == "application/manifest+json"
    data = json.loads(r.get_data(as_text=True))
    assert data["start_url"] == "/dashboard" and data["display"] == "standalone"
    assert data["theme_color"] == "#f4c430" and data["background_color"] == "#fffaee"
    sizes = {(i["sizes"], i.get("purpose", "any")) for i in data["icons"]}
    assert {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")} <= sizes
    for icon in data["icons"]:
        assert client.get(icon["src"]).mimetype == "image/png", icon["src"]


@pytest.mark.parametrize("name", PAGES)
def test_every_page_links_manifest_and_ios_tags(name):
    html = (config.WEB_DIR / "pages" / f"{name}.html").read_text(encoding="utf-8")
    assert '<link rel="manifest" href="/manifest.webmanifest">' in html
    assert '<link rel="apple-touch-icon" href="/img/icons/apple-touch-icon.png">' in html
    assert 'name="apple-mobile-web-app-capable" content="yes"' in html
    assert 'name="apple-mobile-web-app-title" content="moodbee"' in html
    assert "viewport-fit=cover" in html


def test_served_pages_link_manifest(client):
    sign_in(client)
    for path in ("/", "/signin", "/about", "/offline", "/today", "/calendar", "/insights", "/settings"):
        r = client.get(path)
        assert r.status_code == 200, path
        assert 'rel="manifest"' in r.get_data(as_text=True), path


def test_apple_touch_icon_is_180(client):
    from PIL import Image
    with Image.open(config.WEB_DIR / "img" / "icons" / "apple-touch-icon.png") as img:
        assert img.size == (180, 180)


def test_service_worker_served_without_caching(client):
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert r.mimetype == "text/javascript"
    assert r.headers["Cache-Control"] == "no-cache"
    body = r.get_data(as_text=True)
    assert "__MOODBEE_" not in body  # placeholders filled in
    assert re.search(r'const VERSION = "[0-9a-f]{12}";', body)


def _shell(client) -> list[str]:
    body = client.get("/sw.js").get_data(as_text=True)
    return json.loads(re.search(r"const SHELL = (\[.*?\]);", body).group(1))


def test_service_worker_caches_only_the_app_shell(client):
    shell = _shell(client)
    assert "/offline" in shell and "/css/base.css" in shell and "/js/layout.js" in shell
    assert "/img/icons/icon-192.png" in shell
    for url in shell:
        assert url == "/offline" or url.split("/")[1] in {"css", "js", "img"}, url
        assert not url.startswith("/api"), url
    # No signed-in pages: they're never cached.
    assert not {"/today", "/calendar", "/insights", "/settings"} & set(shell)
    source = (config.WEB_DIR / "sw.js").read_text(encoding="utf-8")
    assert 'url.pathname.startsWith("/api/")) return;' in source


def test_service_worker_version_changes_with_shell(tmp_path, monkeypatch):
    from app import pwa
    app = make_app(tmp_path)
    with app.test_request_context():
        first = pwa.worker_source()
        assert pwa.worker_source() == first
        monkeypatch.setattr(pwa, "shell_files", lambda: ["/css/base.css"])
        assert pwa.worker_source() != first


def test_offline_page_is_public_and_friendly(client):
    r = client.get("/offline")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "You're offline" in html and "safe on the server" in html
    assert "/js/layout.js" not in html  # works without the API


@pytest.mark.parametrize("path", ["/sw.js", "/manifest.webmanifest", "/offline", "/today"])
def test_csp_still_blocks_inline_scripts(client, path):
    sign_in(client)
    csp = client.get(path).headers["Content-Security-Policy"]
    directives = dict(d.strip().split(" ", 1) for d in csp.split(";"))
    assert directives["script-src"] == "'self'"
    assert directives["worker-src"] == "'self'"
    assert directives["manifest-src"] == "'self'"
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp


def test_production_caches_worker_but_still_no_cache_header(tmp_path):
    app = make_app(tmp_path, MOODBEE_ENV="production")
    client = app.test_client()
    r = client.get("/sw.js", base_url="https://www.moodbee.org")
    assert r.headers["Cache-Control"] == "no-cache"
    assert r.get_data() == client.get("/sw.js", base_url="https://www.moodbee.org").get_data()


def test_worker_fetches_fresh_files_outside_production(client, tmp_path):
    assert "const NETWORK_FIRST = true;" in client.get("/sw.js").get_data(as_text=True)
    prod = make_app(tmp_path, MOODBEE_ENV="production").test_client()
    body = prod.get("/sw.js", base_url="https://www.moodbee.org").get_data(as_text=True)
    assert "const NETWORK_FIRST = false;" in body
