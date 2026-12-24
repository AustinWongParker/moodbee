"""Insights: correlation and tag-effect maths, the minimum-data rule, keywords, ranges, other users' data."""
from datetime import timedelta

import pytest

from app import weather
from app.api import insights as ins
from app.models import DailyWeather, MoodEntry, Tag, User, db
from conftest import csrf, sign_in


def add_entries(app, email, days, mood_for=None, tags_for=None, note_for=None, weather_for=None):
    """Write test check-ins straight into the database: one morning and one night check-in per day."""
    with app.app_context():
        user = db.session.execute(db.select(User).where(User.email == email)).scalar_one()
        tags = {t.name: t for t in user.tags}
        today = weather.local_today(user)
        for i in range(days):
            d = today - timedelta(days=i)
            for slot in ("morning", "night"):
                mood = mood_for(i, slot) if mood_for else 3
                entry = MoodEntry(user_id=user.id, date=d, slot=slot, mood=mood,
                                  note=note_for(i, slot) if note_for else "")
                for name in (tags_for(i, slot) if tags_for else ()):
                    if name not in tags:
                        tags[name] = Tag(user_id=user.id, name=name, category="other")
                    entry.tags.append(tags[name])
                db.session.add(entry)
            if weather_for:
                values = weather_for(i)
                if values:
                    db.session.add(DailyWeather(user_id=user.id, date=d, **values))
        db.session.commit()


# --- Pure maths -----------------------------------------------------------------------------------

def test_pearson():
    assert ins.pearson([1, 2, 3, 4], [2, 4, 6, 8]) == pytest.approx(1.0)
    assert ins.pearson([1, 2, 3, 4], [8, 6, 4, 2]) == pytest.approx(-1.0)
    assert ins.pearson([1, 2, 3, 4, 5], [2, 1, 4, 3, 5]) == pytest.approx(0.8)
    assert ins.pearson([1, 1, 1], [1, 2, 3]) is None   # no spread: undefined
    assert ins.pearson([1], [1]) is None
    assert ins.pearson([1, None, 3, 4], [1, 5, 3, 4]) == pytest.approx(1.0)  # gaps skipped


def test_tag_effects_maths():
    from datetime import date
    days = [date(2026, 1, d) for d in range(1, 13)]
    moods = {d: (4.5 if i % 2 == 0 else 3.0) for i, d in enumerate(days)}
    tags = {d: ({"dog"} if i % 2 == 0 else set()) for i, d in enumerate(days)}
    tags[days[1]] = {"dog", "rain"}
    [dog, rain] = sorted(ins.tag_effects(moods, tags), key=lambda t: t["tag"])
    # dog: days 0,1,2,4,6,8,10 -> six 4.5s and one 3.0; without: five 3.0s
    assert dog["days_with"] == 7 and dog["days_without"] == 5
    assert dog["mood_with"] == pytest.approx((6 * 4.5 + 3.0) / 7)
    assert dog["effect"] == pytest.approx((6 * 4.5 + 3.0) / 7 - 3.0)
    assert dog["enough"] is True
    assert rain["days_with"] == 1 and rain["enough"] is False  # too few days to claim anything


def test_tag_effects_sorted_by_effect_enough_first():
    from datetime import date
    days = [date(2026, 2, d) for d in range(1, 21)]
    moods = {d: 3.0 for d in days}
    tags = {d: set() for d in days}
    for d in days[:5]:
        moods[d] = 4.0
        tags[d].add("up")
    for d in days[5:10]:
        moods[d] = 2.0
        tags[d].add("down")
    tags[days[19]].add("once")
    order = [t["tag"] for t in ins.tag_effects(moods, tags)]
    assert order == ["up", "down", "once"]


def test_minimum_days_rule():
    assert ins.correlation_sentence(0.9, ins.MIN_DAYS - 1) is None
    assert "better on warmer days" in ins.correlation_sentence(0.5, ins.MIN_DAYS)
    assert "little better on cooler days" in ins.correlation_sentence(-0.3, 20)
    assert "No clear link" in ins.correlation_sentence(0.1, 20)
    few = {"sunny": [5, 5, 5], "cloudy": [2, 2, 2], "rainy": [2]}
    assert ins.condition_sentence(few) is None  # 7 days: not enough
    many = {"sunny": [4.5] * 6, "cloudy": [3.0] * 6, "rainy": [3.0] * 3}
    assert ins.condition_sentence(many).startswith("You tend to feel quite a lot better on sunny days (+1.5")


