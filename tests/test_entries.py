"""Mood entries API: validation, upsert, other users, date ranges, future dates, archived tags."""
from datetime import date, timedelta

import pytest

from app.api.entries import BACKFILL_DAYS, MAX_RANGE_DAYS
from conftest import csrf, post, sign_in


def save(client, **body):
    body.setdefault("date", date.today().isoformat())
    body.setdefault("slot", "morning")
    body.setdefault("mood", 4)
    return post(client, "/api/entries", body)


def set_timezone(client, tz):
    assert post(client, "/api/me", {"timezone": tz}, method="PATCH").status_code == 200


def yesterday():
    # The test user is in Europe/London; a day back is safely in the past wherever the test machine is.
    return (date.today() - timedelta(days=1)).isoformat()


def tag_ids(client):
    return {t["name"]: t["id"] for t in client.get("/api/tags").get_json()["tags"]}


def test_needs_sign_in(client):
    assert client.get("/api/entries").status_code == 401
    assert save(client).status_code == 401


def test_create_then_upsert_same_slot(client):
    sign_in(client)
    tags = tag_ids(client)
    r = save(client, date=yesterday(), mood=2, note="  rainy  ", tag_ids=[tags["coffee"]])
    assert r.status_code == 201
    first = r.get_json()["entry"]
    assert first["mood"] == 2 and first["note"] == "rainy" and [t["name"] for t in first["tags"]] == ["coffee"]

    r = save(client, date=yesterday(), mood=5, note="better", tag_ids=[tags["exercise"], tags["slept well"]])
    assert r.status_code == 200 and r.get_json()["created"] is False
    second = r.get_json()["entry"]
    assert second["id"] == first["id"] and second["mood"] == 5
    assert {t["name"] for t in second["tags"]} == {"exercise", "slept well"}

    entries = client.get(f"/api/entries?from={yesterday()}&to={yesterday()}").get_json()["entries"]
    assert len(entries) == 1


def test_three_slots_listed_in_order(client):
    sign_in(client)
    for slot, mood in (("night", 1), ("morning", 3), ("afternoon", 5)):
        assert save(client, date=yesterday(), slot=slot, mood=mood).status_code == 201
    data = client.get(f"/api/entries?from={yesterday()}&to={yesterday()}").get_json()
    assert [e["slot"] for e in data["entries"]] == ["morning", "afternoon", "night"]
    assert "today" in data and "earliest" in data


@pytest.mark.parametrize("body", [
    {"mood": 0}, {"mood": 6}, {"mood": "3"}, {"mood": 3.5}, {"mood": True}, {"mood": None},
    {"slot": "evening"}, {"slot": None},
    {"date": "2026-13-01"}, {"date": "yesterday"}, {"date": 20261201}, {"date": None},
    {"note": "x" * 2001}, {"note": 5},
    {"tag_ids": "1"}, {"tag_ids": [True]}, {"tag_ids": ["1"]}, {"tag_ids": [999999]},
])
def test_validation(client, body):
    sign_in(client)
    body = {"date": yesterday(), "slot": "morning", "mood": 3, **body}
    r = post(client, "/api/entries", body)
    assert r.status_code == 400, body
    assert r.get_json()["error"]


def test_note_at_limit_is_fine(client):
    sign_in(client)
    assert save(client, date=yesterday(), note="x" * 2000).status_code == 201


def test_not_json_object(client):
    sign_in(client)
    r = client.post("/api/entries", json=[1, 2], headers={"X-CSRF-Token": csrf(client)})
    assert r.status_code == 400


def test_future_dates_refused(client):
    sign_in(client)
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    assert save(client, date=tomorrow).status_code == 400


