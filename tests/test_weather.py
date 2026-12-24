"""Weather: caching per user-day, forecast vs archive, failures never break anything, place search."""
from datetime import date, timedelta

import pytest

from app import weather
from app.models import DailyWeather, User, db, utcnow
from conftest import make_app, post, sign_in


class FakeFetcher:
    """Answers like Open-Meteo with made-up weather for every day asked for."""

    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def __call__(self, url, params, timeout):
        assert timeout, "every call needs a timeout"
        self.calls.append((url, dict(params)))
        if self.fail:
            raise ConnectionError("no network")
        if "geocoding" in url:
            return {"results": [{"name": "Leeds", "admin1": "England", "country": "United Kingdom",
                                 "country_code": "gb", "latitude": 53.79648, "longitude": -1.54785, "timezone": "Europe/London"}]}
        start = date.fromisoformat(params["start_date"])
        end = date.fromisoformat(params["end_date"])
        days = [(start + timedelta(days=i)) for i in range((end - start).days + 1)]
        return {"daily": {
            "time": [d.isoformat() for d in days],
            "temperature_2m_max": [10 + d.day % 10 for d in days],
            "temperature_2m_min": [2.0 for _ in days],
            "precipitation_sum": [0.0 for _ in days],
            "cloud_cover_mean": [20 for _ in days],
            "sunshine_duration": [7200 for _ in days],
            "weather_code": [1 for _ in days],
        }}


@pytest.fixture(autouse=True)
def _reset_pause():
    weather._paused_until.clear()


def _user(app, email="bee@example.com", located=True):
    with app.app_context():
        user = db.session.execute(db.select(User).where(User.email == email)).scalar_one()
        if located:
            user.latitude, user.longitude, user.place_name = 53.8, -1.55, "Leeds"
            db.session.commit()
        return user.id


def test_fetches_once_then_uses_cache(app, client):
    sign_in(client)
    uid = _user(app)
    fake = FakeFetcher()
    app.config["WEATHER_FETCHER"] = fake
    with app.app_context():
        user = db.session.get(User, uid)
        today = weather.local_today(user)
        days = {today - timedelta(days=n) for n in (1, 2, 3, 30, 40)}
        result = weather.ensure_weather(user, days)
        assert result == {"ok": True, "fetched": 5}
        urls = [c[0] for c in fake.calls]
        assert weather.ARCHIVE_URL in urls and weather.FORECAST_URL in urls  # old days archive, recent forecast
        assert all(c[1]["latitude"] == 53.8 and c[1]["longitude"] == -1.55 for c in fake.calls)
        row = db.session.execute(db.select(DailyWeather).where(DailyWeather.date == today - timedelta(days=1))).scalar_one()
        assert row.sunshine_hours == 2.0 and row.weather_code == 1

        fake.calls.clear()
        assert weather.ensure_weather(user, days)["fetched"] == 0
        assert fake.calls == []  # finished days are never fetched again


def test_today_is_refreshed_only_after_a_while(app, client):
    sign_in(client)
    uid = _user(app)
    fake = FakeFetcher()
    app.config["WEATHER_FETCHER"] = fake
    with app.app_context():
        user = db.session.get(User, uid)
        today = weather.local_today(user)
        weather.ensure_weather(user, {today})
        assert len(fake.calls) == 1
        weather.ensure_weather(user, {today})
        assert len(fake.calls) == 1  # fetched moments ago: cached
        row = db.session.execute(db.select(DailyWeather)).scalar_one()
        row.fetched_at = utcnow() - timedelta(hours=4)
        db.session.commit()
        weather.ensure_weather(user, {today})
        assert len(fake.calls) == 2


def test_needs_fetch_rules(app):
    with app.app_context():
        user = User(email="x@example.com", timezone="UTC")
        day = date(2026, 3, 1)
        assert weather.needs_fetch(None, day, user)
        from datetime import datetime
        after = DailyWeather(date=day, fetched_at=datetime(2026, 3, 2, 0, 5))
        assert not weather.needs_fetch(after, day, user, now=datetime(2026, 6, 1))
        during = DailyWeather(date=day, fetched_at=datetime(2026, 3, 1, 9, 0))
        assert weather.needs_fetch(during, day, user, now=datetime(2026, 3, 2, 9, 0))
        assert not weather.needs_fetch(during, day, user, now=datetime(2026, 3, 1, 10, 0))


def test_no_location_means_no_calls(app, client):
    sign_in(client)
    uid = _user(app, located=False)
    fake = FakeFetcher()
    app.config["WEATHER_FETCHER"] = fake
    with app.app_context():
        user = db.session.get(User, uid)
        assert weather.ensure_weather(user, {weather.local_today(user)})["reason"] == "no_location"
    assert fake.calls == []


def test_failure_never_raises_and_pauses(app, client):
    sign_in(client)
    uid = _user(app)
    fake = FakeFetcher(fail=True)
    app.config["WEATHER_FETCHER"] = fake
    with app.app_context():
        user = db.session.get(User, uid)
        days = {weather.local_today(user) - timedelta(days=2)}
        assert weather.ensure_weather(user, days) == {"ok": False, "fetched": 0}
        assert weather.ensure_weather(user, days)["reason"] == "paused"  # no hammering a failing service
        assert len(fake.calls) == 1
        assert db.session.execute(db.select(db.func.count(DailyWeather.id))).scalar_one() == 0


def test_bad_payload_is_ignored(app, client):
    sign_in(client)
    uid = _user(app)
    app.config["WEATHER_FETCHER"] = lambda url, params, timeout: {"daily": {"time": ["nope", None]}}
    with app.app_context():
        user = db.session.get(User, uid)
        assert weather.ensure_weather(user, {weather.local_today(user)})["fetched"] == 0


