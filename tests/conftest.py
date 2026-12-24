"""Test setup: an in-memory database, mail captured in memory, no network and no keys."""
import re

import pytest

from app import create_app, mail
from app.extensions import limiter
from app.models import db


def make_app(tmp_path, **overrides):
    config = {
        "MOODBEE_ENV": "dev",
        "SECRET_KEY": "test-secret-key-that-is-long-enough-for-production",
        "DATA_DIR": tmp_path,
        "SQLALCHEMY_DATABASE_URI": "sqlite://",
        "MAIL_BACKEND": "memory",
        "TESTING": True,
        "PUBLIC_CACHE_SECONDS": 0,  # tests change data between requests; the cache tests turn it on
    }
    config.update(overrides)
    app = create_app(config)
    limiter.reset()
    with app.app_context():
        db.create_all()
    return app


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    import requests

    def blocked(*args, **kwargs):
        raise AssertionError("tests must not use the network")

    monkeypatch.setattr(requests, "post", blocked)
    monkeypatch.setattr(requests, "get", blocked)
    mail.outbox.clear()


@pytest.fixture
def app(tmp_path):
    app = make_app(tmp_path)
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def csrf(client) -> str:
    """Load a page so the browser gets its CSRF cookie, and return it."""
    client.get("/api/meta")
    cookie = client.get_cookie("mb_csrf")
    assert cookie is not None
    return cookie.value


def signed_place(client, location: dict) -> dict:
    """An area as the place search hands it out: with the signature PATCH /api/me needs before it saves a name."""
    from app.api.account import PLACE_FIELDS, sign_place
    with client.application.app_context():
        return {**location, "signature": sign_place({f: location.get(f) for f in PLACE_FIELDS})}


def post(client, path, json=None, method="POST", **headers):
    headers.setdefault("X-CSRF-Token", csrf(client))
    return client.open(path, method=method, json=json if json is not None else {}, headers=headers)


def last_code(email: str) -> str:
    for message in reversed(mail.outbox):
        if message["to"] == email.strip().lower():
            return re.search(r"\b(\d{6})\b", message["text"]).group(1)
    raise AssertionError(f"no email sent to {email}")


def sign_in(client, email="bee@example.com"):
    assert post(client, "/api/auth/start", {"email": email}).status_code == 200
    r = post(client, "/api/auth/verify", {"email": email, "code": last_code(email), "timezone": "Europe/London"})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["user"]


def app_token(client, email="phone@example.com") -> str:
    """Sign in like the phone app and return its bearer token."""
    h = {"X-Moodbee-Client": "app"}
    assert client.post("/api/auth/start", json={"email": email}, headers=h).status_code == 200
    r = client.post("/api/auth/verify", json={"email": email, "code": last_code(email)}, headers=h)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["token"]
