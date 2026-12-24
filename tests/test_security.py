"""CSRF, bearer tokens, other users' data, delete/export, security headers, banner, config."""
from datetime import date

import pytest

from app import config
from app.models import AiSummary, AuthToken, DailyWeather, LoginCode, MoodEntry, Tag, User, db
from conftest import app_token, csrf, make_app, post, sign_in


# --- CSRF ---------------------------------------------------------------------------------------

def test_state_change_without_csrf_token_is_refused(client):
    sign_in(client)
    assert client.post("/api/auth/signout", json={}).status_code == 403
    assert client.patch("/api/me", json={"ai_summary_opt_in": True}).status_code == 403
    assert client.delete("/api/me", json={"confirm": True}).status_code == 403
    assert client.get("/api/me").status_code == 200  # still signed in


def test_wrong_or_forged_csrf_token_is_refused(client):
    sign_in(client)
    good = csrf(client)
    assert client.patch("/api/me", json={}, headers={"X-CSRF-Token": good + "x"}).status_code == 403
    forged = "abc.0123456789abcdef0123456789abcdef"
    client.set_cookie("mb_csrf", forged)
    assert client.patch("/api/me", json={}, headers={"X-CSRF-Token": forged}).status_code == 403


def test_sign_in_needs_csrf_too(client):
    assert client.post("/api/auth/start", json={"email": "a@example.com"}).status_code == 403


def test_cross_site_origin_refused(client):
    sign_in(client)
    r = client.patch("/api/me", json={}, headers={"X-CSRF-Token": csrf(client), "Origin": "https://evil.example"})
    assert r.status_code == 403


def test_form_posts_refused(client):
    sign_in(client)
    r = client.post("/api/auth/signout", data={"a": "b"}, headers={"X-CSRF-Token": csrf(client)})
    assert r.status_code == 415


# --- Bearer tokens (phone app) ------------------------------------------------------------------

def test_bearer_token_flow(app, client):
    token = app_token(client)
    auth = {"Authorization": f"Bearer {token}"}
    assert client.get_cookie("mb_session") is None  # the app gets a token, not a cookie
    assert client.get("/api/me", headers=auth).get_json()["user"]["email"] == "phone@example.com"
    # No CSRF token needed with a bearer token.
    assert client.patch("/api/me", json={"ai_summary_opt_in": True}, headers=auth).status_code == 200
    with app.app_context():
        row = db.session.execute(db.select(AuthToken)).scalar_one()
        assert row.kind == "bearer" and token not in row.token_hash
    # Revoke it.
    assert client.post("/api/auth/signout", json={}, headers=auth).status_code == 200
    assert client.get("/api/me", headers=auth).status_code == 401


