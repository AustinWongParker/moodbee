"""Tags API: starter tags, create, rename, archive, validation, other users."""
import pytest

from conftest import post, sign_in


def names(client, archived=False):
    url = "/api/tags?archived=1" if archived else "/api/tags"
    return {t["name"] for t in client.get(url).get_json()["tags"]}


def test_needs_sign_in(client):
    assert client.get("/api/tags").status_code == 401


def test_new_users_get_starter_tags(client):
    sign_in(client)
    data = client.get("/api/tags").get_json()
    assert "walked the dog" in names(client)
    assert data["categories"] == ["activity", "food", "social", "sleep", "other"]


def test_create_tag(client):
    sign_in(client)
    r = post(client, "/api/tags", {"name": "  read   a book ", "category": "activity"})
    assert r.status_code == 201
    assert r.get_json()["tag"] == {"id": r.get_json()["tag"]["id"], "name": "read a book",
                                    "category": "activity", "archived": False}
    assert post(client, "/api/tags", {"name": "Read A Book"}).status_code == 409  # case doesn't matter
    assert post(client, "/api/tags", {"name": "meditated"}).get_json()["tag"]["category"] == "other"


@pytest.mark.parametrize("body", [
    {}, {"name": ""}, {"name": "   "}, {"name": "x" * 41}, {"name": 5}, {"name": "tab\there"},
    {"name": "ok", "category": "hobby"},
])
def test_create_validation(client, body):
    sign_in(client)
    assert post(client, "/api/tags", body).status_code == 400


def test_rename_and_recategorise(client):
    sign_in(client)
    tag = post(client, "/api/tags", {"name": "gym"}).get_json()["tag"]
    r = post(client, f"/api/tags/{tag['id']}", {"name": "weights", "category": "activity"}, method="PATCH")
    assert r.status_code == 200 and r.get_json()["tag"]["name"] == "weights"
    assert post(client, f"/api/tags/{tag['id']}", {"name": "coffee"}, method="PATCH").status_code == 409
    assert post(client, f"/api/tags/{tag['id']}", {"name": "WEIGHTS"}, method="PATCH").status_code == 200
    assert post(client, f"/api/tags/{tag['id']}", {"category": "nope"}, method="PATCH").status_code == 400
    assert post(client, f"/api/tags/{tag['id']}", {"archived": "yes"}, method="PATCH").status_code == 400


def test_archive_hides_and_restore_brings_back(client):
    sign_in(client)
    coffee = next(t for t in client.get("/api/tags").get_json()["tags"] if t["name"] == "coffee")
    assert post(client, f"/api/tags/{coffee['id']}", {"archived": True}, method="PATCH").status_code == 200
    assert "coffee" not in names(client)
    assert "coffee" in names(client, archived=True)
    # Creating it again restores the archived one rather than making a duplicate.
    r = post(client, "/api/tags", {"name": "Coffee", "category": "food"})
    assert r.status_code == 200 and r.get_json()["tag"]["id"] == coffee["id"]
    assert "coffee" in names(client)


def test_other_users_tags_give_404(app):
    alice, bob = app.test_client(), app.test_client()
    sign_in(alice, "alice@example.com")
    sign_in(bob, "bob@example.com")
    tag = post(alice, "/api/tags", {"name": "secret"}).get_json()["tag"]
    assert post(bob, f"/api/tags/{tag['id']}", {"name": "mine"}, method="PATCH").status_code == 404
    assert "secret" not in names(bob)
    # Same name is fine for a different user.
    assert post(bob, "/api/tags", {"name": "secret"}).status_code == 201