def test_insights_page_survives_weather_failure(app, client):
    sign_in(client)
    _user(app)
    app.config["WEATHER_FETCHER"] = FakeFetcher(fail=True)
    from test_insights import add_entries
    add_entries(app, "bee@example.com", days=5)
    r = client.get("/api/insights?days=30")
    assert r.status_code == 200
    assert r.get_json()["weather"]["fetch_ok"] is False


def test_condition():
    assert weather.condition(DailyWeather(weather_code=0, precipitation_mm=0)) == "sunny"
    assert weather.condition(DailyWeather(weather_code=3, precipitation_mm=0)) == "cloudy"
    assert weather.condition(DailyWeather(weather_code=61, precipitation_mm=4)) == "rainy"
    assert weather.condition(DailyWeather(weather_code=51, precipitation_mm=0.1)) == "cloudy"
    assert weather.condition(DailyWeather(cloud_cover_pct=10)) == "sunny"
    assert weather.condition(DailyWeather()) is None


def test_place_search_rounds_and_needs_sign_in(app, client):
    app.config["WEATHER_FETCHER"] = FakeFetcher()
    assert client.get("/api/insights/places?q=leeds").status_code == 401
    sign_in(client)
    r = client.get("/api/insights/places?q=leeds")
    assert r.status_code == 200
    place = r.get_json()["places"][0]
    assert place == {"name": "Leeds, England, United Kingdom", "latitude": 53.8, "longitude": -1.55,
                     "timezone": "Europe/London", "region": "England", "country_code": "GB",
                     "country_name": "United Kingdom", "signature": place["signature"]}
    assert client.get("/api/insights/places?q=x").status_code == 400


def test_area_from_place_search_is_accepted(app, client):
    app.config["WEATHER_FETCHER"] = FakeFetcher()
    sign_in(client)
    place = client.get("/api/insights/places?q=leeds").get_json()["places"][0]
    location = {"latitude": place["latitude"], "longitude": place["longitude"], "place_name": place["name"],
                "region": place["region"], "country_code": place["country_code"],
                "country_name": place["country_name"], "signature": place["signature"]}
    r = post(client, "/api/me", {"location": location}, method="PATCH")
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["user"]["location"] == {
        "latitude": 53.8, "longitude": -1.55, "place_name": "Leeds, England, United Kingdom", "region": "England",
        "country_code": "GB", "country_name": "United Kingdom"}


@pytest.mark.parametrize("change", [
    {"place_name": "Anything I like"},
    {"region": "Somewhere else"},
    {"country_code": "FR"},
    {"country_name": "France"},
    {"latitude": 40.71},
    {"signature": None},
    {"signature": "4102444800." + "0" * 64},   # made up, far in the future
    {"signature": "nonsense"},
])
def test_edited_or_forged_area_is_refused(app, client, change):
    app.config["WEATHER_FETCHER"] = FakeFetcher()
    sign_in(client)
    place = client.get("/api/insights/places?q=leeds").get_json()["places"][0]
    location = {"latitude": place["latitude"], "longitude": place["longitude"], "place_name": place["name"],
                "region": place["region"], "country_code": place["country_code"],
                "country_name": place["country_name"], "signature": place["signature"], **change}
    r = post(client, "/api/me", {"location": location}, method="PATCH")
    assert r.status_code == 400
    assert "Search for your town again" in r.get_json()["error"]
    assert client.get("/api/me").get_json()["user"]["location"] is None


def test_area_signature_expires(app, client, monkeypatch):
    import time
    app.config["WEATHER_FETCHER"] = FakeFetcher()
    sign_in(client)
    place = client.get("/api/insights/places?q=leeds").get_json()["places"][0]
    later = time.time() + 3 * 60 * 60
    monkeypatch.setattr(time, "time", lambda: later)
    location = {"latitude": place["latitude"], "longitude": place["longitude"], "place_name": place["name"],
                "region": place["region"], "country_code": place["country_code"],
                "country_name": place["country_name"], "signature": place["signature"]}
    assert post(client, "/api/me", {"location": location}, method="PATCH").status_code == 400


def test_device_location_keeps_only_coordinates(client):
    sign_in(client)
    r = post(client, "/api/me", {"location": {"latitude": 30.2672, "longitude": -97.7431}}, method="PATCH")
    assert r.get_json()["user"]["location"] == {"latitude": 30.27, "longitude": -97.74,
                                                "place_name": "Near 30.27, -97.74", "region": None,
                                                "country_code": None, "country_name": None}


def test_place_search_failure_is_friendly(app, client):
    app.config["WEATHER_FETCHER"] = FakeFetcher(fail=True)
    sign_in(client)
    r = client.get("/api/insights/places?q=leeds")
    assert r.status_code == 502 and "isn't available" in r.get_json()["error"]


def test_reset_clears_only_own_weather(app, client):
    sign_in(client)
    uid = _user(app)
    with app.app_context():
        other = User(email="other@example.com")
        db.session.add(other)
        db.session.flush()
        db.session.add_all([DailyWeather(user_id=uid, date=date(2026, 1, 1)),
                            DailyWeather(user_id=other.id, date=date(2026, 1, 1))])
        db.session.commit()
    r = post(client, "/api/insights/weather/reset")
    assert r.get_json() == {"cleared": 1}
    with app.app_context():
        assert db.session.execute(db.select(db.func.count(DailyWeather.id))).scalar_one() == 1