def test_future_is_judged_in_the_users_own_timezone(client):
    """Kiritimati (UTC+14) is always a day or two ahead of Pago Pago (UTC-11)."""
    sign_in(client)
    set_timezone(client, "Pacific/Kiritimati")
    ahead = client.get("/api/entries").get_json()["today"]
    assert save(client, date=ahead).status_code == 201  # it's already that day there
    set_timezone(client, "Pacific/Pago_Pago")
    behind = client.get("/api/entries").get_json()["today"]
    assert behind < ahead
    r = save(client, date=ahead, slot="night")
    assert r.status_code == 400 and "future" in r.get_json()["error"]


def test_backfill_limit(client):
    sign_in(client)
    today = date.fromisoformat(client.get("/api/entries").get_json()["today"])
    assert save(client, date=(today - timedelta(days=BACKFILL_DAYS)).isoformat()).status_code == 201
    assert save(client, date=(today - timedelta(days=BACKFILL_DAYS + 1)).isoformat()).status_code == 400


def test_date_range_cap(client):
    sign_in(client)
    end = date.today()
    ok = end - timedelta(days=MAX_RANGE_DAYS - 1)
    too_far = end - timedelta(days=MAX_RANGE_DAYS)
    assert client.get(f"/api/entries?from={ok}&to={end}").status_code == 200
    assert client.get(f"/api/entries?from={too_far}&to={end}").status_code == 400
    assert client.get(f"/api/entries?from={end}&to={ok}").status_code == 400  # backwards
    assert client.get("/api/entries?from=nope&to=2026-01-01").status_code == 400


def test_patch_and_delete(client):
    sign_in(client)
    entry = save(client, date=yesterday(), mood=3).get_json()["entry"]
    r = post(client, f"/api/entries/{entry['id']}", {"note": "edited", "mood": 1}, method="PATCH")
    assert r.status_code == 200 and r.get_json()["entry"]["note"] == "edited"
    assert post(client, f"/api/entries/{entry['id']}", {"mood": 9}, method="PATCH").status_code == 400
    assert client.get(f"/api/entries/{entry['id']}").get_json()["entry"]["mood"] == 1
    assert post(client, f"/api/entries/{entry['id']}", method="DELETE").status_code == 200
    assert client.get(f"/api/entries/{entry['id']}").status_code == 404


def test_other_users_entries_and_tags_are_invisible(app):
    alice, bob = app.test_client(), app.test_client()
    sign_in(alice, "alice@example.com")
    sign_in(bob, "bob@example.com")
    alice_entry = save(alice, date=yesterday(), note="private").get_json()["entry"]
    alice_tag = tag_ids(alice)["coffee"]

    # Bob can't read, change or delete Alice's entry, and doesn't see it in his list.
    assert bob.get(f"/api/entries/{alice_entry['id']}").status_code == 404
    assert post(bob, f"/api/entries/{alice_entry['id']}", {"mood": 1}, method="PATCH").status_code == 404
    assert post(bob, f"/api/entries/{alice_entry['id']}", method="DELETE").status_code == 404
    assert bob.get(f"/api/entries?from={yesterday()}&to={yesterday()}").get_json()["entries"] == []

    # Bob can't use Alice's tag on his own entry.
    assert save(bob, date=yesterday(), tag_ids=[alice_tag]).status_code == 400
    # Bob's upsert for the same date + slot makes his own entry, leaving Alice's alone.
    assert save(bob, date=yesterday(), mood=1).status_code == 201
    assert alice.get(f"/api/entries/{alice_entry['id']}").get_json()["entry"]["note"] == "private"


def test_archived_tag_stays_on_old_entries(client):
    sign_in(client)
    coffee = tag_ids(client)["coffee"]
    entry = save(client, date=yesterday(), tag_ids=[coffee]).get_json()["entry"]
    assert post(client, f"/api/tags/{coffee}", {"archived": True}, method="PATCH").status_code == 200

    # Still on the old entry, marked archived.
    kept = client.get(f"/api/entries/{entry['id']}").get_json()["entry"]["tags"]
    assert kept == [{"id": coffee, "name": "coffee", "category": "food", "archived": True}]
    # Editing that entry with the tag still on it is fine.
    assert save(client, date=yesterday(), mood=2, tag_ids=[coffee]).status_code == 200
    # But it can't be put on a new entry.
    r = save(client, date=yesterday(), slot="night", tag_ids=[coffee])
    assert r.status_code == 400 and "archived" in r.get_json()["error"]


