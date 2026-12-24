"""Sign-in limits, the Turnstile check, Host names, sliding session cookies, bots, start-up checks and cleanup."""
import importlib.util
import logging
from datetime import timedelta

import pytest

from app import config, mail
from app.api import auth as auth_api
from app.extensions import limiter
from app.models import AuthToken, LoginCode, SignInEvent, User, db, utcnow
from app.security import CSP, host_allowed
from conftest import csrf, last_code, make_app, post, sign_in


def call(client, path, body, ip="127.0.0.1", **headers):
    """POST like the sign-in page does, from the network `ip`."""
    headers.setdefault("X-CSRF-Token", csrf(client))
    return client.post(path, json=body, headers=headers, environ_base={"REMOTE_ADDR": ip})


def wrong(code: str) -> str:
    return "000000" if code != "000000" else "111111"


# --- codes sent per network ----------------------------------------------------------------------

def test_codes_per_network_per_day_survive_restarts(client):
    for i in range(auth_api.IP_CODES_PER_DAY):
        limiter.reset()  # a restart: memory limits are gone, the database ones stay
        assert call(client, "/api/auth/start", {"email": f"u{i}@example.com"}).status_code == 200
    limiter.reset()
    r = call(client, "/api/auth/start", {"email": "one-more@example.com"})
    assert r.status_code == 429 and "network" in r.get_json()["error"]
    # Another network is unaffected.
    assert call(client, "/api/auth/start", {"email": "one-more@example.com"}, ip="10.9.9.9").status_code == 200


def test_ipv6_addresses_in_one_slash_64_count_together(client):
    for i in range(auth_api.IP_CODES_PER_DAY):
        limiter.reset()
        assert call(client, "/api/auth/start", {"email": f"u{i}@example.com"}, ip=f"2001:db8:1:1::{i + 1}").status_code == 200
    limiter.reset()
    assert call(client, "/api/auth/start", {"email": "x@example.com"}, ip="2001:db8:1:1::ff").status_code == 429
    assert call(client, "/api/auth/start", {"email": "x@example.com"}, ip="2001:db8:1:2::1").status_code == 200


def test_warning_logged_when_new_sign_ups_pause(app, client, caplog):
    app.config["SIGNIN_EMAIL_DAILY_CAP"] = 5
    with caplog.at_level(logging.WARNING):
        for i in range(4):
            assert call(client, "/api/auth/start", {"email": f"n{i}@example.com"}, ip=f"10.0.0.{i}").status_code == 200
    assert any("80%" in r.getMessage() for r in caplog.records)


# --- wrong codes: per address and network, plus a ceiling per address ----------------------------

