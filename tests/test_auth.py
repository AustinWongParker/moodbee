"""Passwordless sign-in: codes, expiry, single use, attempt limit, rate limits, no account enumeration."""
from datetime import timedelta

from app import mail
from app.models import AuthToken, LoginCode, Tag, User, db, utcnow
from conftest import last_code, post, sign_in


def test_sign_up_creates_account_with_starter_tags(app, client):
    user = sign_in(client, "New@Example.com ")
    assert user["email"] == "new@example.com"
    assert user["timezone"] == "Europe/London"
    assert user["ai_summary_opt_in"] is False
    with app.app_context():
        u = db.session.execute(db.select(User)).scalar_one()
        names = {t.name for t in db.session.execute(db.select(Tag).where(Tag.user_id == u.id)).scalars()}
        assert {"walked the dog", "coffee", "slept badly", "work stress"} <= names
        assert len(names) == 10
    assert client.get("/api/me").get_json()["user"]["email"] == "new@example.com"


def test_code_is_stored_hashed(app, client):
    post(client, "/api/auth/start", {"email": "a@example.com"})
    code = last_code("a@example.com")
    with app.app_context():
        row = db.session.execute(db.select(LoginCode)).scalar_one()
        assert code not in row.code_hash and len(row.code_hash) == 64


def test_same_response_whether_or_not_account_exists(client):
    sign_in(client, "exists@example.com")
    post(client, "/api/auth/signout")
    a = post(client, "/api/auth/start", {"email": "exists@example.com"})
    b = post(client, "/api/auth/start", {"email": "nobody@example.com"})
    assert a.status_code == b.status_code == 200
    assert a.get_json() == b.get_json()


def test_invalid_email_rejected(client):
    assert post(client, "/api/auth/start", {"email": "not-an-email"}).status_code == 400
    assert post(client, "/api/auth/start", {"email": ["x"]}).status_code == 400


def test_code_is_single_use(client):
    post(client, "/api/auth/start", {"email": "a@example.com"})
    code = last_code("a@example.com")
    assert post(client, "/api/auth/verify", {"email": "a@example.com", "code": code}).status_code == 200
    post(client, "/api/auth/signout")
    assert post(client, "/api/auth/verify", {"email": "a@example.com", "code": code}).status_code == 400


def test_code_expires_after_10_minutes(app, client):
    post(client, "/api/auth/start", {"email": "a@example.com"})
    code = last_code("a@example.com")
    with app.app_context():
        row = db.session.execute(db.select(LoginCode)).scalar_one()
        assert timedelta(minutes=9) < row.expires_at - utcnow() <= timedelta(minutes=10)
        row.expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
    r = post(client, "/api/auth/verify", {"email": "a@example.com", "code": code})
    assert r.status_code == 400 and "expired" in r.get_json()["error"]


def test_five_wrong_tries_kill_the_code(client):
    post(client, "/api/auth/start", {"email": "a@example.com"})
    code = last_code("a@example.com")
    wrong = "000000" if code != "000000" else "111111"
    for left in (4, 3, 2, 1):
        r = post(client, "/api/auth/verify", {"email": "a@example.com", "code": wrong})
        assert r.status_code == 400 and r.get_json()["tries_left"] == left
    r = post(client, "/api/auth/verify", {"email": "a@example.com", "code": wrong})
    assert "Too many" in r.get_json()["error"]
    # Even the right code no longer works: a new one is needed.
    assert post(client, "/api/auth/verify", {"email": "a@example.com", "code": code}).status_code == 400


def test_new_code_replaces_old_one(client):
    post(client, "/api/auth/start", {"email": "a@example.com"})
    first = last_code("a@example.com")
    post(client, "/api/auth/start", {"email": "a@example.com"})
    second = last_code("a@example.com")
    if first != second:
        assert post(client, "/api/auth/verify", {"email": "a@example.com", "code": first}).status_code == 400
    assert post(client, "/api/auth/verify", {"email": "a@example.com", "code": second}).status_code == 200


def test_rate_limit_per_email(client):
    for _ in range(3):
        assert post(client, "/api/auth/start", {"email": "a@example.com"}).status_code == 200
    r = post(client, "/api/auth/start", {"email": "a@example.com"})
    assert r.status_code == 429 and r.get_json()["error"]
    # Another address from the same browser is still fine.
    assert post(client, "/api/auth/start", {"email": "b@example.com"}).status_code == 200


def test_rate_limit_per_ip(client):
    codes = [post(client, "/api/auth/start", {"email": f"user{i}@example.com"}).status_code for i in range(7)]
    assert codes[:5] == [200] * 5 and 429 in codes[5:]


def test_session_cookie_flags_and_rotation(app, client):
    post(client, "/api/auth/start", {"email": "a@example.com"})
    r = post(client, "/api/auth/verify", {"email": "a@example.com", "code": last_code("a@example.com")})
    header = next(h for h in r.headers.getlist("Set-Cookie") if h.startswith("mb_session="))
    assert "HttpOnly" in header and "SameSite=Lax" in header
    first = client.get_cookie("mb_session").value

    # Signing in again in the same browser replaces (and revokes) the old session.
    sign_in(client, "a@example.com")
    second = client.get_cookie("mb_session").value
    assert first != second
    with app.app_context():
        assert db.session.execute(db.select(db.func.count(AuthToken.id))).scalar() == 1


def test_secure_cookie_outside_dev(tmp_path):
    from conftest import make_app
    app = make_app(tmp_path, MOODBEE_ENV="uat")
    client = app.test_client()
    post(client, "/api/auth/start", {"email": "a@example.com"})
    r = post(client, "/api/auth/verify", {"email": "a@example.com", "code": last_code("a@example.com")})
    header = next(h for h in r.headers.getlist("Set-Cookie") if h.startswith("mb_session="))
    assert "Secure" in header


def test_signout_and_signout_everywhere(client, app):
    sign_in(client, "a@example.com")
    other = app.test_client()
    sign_in(other, "a@example.com")
    assert post(client, "/api/auth/signout").status_code == 200
    assert client.get("/api/me").status_code == 401
    assert other.get("/api/me").status_code == 200

    sign_in(client, "a@example.com")
    assert post(client, "/api/auth/signout-everywhere").status_code == 200
    assert client.get("/api/me").status_code == 401
    assert other.get("/api/me").status_code == 401


def test_expired_session_is_rejected(app, client):
    sign_in(client)
    with app.app_context():
        token = db.session.execute(db.select(AuthToken)).scalar_one()
        token.expires_at = utcnow() - timedelta(seconds=1)
        db.session.commit()
    assert client.get("/api/me").status_code == 401


def test_production_without_mail_key_gives_clear_error(tmp_path):
    from conftest import make_app
    app = make_app(tmp_path, MOODBEE_ENV="production", MAIL_BACKEND="none")
    client = app.test_client()
    r = post(client, "/api/auth/start", {"email": "a@example.com"})
    assert r.status_code == 503 and "isn't set up" in r.get_json()["error"]
    assert mail.outbox == []


def test_dev_mail_log(tmp_path):
    from conftest import make_app
    app = make_app(tmp_path, MAIL_BACKEND="log")
    client = app.test_client()
    assert post(client, "/api/auth/start", {"email": "a@example.com"}).status_code == 200
    log = (tmp_path / "dev-mail.log").read_text(encoding="utf-8")
    assert "To: a@example.com" in log and "sign-in code is" in log