def test_public_defaults_to_private(client):
    sign_in(client)
    entry = save(client, date=yesterday()).get_json()["entry"]
    assert entry["is_public"] is False
    assert client.get("/api/entries").get_json()["last_is_public"] is False


@pytest.mark.parametrize("value", [None, "true", 1, 0, "yes", [], {}])
def test_public_must_be_boolean(client, value):
    sign_in(client)
    r = save(client, date=yesterday(), is_public=value)
    assert r.status_code == 400 and "is_public" in r.get_json()["error"]
    entry = save(client, date=yesterday()).get_json()["entry"]
    r = post(client, f"/api/entries/{entry['id']}", {"is_public": value}, method="PATCH")
    assert r.status_code == 400
    assert client.get(f"/api/entries/{entry['id']}").get_json()["entry"]["is_public"] is False


def test_public_kept_when_not_sent(client):
    sign_in(client)
    entry = save(client, date=yesterday(), is_public=True).get_json()["entry"]
    assert entry["is_public"] is True
    # An upsert or a PATCH that leaves is_public out keeps it.
    assert save(client, date=yesterday(), mood=1).get_json()["entry"]["is_public"] is True
    r = post(client, f"/api/entries/{entry['id']}", {"note": "still shared"}, method="PATCH")
    assert r.get_json()["entry"]["is_public"] is True
    # Sending it changes it, both ways.
    assert save(client, date=yesterday(), is_public=False).get_json()["entry"]["is_public"] is False
    r = post(client, f"/api/entries/{entry['id']}", {"is_public": True}, method="PATCH")
    assert r.get_json()["entry"]["is_public"] is True
    assert client.get(f"/api/entries/{entry['id']}").get_json()["entry"]["is_public"] is True


def test_last_is_public_follows_most_recent_save(client):
    sign_in(client)
    save(client, date=yesterday(), slot="morning", is_public=True)
    assert client.get("/api/entries").get_json()["last_is_public"] is True
    night = save(client, date=yesterday(), slot="night", is_public=False).get_json()["entry"]
    assert client.get("/api/entries").get_json()["last_is_public"] is False
    post(client, f"/api/entries/{night['id']}", {"is_public": True}, method="PATCH")
    assert client.get("/api/entries").get_json()["last_is_public"] is True


def test_two_saves_of_the_same_slot_at_once(app, client, monkeypatch):
    """The other save lands between our look-up and our insert: ours is saved over it, no error."""
    from app.api import entries
    from app.models import MoodEntry, db
    sign_in(client)
    today = client.get("/api/entries").get_json()["today"]
    real_parse_tags = entries.parse_tags
    raced = []

    def parse_tags_while_another_save_lands(value, user, entry):
        if not raced:
            raced.append(True)
            with db.engine.begin() as conn:
                conn.execute(db.insert(MoodEntry).values(
                    user_id=user.id, date=date.fromisoformat(today), slot="morning", mood=2, note="other tab",
                    is_public=False))
        return real_parse_tags(value, user, entry)

    monkeypatch.setattr(entries, "parse_tags", parse_tags_while_another_save_lands)
    r = post(client, "/api/entries", {"date": today, "slot": "morning", "mood": 5, "note": "mine"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["entry"]["mood"] == 5 and r.get_json()["created"] is False
    listed = client.get(f"/api/entries?from={today}&to={today}").get_json()["entries"]
    assert [(e["slot"], e["mood"], e["note"]) for e in listed] == [("morning", 5, "mine")]