def test_strangers_wrong_codes_do_not_lock_the_owner_out(client):
    email = "owner@example.com"
    stranger = "203.0.113.7"
    for _ in range(auth_api.FAILS_PER_NETWORK // auth_api.MAX_ATTEMPTS):
        limiter.reset()
        call(client, "/api/auth/start", {"email": email}, ip=stranger)
        for _ in range(auth_api.MAX_ATTEMPTS):
            call(client, "/api/auth/verify", {"email": email, "code": wrong(last_code(email))}, ip=stranger)
    limiter.reset()
    call(client, "/api/auth/start", {"email": email}, ip=stranger)
    r = call(client, "/api/auth/verify", {"email": email, "code": last_code(email)}, ip=stranger)
    assert r.status_code == 429  # the stranger's network is done for today

    # The owner, at home on another network, still gets in.
    assert call(client, "/api/auth/start", {"email": email}, ip="198.51.100.2").status_code == 200
    r = call(client, "/api/auth/verify", {"email": email, "code": last_code(email)}, ip="198.51.100.2")
    assert r.status_code == 200


def test_wrong_codes_have_a_ceiling_per_address_across_networks(client):
    email = "target@example.com"
    networks = auth_api.FAILS_PER_DAY // auth_api.FAILS_PER_NETWORK
    for n in range(networks):
        ip = f"203.0.113.{n + 1}"
        for _ in range(auth_api.FAILS_PER_NETWORK // auth_api.MAX_ATTEMPTS):
            limiter.reset()
            assert call(client, "/api/auth/start", {"email": email}, ip=ip).status_code == 200
            for _ in range(auth_api.MAX_ATTEMPTS):
                call(client, "/api/auth/verify", {"email": email, "code": wrong(last_code(email))}, ip=ip)
    limiter.reset()
    call(client, "/api/auth/start", {"email": email}, ip="198.51.100.50")
    r = call(client, "/api/auth/verify", {"email": email, "code": last_code(email)}, ip="198.51.100.50")
    assert r.status_code == 429


def test_wrong_tries_counted_in_the_database(app, client):
    call(client, "/api/auth/start", {"email": "a@example.com"})
    code = last_code("a@example.com")
    r = call(client, "/api/auth/verify", {"email": "a@example.com", "code": wrong(code)})
    assert r.get_json()["tries_left"] == 4
    with app.app_context():
        assert db.session.execute(db.select(LoginCode.attempts)).scalar_one() == 1


# --- Turnstile ------------------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload


@pytest.fixture
def turnstile_app(tmp_path):
    return make_app(tmp_path, TURNSTILE_SITE_KEY="site-key-for-tests", TURNSTILE_SECRET_KEY="secret-for-tests")


def test_turnstile_off_by_default(client):
    meta = client.get("/api/meta").get_json()
    assert meta["turnstile_site_key"] is None
    csp = client.get("/api/meta").headers["Content-Security-Policy"]
    assert csp == CSP and "challenges.cloudflare.com" not in csp


def test_turnstile_on_needs_a_passed_check(turnstile_app, monkeypatch):
    client = turnstile_app.test_client()
    meta = client.get("/api/meta")
    assert meta.get_json()["turnstile_site_key"] == "site-key-for-tests"
    csp = meta.headers["Content-Security-Policy"]
    assert "script-src 'self' https://challenges.cloudflare.com" in csp
    assert "frame-src https://challenges.cloudflare.com" in csp

    # No token: refused before anything is sent (and Cloudflare isn't even asked).
    r = post(client, "/api/auth/start", {"email": "a@example.com"})
    assert r.status_code == 400 and r.get_json()["turnstile"] is True and mail.outbox == []

    seen = {}

    def fake_post(url, data=None, timeout=None, **kwargs):
        seen.update(url=url, data=data)
        return FakeResponse({"success": data["response"] == "good-token"})

    monkeypatch.setattr(auth_api.requests, "post", fake_post)
    r = post(client, "/api/auth/start", {"email": "a@example.com", "turnstile": "bad-token"})
    assert r.status_code == 400 and mail.outbox == []
    r = post(client, "/api/auth/start", {"email": "a@example.com", "turnstile": "good-token"})
    assert r.status_code == 200 and len(mail.outbox) == 1
    assert seen["url"] == auth_api.TURNSTILE_VERIFY_URL and seen["data"]["secret"] == "secret-for-tests"


def test_turnstile_unreachable_fails_closed(turnstile_app, monkeypatch):
    import requests

    def down(*args, **kwargs):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(auth_api.requests, "post", down)
    r = post(turnstile_app.test_client(), "/api/auth/start", {"email": "a@example.com", "turnstile": "t"})
    assert r.status_code == 400 and mail.outbox == []


def test_turnstile_needs_both_keys(tmp_path):
    app = make_app(tmp_path, TURNSTILE_SITE_KEY="only-the-site-key")
    assert app.config["TURNSTILE_ON"] is False
    assert app.test_client().get("/api/meta").get_json()["turnstile_site_key"] is None


# --- Host names -----------------------------------------------------------------------------------

def test_unknown_host_refused_on_uat(tmp_path):
    client = make_app(tmp_path, MOODBEE_ENV="uat").test_client()
    token = csrf(client)
    r = client.post("/api/uat/sign-in", json={}, headers={"X-CSRF-Token": token, "Host": "evil.example"})
    assert r.status_code == 400
    r = client.post("/api/uat/sign-in", json={}, headers={"X-CSRF-Token": token, "Host": "evil.example:5101"})
    assert r.status_code == 400
    assert client.get("/", headers={"Host": "evil.example"}).status_code == 400
    r = client.post("/api/uat/sign-in", json={}, headers={"X-CSRF-Token": token, "Host": "localhost:5101"})
    assert r.status_code == 200


@pytest.mark.parametrize("host, ok", [
    ("localhost", True), ("localhost:5101", True), ("127.0.0.1:80", True), ("[::1]:5101", True), ("[::1]", True),
    ("LOCALHOST", True), ("evil.example", False), ("localhost.evil.example", False), ("127.0.0.1.nip.io", False),
    ("[::2]", False), ("localhost:abc", False), ("", False), ("[::1]x", False),
])
def test_local_host_names(host, ok):
    assert host_allowed(host, config.LOCAL_HOSTS) is ok


@pytest.mark.parametrize("host, ok", [
    ("moodbee.org", True), ("www.moodbee.org", True), ("moodbee.onrender.com", True), ("onrender.com", False),
    ("evil.moodbee.org", False), ("moodbee.org.evil.example", False), ("localhost", False),
])
def test_production_host_names(host, ok):
    assert host_allowed(host, config.PRODUCTION_HOSTS) is ok


def test_health_check_answers_any_host(client):
    assert client.get("/api/meta", headers={"Host": "10.0.0.5:10000"}).status_code == 200


# --- the session cookie slides with the session ---------------------------------------------------

def _session_headers(response, name="mb_session"):
    return [h for h in response.headers.getlist("Set-Cookie") if h.startswith(f"{name}=")]


def _age_session(app, minutes=11):
    with app.app_context():
        token = db.session.execute(db.select(AuthToken)).scalar_one()
        token.last_used_at = utcnow() - timedelta(minutes=minutes)
        token.expires_at = utcnow() + timedelta(days=2)
        db.session.commit()


def test_cookie_is_sent_again_when_the_session_is_extended(app, client):
    sign_in(client)
    assert _session_headers(client.get("/api/me")) == []  # used just now: nothing to extend

    _age_session(app)
    r = client.get("/api/me")
    assert r.status_code == 200
    [header] = _session_headers(r)
    assert f"Max-Age={30 * 24 * 3600}" in header and "HttpOnly" in header
    with app.app_context():
        token = db.session.execute(db.select(AuthToken)).scalar_one()
        assert token.expires_at > utcnow() + timedelta(days=29)


def test_sign_out_after_a_long_pause_still_clears_the_cookie(app, client):
    sign_in(client)
    _age_session(app)
    r = post(client, "/api/auth/signout")
    [header] = _session_headers(r)
    assert "Max-Age=0" in header or "expires=Thu, 01 Jan 1970" in header
    assert client.get("/api/me").status_code == 401


def test_production_cookie_uses_host_prefix(tmp_path):
    app = make_app(tmp_path, MOODBEE_ENV="production")
    client = app.test_client()
    sign_in(client)
    assert client.get_cookie("__Host-mb_session") is not None and client.get_cookie("mb_session") is None
    assert client.get("/api/me", base_url="https://localhost").status_code == 200


def test_production_cookie_flags(tmp_path):
    app = make_app(tmp_path, MOODBEE_ENV="production")
    client = app.test_client()
    post(client, "/api/auth/start", {"email": "a@example.com"})
    r = post(client, "/api/auth/verify", {"email": "a@example.com", "code": last_code("a@example.com")})
    [header] = _session_headers(r, "__Host-mb_session")
    assert "Secure" in header and "Path=/" in header and "Domain" not in header


# --- simulated accounts never sign in ------------------------------------------------------------

def test_bots_get_no_code_and_cannot_verify(app, client):
    with app.app_context():
        db.session.add(User(email="bee1@bots.moodbee.invalid", is_bot=True))
        db.session.commit()
    r = post(client, "/api/auth/start", {"email": "bee1@bots.moodbee.invalid"})
    stranger = post(client, "/api/auth/start", {"email": "nobody@example.com"})
    assert r.status_code == 200 and r.get_json() == stranger.get_json()  # same answer as anyone
    assert [m["to"] for m in mail.outbox] == ["nobody@example.com"]

    # Even a code planted for it is refused.
    with app.app_context():
        db.session.add(LoginCode(email="bee1@bots.moodbee.invalid", code_hash=auth_api.hash_code(
            "bee1@bots.moodbee.invalid", "123456"), expires_at=utcnow() + timedelta(minutes=5)))
        db.session.commit()
    r = post(client, "/api/auth/verify", {"email": "bee1@bots.moodbee.invalid", "code": "123456"})
    assert r.status_code == 400 and client.get("/api/me").status_code == 401


@pytest.mark.parametrize("script", ["seed_bots", "seed_demo", "simulate_user"])
def test_seed_scripts_refuse_a_hosted_database(script, tmp_path, monkeypatch):
    path = config.ROOT / "scripts" / f"{script}.py"
    if not path.exists():
        pytest.skip(f"{script}.py not in this checkout")
    monkeypatch.setenv("MOODBEE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MOODBEE_ENV", "dev")
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host/db")
    monkeypatch.setattr("sys.argv", [script, "someone@example.com"] if script == "seed_demo" else [script])
    spec = importlib.util.spec_from_file_location(f"script_{script}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with pytest.raises(SystemExit) as stop:
        module.main()
    assert "DATABASE_URL" in str(stop.value)


# --- start-up checks ------------------------------------------------------------------------------

def test_render_server_must_run_production(tmp_path, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.delenv("MOODBEE_ENV", raising=False)
    with pytest.raises(config.ConfigError):
        config.load({"DATA_DIR": tmp_path})
    monkeypatch.setenv("MOODBEE_ENV", "uat")
    with pytest.raises(config.ConfigError):
        config.load({"DATA_DIR": tmp_path})


def test_production_with_resend_needs_mail_from(tmp_path, monkeypatch):
    monkeypatch.setenv("MOODBEE_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "x" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@host/db")
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.delenv("MAIL_FROM", raising=False)
    with pytest.raises(config.ConfigError):
        config.load({"DATA_DIR": tmp_path})
    monkeypatch.setenv("MAIL_FROM", "Moodbee <hello@moodbee.org>")
    assert config.load({"DATA_DIR": tmp_path})["MAIL_FROM"] == "Moodbee <hello@moodbee.org>"


# --- old rows are cleaned up ---------------------------------------------------------------------

def test_expired_rows_are_deleted(app, client):
    sign_in(client, "keep@example.com")
    with app.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        old = utcnow() - timedelta(days=2)
        db.session.add(AuthToken(user=user, kind="web", token_hash="f" * 64, created_at=old, last_used_at=old,
                                 expires_at=old))
        db.session.add(LoginCode(email="gone@example.com", code_hash="0" * 64, expires_at=old))
        db.session.add(SignInEvent(email_key="e" * 64, kind="sent", created_at=old))
        db.session.commit()
        auth_api.clean_up_old_rows(force=True)
        db.session.commit()
        assert db.session.execute(db.select(db.func.count(AuthToken.id))).scalar() == 1  # the live session
        assert db.session.execute(db.select(LoginCode).where(LoginCode.email == "gone@example.com")).first() is None
        assert db.session.execute(db.select(SignInEvent).where(SignInEvent.email_key == "e" * 64)).first() is None


def test_cleanup_runs_from_sign_in_at_most_hourly(app, client):
    post(client, "/api/auth/start", {"email": "a@example.com"})
    with app.app_context():
        db.session.add(LoginCode(email="gone@example.com", code_hash="0" * 64, expires_at=utcnow() - timedelta(1)))
        db.session.commit()
    post(client, "/api/auth/start", {"email": "b@example.com"})  # within the hour: left for later
    with app.app_context():
        assert db.session.execute(db.select(LoginCode).where(LoginCode.email == "gone@example.com")).first()
