"""History Fun Fact: the data file covers every date, and the endpoint picks 3 facts for the user's local date."""
import calendar
import json
import random
from datetime import date, datetime, timezone

import pytest

from app import weather
from app.api import history
from conftest import sign_in


def _all_dates():
    for month in range(1, 13):
        for day in range(1, calendar.monthrange(2024, month)[1] + 1):  # leap year: Feb 29 too
            yield f"{month:02d}-{day:02d}"


def test_data_file_covers_every_date_with_at_least_three_facts():
    facts = history.all_facts()
    dates = list(_all_dates())
    assert len(dates) == 366
    assert set(facts) == set(dates)
    for key in dates:
        pool = facts[key]
        assert 3 <= len(pool) <= 60, key
        assert len({f["text"] for f in pool}) == len(pool), f"repeated fact on {key}"
        for f in pool:
            assert isinstance(f["year"], int) and f["text"].strip(), key


def test_data_file_records_source_and_license():
    doc = json.loads(history.DATA_FILE.read_text(encoding="utf-8"))
    assert "Wikipedia" in doc["source"]
    assert "CC BY-SA" in doc["license"]


def test_facts_pass_the_blocklist():
    """The build script's blocklist, applied again, so a hand edit can't slip a distressing fact in."""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "build_history_facts", Path(__file__).resolve().parent.parent / "scripts" / "build_history_facts.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    bad = [(k, f["text"]) for k, pool in history.all_facts().items() for f in pool if build.BLOCK_RE.search(f["text"])]
    assert not bad, bad[:5]


def test_pick_three_distinct_for_the_date():
    out = history.pick(date(2026, 12, 23), random.Random(1))
    assert out["date"] == "2026-12-23" and out["label"] == "December 23"
    assert len(out["facts"]) == 3
    assert len({(f["year"], f["text"]) for f in out["facts"]}) == 3
    pool = [(f["year"], f["text"]) for f in history.all_facts()["12-23"]]
    assert all((f["year"], f["text"]) in pool for f in out["facts"])
    assert [f["year"] for f in out["facts"]] == sorted(f["year"] for f in out["facts"])
    assert out["source"]["url"] == "https://en.wikipedia.org/wiki/December_23"
    assert out["source"]["license"]["name"] == "CC BY-SA 4.0"


def test_pick_feb_29():
    out = history.pick(date(2028, 2, 29))
    assert out["label"] == "February 29" and len(out["facts"]) == 3
    pool = [f["text"] for f in history.all_facts()["02-29"]]
    assert all(f["text"] in pool for f in out["facts"])


def test_endpoint_needs_sign_in(client):
    assert client.get("/api/history/today").status_code == 401


def test_endpoint_uses_the_users_local_date(client, monkeypatch):
    sign_in(client)  # time zone Europe/London
    # 23:30 UTC on Dec 31 is still Dec 31 in London, but already Jan 1 in Tokyo.
    fixed = datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)

    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)

    monkeypatch.setattr(weather, "datetime", FakeDatetime)
    r = client.get("/api/history/today")
    assert r.status_code == 200
    body = r.get_json()
    assert body["date"] == "2026-12-31" and body["label"] == "December 31"
    assert len(body["facts"]) == 3 and len({f["text"] for f in body["facts"]}) == 3

    from app.models import User, db
    with client.application.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        user.timezone = "Asia/Tokyo"
        db.session.commit()
    body = client.get("/api/history/today").get_json()
    assert body["date"] == "2027-01-01" and body["label"] == "January 1"