def test_bad_bearer_token(client):
    assert client.get("/api/me", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/api/me", headers={"Authorization": "Basic abc"}).status_code == 401


def test_bearer_header_ignores_cookie_session(client):
    sign_in(client)  # browser cookie session exists
    assert client.get("/api/me", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_web_cookie_cannot_be_used_as_bearer(client):
    sign_in(client)
    raw = client.get_cookie("mb_session").value
    assert client.get("/api/me", headers={"Authorization": f"Bearer {raw}"}).status_code == 401


# --- Account: other users, delete, export -------------------------------------------------------

def _add_data(app, email):
    with app.app_context():
        user = db.session.execute(db.select(User).where(User.email == email)).scalar_one()
        tag = db.session.execute(db.select(Tag).where(Tag.user_id == user.id)).scalars().first()
        entry = MoodEntry(user=user, date=date(2026, 12, 1), slot="morning", mood=4, note=f"note of {email}")
        entry.tags.append(tag)
        db.session.add_all([
            entry,
            DailyWeather(user=user, date=date(2026, 12, 1), temp_high_c=8.5),
            AiSummary(user=user, period="week", period_start=date(2026, 11, 24),
                      period_end=date(2026, 11, 30), text=f"summary of {email}"),
        ])
        db.session.commit()
        return user.id


def test_export_contains_only_own_data(app, client):
    sign_in(client, "a@example.com")
    other = app.test_client()
    sign_in(other, "b@example.com")
    _add_data(app, "a@example.com")
    _add_data(app, "b@example.com")

    r = client.get("/api/me/export")
    assert r.status_code == 200 and "attachment" in r.headers["Content-Disposition"]
    data = r.get_json()
    text = r.get_data(as_text=True)
    assert data["user"]["email"] == "a@example.com"
    assert [e["note"] for e in data["entries"]] == ["note of a@example.com"]
    assert data["entries"][0]["tags"]
    assert len(data["tags"]) == 10 and len(data["weather"]) == 1 and len(data["ai_summaries"]) == 1
    assert "b@example.com" not in text


def test_signed_out_cannot_reach_account(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me/export").status_code == 401
    assert post(client, "/api/me", {"confirm": True}, method="DELETE").status_code == 401


def test_delete_account_removes_everything(app, client):
    sign_in(client, "a@example.com")
    other = app.test_client()
    sign_in(other, "b@example.com")
    _add_data(app, "a@example.com")
    b_id = _add_data(app, "b@example.com")

    assert post(client, "/api/me", {}, method="DELETE").status_code == 400  # needs confirm
    assert post(client, "/api/me", {"confirm": True}, method="DELETE").status_code == 200
    assert client.get("/api/me").status_code == 401

    with app.app_context():
        for model in (User, AuthToken, MoodEntry, Tag, DailyWeather, AiSummary):
            owners = set(db.session.execute(db.select(getattr(model, "user_id", model.id))).scalars())
            if model is User:
                assert owners == {b_id}
            else:
                assert owners == {b_id}, model.__name__
        links = db.session.execute(db.text("SELECT count(*) FROM entry_tag")).scalar()
        assert links == 1
    assert other.get("/api/me").status_code == 200


def test_patch_me_validates_and_rounds_location(client):
    sign_in(client)
    # A location from the device itself: only its coordinates are kept, rounded to about 1 km.
    r = post(client, "/api/me", {"location": {"latitude": 51.507351, "longitude": -0.127758},
                                 "timezone": "Europe/Paris"}, method="PATCH")
    user = r.get_json()["user"]
    assert user["location"] == {"latitude": 51.51, "longitude": -0.13, "place_name": None,
                                "region": None, "country_code": None, "country_name": None}
    assert user["timezone"] == "Europe/Paris"
    assert post(client, "/api/me", {"timezone": "Mars/Base"}, method="PATCH").status_code == 400
    assert post(client, "/api/me", {"ai_summary_opt_in": "yes"}, method="PATCH").status_code == 400
    assert post(client, "/api/me", {"location": {"latitude": 91, "longitude": 0}}, method="PATCH").status_code == 400
    r = post(client, "/api/me", {"location": None}, method="PATCH")
    assert r.get_json()["user"]["location"] is None


# --- Headers ------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/", "/signin", "/api/meta", "/css/base.css"])
def test_security_headers(client, path):
    r = client.get(path)
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert "frame-ancestors 'none'" in csp
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "Strict-Transport-Security" not in r.headers  # dev: plain http


def test_hsts_in_production(tmp_path):
    app = make_app(tmp_path, MOODBEE_ENV="production")
    r = app.test_client().get("/", base_url="https://www.moodbee.org")
    assert "max-age=31536000" in r.headers["Strict-Transport-Security"]


def test_api_responses_not_cached(client):
    assert client.get("/api/meta").headers["Cache-Control"] == "no-store"


def test_pages_have_no_inline_scripts():
    for page in (config.WEB_DIR / "pages").glob("*.html"):
        html = page.read_text(encoding="utf-8")
        assert "<script>" not in html and "onclick" not in html.lower() and " style=" not in html, page.name


# --- Pages and banner ---------------------------------------------------------------------------

def test_app_pages_need_sign_in(client):
    for page in ("/today", "/calendar", "/insights", "/settings"):
        r = client.get(page)
        assert r.status_code == 302 and r.headers["Location"].startswith("/signin?next=")
    for page in ("/", "/signin", "/about"):
        assert client.get(page).status_code == 200
    sign_in(client)
    assert client.get("/today").status_code == 200


def test_unknown_or_unsafe_pages_404(client):
    assert client.get("/nope").status_code == 404
    assert client.get("/..%2Fapp%2Fconfig").status_code == 404
    assert client.get("/js/../../app/config.py").status_code == 404


@pytest.mark.parametrize("env,expected", [("dev", "UAT"), ("uat", "UAT")])
def test_banner_outside_production(tmp_path, env, expected):
    app = make_app(tmp_path, MOODBEE_ENV=env)
    html = app.test_client().get("/").get_data(as_text=True)
    assert 'class="env-banner"' in html and expected in html
    assert app.test_client().get("/api/meta").get_json()["banner"].startswith(expected)


def test_banner_never_in_production(tmp_path):
    app = make_app(tmp_path, MOODBEE_ENV="production")
    client = app.test_client()
    for page in ("/", "/signin", "/about"):
        html = client.get(page, base_url="https://www.moodbee.org").get_data(as_text=True)
        assert "env-banner" not in html and "UAT" not in html and "Local" not in html
    assert client.get("/api/meta", base_url="https://www.moodbee.org").get_json()["banner"] is None


def test_banner_text_counts_commits(monkeypatch):
    from app import banner
    monkeypatch.setattr(banner, "commits_ahead_of_live", lambda: 7)
    assert banner.banner_text("uat") == "UAT · 7 commits ahead of live"
    monkeypatch.setattr(banner, "commits_ahead_of_live", lambda: 1)
    assert banner.banner_text("uat") == "UAT · 1 commit ahead of live"
    monkeypatch.setattr(banner, "commits_ahead_of_live", lambda: 0)
    assert banner.banner_text("uat") == "UAT · 0 commits ahead of live"
    assert banner.banner_text("dev") == "UAT · 0 commits ahead of live"  # local copies show the same banner
    assert banner.banner_text("production") is None


def test_banner_counts_against_origin_main_then_main(monkeypatch):
    from app import banner
    asked = []

    def fake_count(ref):
        asked.append(ref)
        return None if ref == "origin/main" else 4

    monkeypatch.setattr(banner, "_git_count", fake_count)
    assert banner.commits_ahead_of_live() == 4 and asked == ["origin/main", "main"]


def test_banner_without_git_falls_back(monkeypatch):
    from app import banner

    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(banner.subprocess, "run", no_git)
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    assert banner.banner_text("uat") == "UAT"
    monkeypatch.setenv("RENDER_GIT_COMMIT", "0123456789abcdef")
    assert banner.banner_text("uat") == "UAT · version 0123456"


def test_banner_error_never_stops_start(monkeypatch, tmp_path):
    from app import banner

    def broken():
        raise RuntimeError("odd git")

    monkeypatch.setattr(banner, "commits_ahead_of_live", broken)
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    app = make_app(tmp_path, MOODBEE_ENV="uat")
    assert app.test_client().get("/api/meta").get_json()["banner"] == "UAT"


def test_banner_is_worked_out_once_at_start(monkeypatch, tmp_path):
    from app import banner
    calls = []
    monkeypatch.setattr(banner, "commits_ahead_of_live", lambda: calls.append(1) or 2)
    client = make_app(tmp_path, MOODBEE_ENV="uat").test_client()
    for _ in range(3):
        client.get("/")
        client.get("/api/meta")
    assert len(calls) == 1


# --- Config -------------------------------------------------------------------------------------

def test_production_refuses_to_start_without_secret_key(tmp_path, monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("MOODBEE_ENV", "production")
    with pytest.raises(config.ConfigError):
        config.load({"DATA_DIR": tmp_path})


def test_dev_generates_secret_key_once(tmp_path, monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("MOODBEE_ENV", "dev")
    first = config.load({"DATA_DIR": tmp_path})["SECRET_KEY"]
    assert len(first) > 40 and f"SECRET_KEY={first}" in (tmp_path / ".env").read_text()
    monkeypatch.delenv("SECRET_KEY")
    assert config.load({"DATA_DIR": tmp_path})["SECRET_KEY"] == first


def test_database_url_for_render(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host/db")
    assert config.database_url(tmp_path) == "postgresql+psycopg://u:p@host/db"
    monkeypatch.delenv("DATABASE_URL")
    assert config.database_url(tmp_path).endswith("/moodbee.db")


def test_migration_matches_models(tmp_path):
    """The migration builds the same tables as the models."""
    from flask_migrate import upgrade
    app = make_app(tmp_path, SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    with app.app_context():
        db.drop_all()
        upgrade()
        tables = set(db.inspect(db.engine).get_table_names())
    assert {"user", "login_code", "auth_token", "mood_entry", "tag", "entry_tag", "daily_weather",
            "ai_summary", "sign_in_event", "alembic_version"} <= tables
