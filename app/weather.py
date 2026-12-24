"""Daily weather for a user's approximate area, from Open-Meteo (free, no key).

- Recent days come from the forecast API, older days from the archive API (it lags about 5 days).
- Results are cached in `DailyWeather`, one row per user and day. A day is fetched again only while it isn't
  over yet (at most every few hours), so a finished day is fetched once.
- Only the rounded location (about 1 km) is sent. Every call has a timeout, and a failure never raises:
  pages simply show the weather they already have.
- Tests inject a fake fetcher: `app.config["WEATHER_FETCHER"] = fn(url, params, timeout) -> dict`.
"""
import logging
import time
from datetime import date as Day, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from flask import current_app
from sqlalchemy.exc import IntegrityError

from .models import DailyWeather, User, db, utcnow

log = logging.getLogger(__name__)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
DAILY_FIELDS = "temperature_2m_max,temperature_2m_min,precipitation_sum,cloud_cover_mean,sunshine_duration,weather_code"
TIMEOUT = (3.05, 8)            # connect, read (seconds)
ARCHIVE_LAG_DAYS = 7           # days older than this come from the archive
TODAY_REFRESH = timedelta(hours=3)
FAILURE_PAUSE = 600            # after a failed call, wait this long (seconds) before trying again for that user
MAX_DAYS = 400
_paused_until: dict[int, float] = {}


def _default_fetcher(url: str, params: dict, timeout) -> dict:
    response = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": "moodbee"})
    response.raise_for_status()
    return response.json()


def _fetcher():
    return current_app.config.get("WEATHER_FETCHER") or _default_fetcher


def local_today(user: User) -> Day:
    try:
        tz = ZoneInfo(user.timezone or "UTC")
    except Exception:  # unknown zone: fall back to UTC
        tz = timezone.utc
    return datetime.now(tz).date()


def _local_date_of(moment: datetime, user: User) -> Day:
    try:
        tz = ZoneInfo(user.timezone or "UTC")
    except Exception:
        tz = timezone.utc
    return moment.replace(tzinfo=timezone.utc).astimezone(tz).date()


def needs_fetch(row: DailyWeather | None, day: Day, user: User, now: datetime | None = None) -> bool:
    """A missing day needs fetching; a cached day only if it was fetched before it was over."""
    if row is None:
        return True
    now = now or utcnow()
    if _local_date_of(row.fetched_at, user) > day:
        return False  # fetched after the day ended: final
    return now - row.fetched_at >= TODAY_REFRESH


def _parse(payload: dict) -> dict[Day, dict]:
    daily = (payload or {}).get("daily") or {}
    dates = daily.get("time") or []
    out = {}

    def col(name, i):
        values = daily.get(name) or []
        value = values[i] if i < len(values) else None
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    for i, text in enumerate(dates):
        try:
            day = Day.fromisoformat(text)
        except (TypeError, ValueError):
            continue
        sunshine = col("sunshine_duration", i)
        code = col("weather_code", i)
        row = {
            "temp_high_c": col("temperature_2m_max", i),
            "temp_low_c": col("temperature_2m_min", i),
            "precipitation_mm": col("precipitation_sum", i),
            "cloud_cover_pct": col("cloud_cover_mean", i),
            "sunshine_hours": round(sunshine / 3600, 2) if sunshine is not None else None,
            "weather_code": int(code) if code is not None else None,
        }
        if any(v is not None for v in row.values()):
            out[day] = row
    return out


def _call(url: str, user: User, start: Day, end: Day) -> dict[Day, dict]:
    params = {
        "latitude": round(user.latitude, 2),
        "longitude": round(user.longitude, 2),
        "daily": DAILY_FIELDS,
        "timezone": user.timezone or "UTC",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
    }
    return _parse(_fetcher()(url, params, TIMEOUT))