def test_keywords_drop_stop_words_and_compare():
    class E:
        def __init__(self, mood, note):
            self.mood, self.note = mood, note

    entries = [E(5, "Walked the dog in the park"), E(4, "Park with the dog, lovely"), E(5, "sunny park picnic"),
               E(1, "Deadline stress at work"), E(2, "work stress again"), E(1, "Work work work"),
               E(3, "dog park")]
    k = ins.keywords(entries)
    good = [w["word"] for w in k["good"]]
    bad = [w["word"] for w in k["bad"]]
    assert good[0] == "park" and "dog" in good
    assert bad[:2] == ["work", "stress"]
    assert "the" not in good and "again" not in bad
    assert k["good_notes"] == 3 and k["bad_notes"] == 3


# --- API ------------------------------------------------------------------------------------------

def test_empty_state(client):
    sign_in(client)
    data = client.get("/api/insights?days=30").get_json()
    assert data["totals"] == {"entries": 0, "days": 0, "average": None, "notes": 0}
    assert data["series"] == [] and data["tags"] == []
    assert data["weather"]["has_location"] is False and data["weather"]["enough"] is False


def test_range_must_be_allowed(client):
    sign_in(client)
    assert client.get("/api/insights?days=7").status_code == 400
    assert client.get("/api/insights?days=abc").status_code == 400
    assert client.get("/api/insights?days=365").status_code == 400  # a year is a custom range now
    for days in (30, 60, 90):
        r = client.get(f"/api/insights?days={days}")
        assert r.status_code == 200 and r.get_json()["range"]["days"] == days
        assert r.get_json()["range"]["custom"] is False


def test_needs_sign_in(client):
    assert client.get("/api/insights").status_code == 401


def test_full_insights(app, client):
    sign_in(client)
    walked = lambda i: i % 2 == 0
    add_entries(
        app, "bee@example.com", days=20,
        mood_for=lambda i, slot: (5 if walked(i) else 3) if slot == "morning" else (4 if walked(i) else 2),
        tags_for=lambda i, slot: ["walked the dog"] if walked(i) and slot == "morning" else [],
        note_for=lambda i, slot: "lovely walk in the park" if walked(i) else "tired after work",
        weather_for=lambda i: {"temp_high_c": 20.0 if walked(i) else 10.0, "weather_code": 0 if walked(i) else 3,
                               "precipitation_mm": 0.0},
    )
    data = client.get("/api/insights?days=30").get_json()
    assert data["totals"]["days"] == 20 and data["totals"]["entries"] == 40
    assert data["totals"]["average"] == 3.5
    slots = {s["slot"]: s for s in data["slots"]}
    assert slots["morning"]["average"] == 4.0 and slots["morning"]["count"] == 20
    assert slots["afternoon"]["count"] == 0 and slots["afternoon"]["average"] is None
    assert len(data["series"]) == 20 and data["series"][-1]["average"] in (4.5, 2.5)

    activity = next(g for g in data["tags"] if g["category"] == "activity")
    dog = next(t for t in activity["tags"] if t["name"] == "walked the dog")
    assert dog["effect"] == 2.0 and dog["days_with"] == 10 and dog["days_without"] == 10 and dog["enough"]

    w = data["weather"]
    assert w["days"] == 20 and w["enough"]
    assert w["temperature"]["r"] == 1.0 and "warmer days" in w["temperature"]["sentence"]
    assert "better on sunny days" in w["conditions_sentence"]
    assert data["keywords"]["good"][0]["word"] in ("lovely", "walk", "park")
    assert data["keywords"]["bad"][0]["word"] in ("tired", "work")


