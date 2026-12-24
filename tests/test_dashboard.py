"""Dashboard: today's status, trend with moving average, % changes, streak and small stats, weather."""
from datetime import date, timedelta

import pytest

from app import weather
from app.api import dashboard as dash
from app.models import MoodEntry, Tag, User, db
from conftest import sign_in
from test_weather import FakeFetcher


@pytest.fixture(autouse=True)
def _reset_pause():
    weather._paused_until.clear()


def add(app, email, day_offsets, mood=3, slots=("morning",), tags=()):
    """Check-ins `day_offsets` days before today (0 = today), straight into the database."""
    with app.app_context():
        user = db.session.execute(db.select(User).where(User.email == email)).scalar_one()
        known = {t.name: t for t in user.tags}
        today = weather.local_today(user)
        for i in day_offsets:
            for slot in slots:
                m = mood(i, slot) if callable(mood) else mood
                entry = MoodEntry(user_id=user.id, date=today - timedelta(days=i), slot=slot, mood=m)
                for name in (tags(i) if callable(tags) else tags):
                    if name not in known:
                        known[name] = Tag(user_id=user.id, name=name)
                    entry.tags.append(known[name])
                db.session.add(entry)
        db.session.commit()
        return today


# --- Pure maths -----------------------------------------------------------------------------------

def test_pct_change():
    assert dash.pct_change(4, 3) == pytest.approx(33.3)
    assert dash.pct_change(3, 4) == -25.0
    assert dash.pct_change(3, 3) == 0.0
    assert dash.pct_change(None, 3) is None and dash.pct_change(3, None) is None


def test_moving_average_uses_calendar_window():
    d = date(2026, 3, 10)
    moods = {d: 5.0, d - timedelta(days=3): 3.0, d - timedelta(days=7): 1.0}  # the 1.0 is outside 7 days
    assert dash.moving_average(moods, d) == 4.0
    assert dash.moving_average({}, d) is None


def test_streak():
    t = date(2026, 3, 10)
    assert dash.streak(set(), t) == {"days": 0, "includes_today": False}
    assert dash.streak({t, t - timedelta(days=1), t - timedelta(days=3)}, t) == {"days": 2, "includes_today": True}
    # Nothing yet today: yesterday's streak is still alive.
    assert dash.streak({t - timedelta(days=1), t - timedelta(days=2)}, t) == {"days": 2, "includes_today": False}
    assert dash.streak({t - timedelta(days=2)}, t)["days"] == 0


def test_day_and_week_change():
    t = date(2026, 3, 10)
    assert dash.day_change({}) is None and dash.day_change({t: 3.0}) is None
    ch = dash.day_change({t - timedelta(days=4): 4.0, t - timedelta(days=1): 2.0, t - timedelta(days=9): 5.0})
    assert ch["latest"]["date"] == "2026-03-09" and ch["previous"]["date"] == "2026-03-06"  # gaps skipped
    assert ch["pct"] == -50.0 and ch["diff"] == -2.0
    wk = dash.week_change({t: 4.0, t - timedelta(days=6): 4.0, t - timedelta(days=7): 2.0, t - timedelta(days=13): 4.0}, t)
    assert wk["this_week"] == {"average": 4.0, "days": 2} and wk["last_week"] == {"average": 3.0, "days": 2}
    assert wk["pct"] == pytest.approx(33.3)
    assert dash.week_change({t: 4.0}, t)["pct"] is None


def test_top_good_tag_needs_two_good_days():
    d = [date(2026, 3, i) for i in range(1, 6)]
    moods = {d[0]: 5, d[1]: 4, d[2]: 2, d[3]: 4.5, d[4]: 3}
    tags = {d[0]: {1, 2}, d[1]: {1}, d[2]: {2, 3}, d[3]: {2}, d[4]: {1}}
    # dog walk and coffee are both on 2 of the 3 good days: ties go alphabetically
    assert dash.top_good_tag(moods, tags, {1: "dog walk", 2: "coffee", 3: "x"}) == \
        {"name": "coffee", "days": 2, "good_days": 3}
    assert dash.top_good_tag({d[0]: 5}, {d[0]: {1}}, {1: "dog walk"}) is None


# --- The endpoint ---------------------------------------------------------------------------------

def test_needs_sign_in(client):
    assert client.get("/api/dashboard").status_code == 401


