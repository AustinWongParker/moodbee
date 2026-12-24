"""Regression tests for the findings in docs/security-review.md. Each one failed before its fix."""
import pytest

from app import config, mail
from app.extensions import limiter
from app.models import AiSummary, AuthToken, LoginCode, SignInEvent, User, db
from conftest import csrf, last_code, make_app, post, sign_in


def _wrong(code: str) -> str:
    return "000000" if code != "000000" else "111111"


# --- S1: guessing codes across many re-sent codes and restarts -----------------------------------

def test_wrong_codes_are_capped_per_email_across_resent_codes(client):
    """Memory rate limits reset on every restart (Render free sleeps after 15 idle minutes). The cap on wrong
    codes per email per day lives in the database, so re-sending codes does not give fresh guesses."""
    email = "victim@example.com"
    for _ in range(3):
        limiter.reset()  # a restart, or a fresh IP
        post(client, "/api/auth/start", {"email": email})
        code = last_code(email)
        for _ in range(5):
            post(client, "/api/auth/verify", {"email": email, "code": _wrong(code)})
    limiter.reset()
    post(client, "/api/auth/start", {"email": email})
    r = post(client, "/api/auth/verify", {"email": email, "code": last_code(email)})
    assert r.status_code == 429  # even the right code: too many wrong ones today
    assert client.get("/api/me").status_code == 401


def test_codes_sent_per_email_per_day_survive_restarts(client):
    email = "a@example.com"
    for _ in range(10):
        limiter.reset()
        assert post(client, "/api/auth/start", {"email": email}).status_code == 200
    limiter.reset()
    assert post(client, "/api/auth/start", {"email": email}).status_code == 429
    assert len(mail.outbox) == 10


def test_right_code_clears_wrong_tries(client):
    email = "a@example.com"
    post(client, "/api/auth/start", {"email": email})
    code = last_code(email)
    for _ in range(4):
        post(client, "/api/auth/verify", {"email": email, "code": _wrong(code)})
    assert post(client, "/api/auth/verify", {"email": email, "code": code}).status_code == 200


def test_throttle_rows_hold_no_email_or_ip(app, client):
    post(client, "/api/auth/start", {"email": "private@example.com"})
    with app.app_context():
        rows = db.session.execute(db.select(SignInEvent)).scalars().all()
        assert len(rows) == 2  # one for the address, one for the network
        for row in rows:
            assert "private" not in row.email_key and "127.0.0.1" not in row.email_key


# --- S2: site-wide cap on sign-in emails --------------------------------------------------------

def _start_from(client, email, ip):
    """POST /api/auth/start from another network."""
    token = csrf(client)
    return client.post("/api/auth/start", json={"email": email}, headers={"X-CSRF-Token": token},
                       environ_base={"REMOTE_ADDR": ip})


def test_site_wide_daily_email_cap(app, client):
    """New sign-ups stop at 80% of the cap; the rest is kept for people who already have an account."""
    app.config["SIGNIN_EMAIL_DAILY_CAP"] = 5
    with app.app_context():
        db.session.add(User(email="old@example.com"))
        db.session.commit()
    others = [app.test_client() for _ in range(6)]  # different networks, so the per-network limit stays out of it
    for i in range(4):
        assert _start_from(others[i], f"r{i}@example.com", f"10.0.0.{i}").status_code == 200
    r = _start_from(others[4], "r9@example.com", "10.0.0.9")
    assert r.status_code == 503 and len(mail.outbox) == 4
    r = _start_from(others[5], "old@example.com", "10.0.1.1")
    assert r.status_code == 200 and len(mail.outbox) == 5
    r = _start_from(others[5], "old@example.com", "10.0.1.1")
    assert r.status_code == 503 and len(mail.outbox) == 5


# --- S3: AI summary bought twice by parallel requests -------------------------------------------

def test_parallel_summary_requests_call_claude_once(app, client):
    from test_ai_summary import FakeClient, opt_in, setup_user
    setup_user(app, client)
    opt_in(client)
    second = {}

    class Racing(FakeClient):
        def create(self, **kwargs):
            if not second:  # a second request arrives while the first is still waiting for Claude
                second["status"] = post(client, "/api/insights/summary").status_code
            return super().create(**kwargs)

    fake = Racing()
    app.config["ANTHROPIC_CLIENT_FACTORY"] = lambda key: fake
    assert post(client, "/api/insights/summary").status_code == 200
    assert second["status"] == 429
    assert len(fake.requests) == 1
    with app.app_context():
        assert db.session.execute(db.select(db.func.count(AiSummary.id))).scalar_one() == 1