def test_patterns_not_claimed_with_few_days(app, client):
    sign_in(client)
    add_entries(app, "bee@example.com", days=ins.MIN_DAYS - 1,
                mood_for=lambda i, slot: 5 if i % 2 else 1,
                tags_for=lambda i, slot: ["exercise"] if i % 2 else [],
                weather_for=lambda i: {"temp_high_c": 25.0 if i % 2 else 5.0, "weather_code": 0 if i % 2 else 3})
    data = client.get("/api/insights?days=30").get_json()
    assert data["weather"]["enough"] is False
    assert data["weather"]["temperature"]["sentence"] is None
    assert data["weather"]["conditions_sentence"] is None
    exercise = next(t for g in data["tags"] for t in g["tags"] if t["name"] == "exercise")
    assert exercise["enough"] is False


def test_range_limits_days(app, client):
    sign_in(client)
    add_entries(app, "bee@example.com", days=45)
    assert client.get("/api/insights?days=30").get_json()["totals"]["days"] == 30
    assert client.get("/api/insights?days=90").get_json()["totals"]["days"] == 45


def test_custom_range(app, client):
    sign_in(client)
    add_entries(app, "bee@example.com", days=45)
    with app.app_context():
        user = db.session.execute(db.select(User)).scalar_one()
        today = weather.local_today(user)
    start, end = today - timedelta(days=40), today - timedelta(days=31)
    r = client.get(f"/api/insights?start={start.isoformat()}&end={end.isoformat()}")
    assert r.status_code == 200
    data = r.get_json()
    assert data["range"] == {"days": 10, "start": start.isoformat(), "end": end.isoformat(), "custom": True,
                             "today": today.isoformat()}
    assert data["totals"]["days"] == 10
    assert all(start.isoformat() <= p["date"] <= end.isoformat() for p in data["series"])
    one = today.isoformat()
    assert client.get(f"/api/insights?start={one}&end={one}").get_json()["totals"]["days"] == 1


def test_custom_range_is_checked(app, client):
    sign_in(client)
    with app.app_context():
        today = weather.local_today(db.session.execute(db.select(User)).scalar_one())
    q = lambda a, b: client.get(f"/api/insights?start={a}&end={b}").status_code
    assert q(today, today - timedelta(days=1)) == 400                     # start after end
    assert q(today - timedelta(days=3), today + timedelta(days=1)) == 400  # ends in the future
    assert q(today - timedelta(days=366), today) == 400                    # more than a year
    assert q(today - timedelta(days=365), today) == 200                    # a whole year is fine
    assert q("2026-02-30", today) == 400 and q("soon", today) == 400
    assert client.get(f"/api/insights?start={today}").status_code == 400  # needs both


def test_only_own_data(app, client):
    sign_in(client, "other@example.com")
    add_entries(app, "other@example.com", days=15, mood_for=lambda i, s: 1, note_for=lambda i, s: "secret words",
                weather_for=lambda i: {"temp_high_c": 30.0, "weather_code": 0})
    client.post("/api/auth/signout", headers={"X-CSRF-Token": client.get_cookie("mb_csrf").value})
    sign_in(client, "bee@example.com")
    add_entries(app, "bee@example.com", days=3, mood_for=lambda i, s: 5)
    data = client.get("/api/insights?days=30").get_json()
    assert data["totals"]["days"] == 3 and data["totals"]["average"] == 5.0
    assert data["weather"]["days"] == 0
    assert all(w["word"] != "secret" for w in data["keywords"]["bad"] + data["keywords"]["good"])


def test_moving_area_clears_cached_weather_via_patch_me(client, app):
    """The phone app only uses PATCH /api/me, so changing area there must drop old weather too."""
    from datetime import date
    from app.models import DailyWeather, User, db
    sign_in(client, "mover@example.com")
    with app.app_context():
        user = db.session.execute(db.select(User).filter_by(email="mover@example.com")).scalar_one()
        db.session.add(DailyWeather(user_id=user.id, date=date(2026, 12, 1), temp_high_c=10, temp_low_c=2))
        db.session.commit()
    r = client.patch("/api/me", json={"location": {"latitude": 51.5, "longitude": -0.12}},
                     headers={"X-CSRF-Token": csrf(client)})
    assert r.status_code == 200
    with app.app_context():
        assert db.session.execute(db.select(DailyWeather)).first() is None