def ensure_weather(user: User, days) -> dict:
    """Make sure `DailyWeather` has rows for these local dates. Returns {"ok": bool, "fetched": n}.

    Never raises for network or data problems."""
    if user.latitude is None or user.longitude is None:
        return {"ok": True, "fetched": 0, "reason": "no_location"}
    today = local_today(user)
    wanted = sorted({d for d in days if d <= today})[-MAX_DAYS:]
    if not wanted:
        return {"ok": True, "fetched": 0}
    existing = {
        w.date: w for w in db.session.execute(
            db.select(DailyWeather).where(
                DailyWeather.user_id == user.id, DailyWeather.date.in_(wanted)
            )
        ).scalars()
    }
    now = utcnow()
    missing = [d for d in wanted if needs_fetch(existing.get(d), d, user, now)]
    if not missing:
        return {"ok": True, "fetched": 0}
    if _paused_until.get(user.id, 0) > time.monotonic():
        return {"ok": False, "fetched": 0, "reason": "paused"}

    boundary = today - timedelta(days=ARCHIVE_LAG_DAYS)
    groups = [
        (ARCHIVE_URL, [d for d in missing if d <= boundary]),
        (FORECAST_URL, [d for d in missing if d > boundary]),
    ]
    results: dict[Day, dict] = {}
    ok = True
    for url, group in groups:
        if not group:
            continue
        try:
            results.update(_call(url, user, group[0], group[-1]))
        except Exception as err:  # network, HTTP error, bad JSON: keep going without it
            ok = False
            log.warning("Weather fetch failed (%s): %s", url.split("/")[2], err)
    if not ok:
        _paused_until[user.id] = time.monotonic() + FAILURE_PAUSE

    fetched = 0
    for day in missing:
        values = results.get(day)
        if values is None:
            continue
        row = existing.get(day)
        if row is None:
            row = DailyWeather(user_id=user.id, date=day)
            db.session.add(row)
        for key, value in values.items():
            setattr(row, key, value)
        row.fetched_at = now
        fetched += 1
    try:
        db.session.commit()
    except IntegrityError:  # another request saved the same day first
        db.session.rollback()
    return {"ok": ok, "fetched": fetched}


def clear_weather(user: User) -> int:
    """Forget cached weather (after the user moves), so it is fetched again for the new area."""
    count = db.session.execute(db.delete(DailyWeather).where(DailyWeather.user_id == user.id)).rowcount
    db.session.commit()
    _paused_until.pop(user.id, None)
    return count or 0


# --- What kind of day was it? -------------------------------------------------------------------

def condition(w: DailyWeather) -> str | None:
    """'sunny', 'cloudy' or 'rainy' (rain, snow, showers or storms), from the WMO code and amounts."""
    code, rain, cloud = w.weather_code, w.precipitation_mm, w.cloud_cover_pct
    if code is not None and code >= 51 and (rain is None or rain >= 0.5):
        return "rainy"
    if rain is not None and rain >= 2:
        return "rainy"
    if code is not None:
        return "sunny" if code <= 1 else "cloudy"
    if cloud is not None:
        return "sunny" if cloud < 40 else "cloudy"
    return None


# --- Place search (for Settings) ----------------------------------------------------------------

def geocode(query: str) -> list[dict]:
    """Search places by name. Returns up to 6 matches with coordinates rounded to about 1 km.
    Raises RuntimeError if the service can't be reached."""
    try:
        payload = _fetcher()(GEOCODE_URL, {"name": query, "count": 6, "language": "en", "format": "json"}, TIMEOUT)
    except Exception as err:
        log.warning("Place search failed: %s", err)
        raise RuntimeError("Place search isn't available right now.") from err
    places = []
    for item in (payload or {}).get("results") or []:
        lat, lon = item.get("latitude"), item.get("longitude")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            continue
        parts = [item.get("name"), item.get("admin1"), item.get("country")]
        label = ", ".join(dict.fromkeys(str(p) for p in parts if p))[:120]
        places.append({"name": label, "latitude": round(lat, 2), "longitude": round(lon, 2),
                       "timezone": item.get("timezone"),
                       "region": (str(item["admin1"])[:120] if item.get("admin1") else None),
                       "country_code": (str(item["country_code"]).upper()[:2] if item.get("country_code") else None),
                       "country_name": (str(item["country"])[:120] if item.get("country") else None)})
    return places