def test_failed_summary_frees_the_reservation(app, client):
    from test_ai_summary import FakeClient, opt_in, setup_user
    setup_user(app, client)
    opt_in(client)
    app.config["ANTHROPIC_CLIENT_FACTORY"] = lambda key: FakeClient(text="")
    assert post(client, "/api/insights/summary").status_code == 502
    status = client.get("/api/insights/summary").get_json()
    assert status["available"] and status["latest"] is None
    app.config["ANTHROPIC_CLIENT_FACTORY"] = lambda key: FakeClient()
    assert post(client, "/api/insights/summary").status_code == 200


# --- S4: unsafe production config ---------------------------------------------------------------

LEAKED = "gdsfGFDH356264^$#^DsfgdfhdH#%@%^@"


@pytest.mark.parametrize("key", [LEAKED, "yeah, not actually a secret", "short-key"])
def test_production_refuses_leaked_or_weak_secret_key(tmp_path, monkeypatch, key):
    monkeypatch.setenv("MOODBEE_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", key)
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host/db")
    with pytest.raises(config.ConfigError):
        config.load({"DATA_DIR": tmp_path})


def test_leaked_key_refused_everywhere(tmp_path, monkeypatch):
    monkeypatch.setenv("MOODBEE_ENV", "dev")
    monkeypatch.setenv("SECRET_KEY", LEAKED)
    with pytest.raises(config.ConfigError):
        config.load({"DATA_DIR": tmp_path})