def test_page_is_served_signed_in(client):
    assert client.get("/dashboard").status_code == 302
    sign_in(client)
    r = client.get("/dashboard")
    assert r.status_code == 200 and b'data-page="dashboard"' in r.data


def test_empty_account(client):
    sign_in(client)
    r = client.get("/api/dashboard")
    assert r.status_code == 200
    data = r.get_json()
    assert data["has_entries"] is False
    assert data["today"]["done"] == 0 and data["today"]["slots"] == {"morning": None, "afternoon": None, "night": None}
    assert len(data["trend"]) == 30 and all(p["average"] is None for p in data["trend"])
    assert data["change"]["day"] is None and data["change"]["week"]["pct"] is None
    s = data["stats"]
    assert s["streak"]["days"] == 0 and s["best_day"] is None and s["common_mood"] is None and s["top_good_tag"] is None
    assert data["weather"]["has_location"] is False and data["weather"]["today"] is None


def test_ranges(client):
    sign_in(client)
    for days in (7, 30, 90):
        assert len(client.get(f"/api/dashboard?days={days}").get_json()["trend"]) == days
    assert client.get("/api/dashboard?days=365").status_code == 400
    assert client.get("/api/dashboard?days=x").status_code == 400


def test_one_day_only(app, client):
    sign_in(client)
    add(app, "bee@example.com", [0], mood=4, slots=("morning", "night"))
    data = client.get("/api/dashboard").get_json()
    assert data["today"]["done"] == 2 and data["today"]["slots"]["morning"] == 4
    assert data["today"]["slots"]["afternoon"] is None
    assert data["change"]["day"] is None  # nothing to compare with
    assert data["stats"]["streak"] == {"days": 1, "includes_today": True}
    assert data["stats"]["worst_day"] is None  # one day can't be both best and worst


def test_seeded_account(app, client):
    sign_in(client)
    good = lambda i: ["walked the dog"] if i % 2 == 0 else ["work stress"]
    today = add(app, "bee@example.com", range(0, 20), mood=lambda i, s: 5 if i % 2 == 0 else 2,
                slots=("morning", "night"), tags=good)
    data = client.get("/api/dashboard?days=7").get_json()
    assert data["range"]["end"] == today.isoformat()
    assert [p["average"] for p in data["trend"][-2:]] == [2.0, 5.0]
    last = data["trend"][-1]
    assert last["moving"] == pytest.approx((5 * 4 + 2 * 3) / 7, abs=0.01)
    ch = data["change"]["day"]
    assert ch["latest"]["average"] == 5.0 and ch["previous"]["average"] == 2.0 and ch["pct"] == 150.0
    assert data["stats"]["streak"]["days"] == 20
    assert data["stats"]["top_good_tag"]["name"] == "walked the dog"
    assert data["stats"]["common_mood"]["mood"] in (2, 5)


def test_other_users_data_not_included(app, client):
    sign_in(app.test_client(), "other@example.com")
    add(app, "other@example.com", range(5), mood=5)
    sign_in(client, "bee@example.com")
    data = client.get("/api/dashboard").get_json()
    assert data["has_entries"] is False


def test_weather_uses_fake_fetcher(app, client):
    sign_in(client)
    with app.app_context():
        user = db.session.execute(db.select(User).where(User.email == "bee@example.com")).scalar_one()
        user.latitude, user.longitude, user.place_name = 53.8, -1.55, "Leeds"
        db.session.commit()
    fake = FakeFetcher()
    app.config["WEATHER_FETCHER"] = fake
    add(app, "bee@example.com", [0, 1], mood=4)
    data = client.get("/api/dashboard?days=7").get_json()
    assert fake.calls, "weather is fetched for the range"
    assert data["weather"]["has_location"] and data["weather"]["place_name"] == "Leeds"
    assert data["weather"]["today"]["condition"] == "sunny"
    assert all(p["weather"] is not None for p in data["trend"])

    app.config["WEATHER_FETCHER"] = FakeFetcher(fail=True)
    weather._paused_until.clear()
    with app.app_context():
        weather.clear_weather(db.session.execute(db.select(User).where(User.email == "bee@example.com")).scalar_one())
    r = client.get("/api/dashboard?days=7")
    assert r.status_code == 200 and r.get_json()["weather"]["fetch_ok"] is False
