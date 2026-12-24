"""The UAT sign-in shortcut works only on this computer, outside production, without a hosted database."""
import pytest

from app.models import User, db
from conftest import csrf, make_app

LOCAL = {"REMOTE_ADDR": "127.0.0.1"}


def shortcut(client, json=None, addr="127.0.0.1"):
    return client.post("/api/uat/sign-in", json=json or {}, headers={"X-CSRF-Token": csrf(client)},
                       environ_base={"REMOTE_ADDR": addr})


def test_signs_in_as_test_account_with_austin(client):
    assert client.get("/api/uat/sign-in", environ_base=LOCAL).status_code == 200
    r = shortcut(client)
    assert r.status_code == 200, r.get_json()
    user = r.get_json()["user"]
    assert user["email"] == "tester@uat.test" and user["location"]["region"] == "Texas"
    assert client.get("/api/me").get_json()["user"]["email"] == "tester@uat.test"


def test_other_email_and_existing_account(client):
    assert shortcut(client, {"email": "Me@Example.test"}).get_json()["created"] is True
    assert shortcut(client, {"email": "me@example.test"}).get_json()["created"] is False
    assert shortcut(client, {"email": "not an email"}).status_code == 400


@pytest.mark.parametrize("addr", ["192.168.1.20", "8.8.8.8", "10.0.0.5"])
def test_not_from_other_computers(client, addr):
    assert client.get("/api/uat/sign-in", environ_base={"REMOTE_ADDR": addr}).status_code == 404
    assert shortcut(client, addr=addr).status_code == 404


def test_not_in_production(tmp_path):
    app = make_app(tmp_path, MOODBEE_ENV="production")
    client = app.test_client()
    assert client.get("/api/uat/sign-in", environ_base=LOCAL).status_code == 404
    assert client.post("/api/uat/sign-in", json={}, environ_base=LOCAL).status_code in (403, 404)


def test_not_with_a_hosted_database(client, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://example/db")
    assert shortcut(client).status_code == 404


def test_not_as_a_bot(app, client):
    with app.app_context():
        db.session.add(User(email="bot-0001@bots.moodbee.invalid", is_bot=True))
        db.session.commit()
    assert shortcut(client, {"email": "bot-0001@bots.moodbee.invalid"}).status_code == 400