def test_production_refuses_to_run_without_a_database_url(tmp_path, monkeypatch):
    """Without DATABASE_URL production would quietly write everyone's diary to a throwaway SQLite file."""
    monkeypatch.setenv("MOODBEE_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "x" * 64)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(config.ConfigError):
        config.load({"DATA_DIR": tmp_path})


def test_production_starts_with_safe_config(tmp_path, monkeypatch):
    monkeypatch.setenv("MOODBEE_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "x" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host/db")
    assert config.load({"DATA_DIR": tmp_path})["MOODBEE_ENV"] == "production"


# --- S5: CSRF skipped for any request carrying the phone-app header -----------------------------

def test_app_header_does_not_skip_csrf_for_cookie_sessions(client):
    sign_in(client)
    r = client.patch("/api/me", json={"ai_summary_opt_in": True}, headers={"X-Moodbee-Client": "app"})
    assert r.status_code == 403
    r = client.post("/api/auth/signout-everywhere", json={}, headers={"X-Moodbee-Client": "app"})
    assert r.status_code == 403
    assert client.get("/api/me").status_code == 200


# --- S6: weather proxy and place search can be hammered -----------------------------------------

def test_weather_reset_is_rate_limited(client):
    sign_in(client)
    codes = [post(client, "/api/insights/weather/reset").status_code for _ in range(12)]
    assert codes[:10] == [200] * 10 and codes[-1] == 429


def test_insights_are_rate_limited_per_user(client):
    sign_in(client)
    codes = [client.get("/api/insights?days=30").status_code for _ in range(31)]
    assert codes[:30] == [200] * 30 and codes[-1] == 429


def test_location_changes_are_rate_limited(client):
    sign_in(client)
    codes = [post(client, "/api/me", {"location": {"latitude": 50 + i / 10, "longitude": 0}},
                  method="PATCH").status_code for i in range(31)]
    assert codes[:30] == [200] * 30 and codes[-1] == 429


# --- S7: open redirect through ?next= ------------------------------------------------------------

def test_signin_next_is_checked_by_origin_not_by_pattern():
    """`/%09/evil.example` (a tab) passed the old pattern; browsers drop the tab and go to //evil.example."""
    js = (config.WEB_DIR / "js" / "pages" / "signin.js").read_text(encoding="utf-8")
    assert "new URL(" in js and "location.origin" in js
    assert r"/^\/(?![/\\])/" not in js


# --- S8: lax email pattern ----------------------------------------------------------------------

@pytest.mark.parametrize("email", ["<a@example.com>", "a@example.com>", '"a"@example.com', "a;b@example.com",
                                   "a@exa_mple.com", "a@-example.com", "a@example..com", "a\u00a0@example.com"])
def test_odd_email_addresses_rejected(client, email):
    assert post(client, "/api/auth/start", {"email": email}).status_code == 400
    assert mail.outbox == []


@pytest.mark.parametrize("email", ["first.last+tag@example.co.uk", "o'brien@mail.example.com", "x_y-z@sub-1.example.org"])
def test_normal_email_addresses_accepted(client, email):
    assert post(client, "/api/auth/start", {"email": email}).status_code == 200


# --- S9: private pages kept in the browser after sign-out ---------------------------------------

def test_app_pages_are_not_stored(client):
    sign_in(client)
    for page in ("/today", "/calendar", "/insights", "/settings"):
        assert client.get(page).headers["Cache-Control"] == "no-store", page


# --- S10: account deletion and export completeness ----------------------------------------------

def test_delete_account_also_removes_pending_codes(app, client):
    sign_in(client, "a@example.com")
    post(client, "/api/auth/start", {"email": "a@example.com"})
    assert post(client, "/api/me", {"confirm": True}, method="DELETE").status_code == 200
    with app.app_context():
        assert db.session.execute(db.select(LoginCode)).scalars().all() == []
        # Only the per-network counts stay (they don't name the address) until they are a day old.
        left = db.session.execute(db.select(SignInEvent.email_key)).scalars().all()
        assert left and all(key.startswith("ip:") for key in left)


def test_export_lists_sign_ins(client):
    sign_in(client)
    data = client.get("/api/me/export").get_json()
    assert len(data["sessions"]) == 1
    assert set(data["sessions"][0]) == {"kind", "label", "created_at", "last_used_at", "expires_at"}
    assert data["user"]["last_login_at"]


# --- Things that already held (kept as regression tests) ---------------------------------------

@pytest.mark.parametrize("path", [
    "/css/..%2f..%2fapp%2fconfig.py", "/js/%2e%2e/%2e%2e/app/config.py", "/img/..\\..\\app\\config.py",
    "/css/../../.gitignore", "/.env", "/data/.env", "/.git/config", "/js/..%5c..%5capp%5cconfig.py",
    "/sw.js/../app/config.py", "/manifest.webmanifest/..%2f..%2fapp%2fconfig.py",
])
def test_no_path_traversal(client, path):
    r = client.get(path)
    assert r.status_code in (404, 308) and b"SECRET_KEY" not in r.data and b"data/" not in r.data


def test_server_errors_do_not_leak_details(tmp_path):
    app = make_app(tmp_path, TESTING=False, PROPAGATE_EXCEPTIONS=False)

    @app.get("/api/boom")
    def boom():
        raise RuntimeError("secret detail /path/to/file.py")

    r = app.test_client().get("/api/boom")
    assert r.status_code == 500 and b"secret detail" not in r.data and b"Traceback" not in r.data


def test_bearer_requests_never_use_the_cookie(app, client):
    """A request with an Authorization header skips CSRF, so it must never be signed in by cookie."""
    sign_in(client)
    r = client.patch("/api/me", json={"ai_summary_opt_in": True}, headers={"Authorization": "Basic Zm9vOmJhcg=="})
    assert r.status_code == 401


def test_another_users_ids_in_the_body_are_refused(app, client):
    sign_in(client, "a@example.com")
    with app.app_context():
        a = db.session.execute(db.select(User).where(User.email == "a@example.com")).scalar_one()
        a_tag = a.tags[0].id
    other = app.test_client()
    sign_in(other, "b@example.com")
    r = post(other, "/api/entries", {"date": "2026-12-01", "slot": "morning", "mood": 3, "tag_ids": [a_tag]})
    assert r.status_code == 400
    assert post(other, f"/api/tags/{a_tag}", {"name": "mine now"}, method="PATCH").status_code == 404


def test_signout_everywhere_revokes_phone_tokens(app, client):
    from conftest import app_token
    sign_in(client, "phone@example.com")
    token = app_token(app.test_client(), "phone@example.com")
    assert post(client, "/api/auth/signout-everywhere").status_code == 200
    assert client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    with app.app_context():
        assert db.session.execute(db.select(AuthToken)).scalars().all() == []


# --- S11: email addresses in production logs ----------------------------------------------------

def test_resend_errors_do_not_log_the_address(tmp_path, monkeypatch, caplog):
    import requests
    from types import SimpleNamespace
    app = make_app(tmp_path, MAIL_BACKEND="resend", RESEND_API_KEY="re_test")
    monkeypatch.setattr(requests, "post", lambda *a, **k: SimpleNamespace(
        status_code=422, text='{"message": "Invalid `to` field: secret.person@example.com"}'))
    client = app.test_client()
    with caplog.at_level("INFO"):
        r = post(client, "/api/auth/start", {"email": "secret.person@example.com"})
    assert r.status_code == 502
    assert "secret.person" not in caplog.text and "422" in caplog.text
