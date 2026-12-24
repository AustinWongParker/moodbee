"""Dashboard: the home page after sign-in. A quick look; Insights has the deep analysis.

GET /api/dashboard?days=7|30|90   everything the page draws (fetches missing weather first)

- today: which check-ins are done today (the user's local date)
- trend: daily average mood for the range, with a 7-day moving average, and the weather of each day
- change: latest logged day vs the logged day before it, and the last 7 days vs the 7 before, as % change
  of the average mood score (1-5)
- stats: streak, best and worst day this month, most common mood and top tag on good days (last 30 days)
"""
from collections import Counter, defaultdict
from datetime import timedelta

from flask import Blueprint, jsonify, request
from sqlalchemy.orm import selectinload

from .. import weather
from ..auth import current_user, login_required
from ..extensions import limiter
from ..models import MOODS, SLOTS, DailyWeather, MoodEntry, User, db

bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")

RANGES = (7, 30, 90)
MOVING_DAYS = 7      # moving average window, in calendar days
STATS_DAYS = 30      # most common mood and top tag look at this many days
GOOD_DAY = 4.0       # a day whose average mood is at least this counts as good
STREAK_LOOKBACK = 400


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


# --- Maths (pure functions, tested directly) ----------------------------------------------------

def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def r2(value):
    return None if value is None else round(value, 2)


def pct_change(new, old):
    """Percent change from old to new, or None. Mood scores are 1-5, so old is never zero."""
    if new is None or old is None or old == 0:
        return None
    return round((new - old) / old * 100, 1)


def moving_average(day_moods: dict, day, window=MOVING_DAYS):
    """Average of the daily averages logged in the `window` calendar days ending on `day`."""
    return mean(day_moods.get(day - timedelta(days=i)) for i in range(window))


def streak(logged_days: set, today) -> dict:
    """Days in a row with at least one check-in, ending today. If today has none yet, the streak that ended
    yesterday still counts (it isn't broken until the day is over)."""
    start = today if today in logged_days else today - timedelta(days=1)
    n = 0
    while start - timedelta(days=n) in logged_days:
        n += 1
    return {"days": n, "includes_today": n > 0 and today in logged_days}


def day_change(day_moods: dict) -> dict | None:
    """The latest logged day against the logged day before it."""
    days = sorted(day_moods)
    if len(days) < 2:
        return None
    latest, previous = days[-1], days[-2]
    new, old = day_moods[latest], day_moods[previous]
    return {"latest": {"date": latest.isoformat(), "average": r2(new)},
            "previous": {"date": previous.isoformat(), "average": r2(old)},
            "diff": r2(new - old), "pct": pct_change(new, old)}


def week_change(day_moods: dict, today) -> dict:
    """The last 7 days (today included) against the 7 days before, as averages of the logged days."""
    this = [day_moods[d] for d in (today - timedelta(days=i) for i in range(7)) if d in day_moods]
    last = [day_moods[d] for d in (today - timedelta(days=i) for i in range(7, 14)) if d in day_moods]
    new, old = mean(this), mean(last)
    return {"this_week": {"average": r2(new), "days": len(this)},
            "last_week": {"average": r2(old), "days": len(last)},
            "diff": r2(new - old) if new is not None and old is not None else None,
            "pct": pct_change(new, old)}


def top_good_tag(day_moods: dict, day_tags: dict, names: dict) -> dict | None:
    """The tag on the most good days (average mood GOOD_DAY or more), if it shows up on at least 2."""
    good = [d for d, m in day_moods.items() if m >= GOOD_DAY]
    counts = Counter(t for d in good for t in day_tags.get(d, ()))
    if not counts:
        return None
    tag, n = min(counts.items(), key=lambda kv: (-kv[1], names[kv[0]]))  # ties: alphabetical
    if n < 2:
        return None
    return {"name": names[tag], "days": n, "good_days": len(good)}


# --- Building the page's data -------------------------------------------------------------------

def _weather_dict(w: DailyWeather | None) -> dict | None:
    if w is None:
        return None
    return {"temp_high_c": w.temp_high_c, "temp_low_c": w.temp_low_c, "precipitation_mm": w.precipitation_mm,
            "weather_code": w.weather_code, "condition": weather.condition(w)}


def build_dashboard(user: User, days: int, entries, weather_rows, logged_days: set) -> dict:
    today = weather.local_today(user)
    start = today - timedelta(days=days - 1)
    month_start = today.replace(day=1)

    by_day = defaultdict(dict)
    day_tags = defaultdict(set)
    names = {}
    for e in entries:
        by_day[e.date][e.slot] = e.mood
        for t in e.tags:
            day_tags[e.date].add(t.id)
            names[t.id] = t.name
    day_moods = {d: mean(s.values()) for d, s in by_day.items()}
    wx = {w.date: w for w in weather_rows}

    trend = []
    for i in range(days):
        d = start + timedelta(days=i)
        avg = day_moods.get(d)
        trend.append({"date": d.isoformat(), "average": r2(avg), "check_ins": len(by_day.get(d, {})),
                      "moving": r2(moving_average(day_moods, d)), "weather": _weather_dict(wx.get(d))})

    month = {d: m for d, m in day_moods.items() if d >= month_start}
    best = max(month.items(), key=lambda kv: (kv[1], kv[0])) if month else None
    worst = min(month.items(), key=lambda kv: (kv[1], -kv[0].toordinal())) if month else None

    stats_start = today - timedelta(days=STATS_DAYS - 1)
    recent = [e for e in entries if e.date >= stats_start]
    mood_counts = Counter(e.mood for e in recent)
    common = None
    if mood_counts:
        mood, n = max(mood_counts.items(), key=lambda kv: (kv[1], kv[0]))
        common = {"mood": mood, "name": MOODS[mood], "count": n, "check_ins": len(recent)}
    recent_moods = {d: m for d, m in day_moods.items() if d >= stats_start}

    return {
        "today": {"date": today.isoformat(), "slots": {s: by_day.get(today, {}).get(s) for s in SLOTS},
                  "done": len(by_day.get(today, {})), "average": r2(day_moods.get(today))},
        "range": {"days": days, "start": start.isoformat(), "end": today.isoformat()},
        "has_entries": bool(logged_days),
        "trend": trend,
        "change": {"day": day_change(day_moods), "week": week_change(day_moods, today)},
        "stats": {
            "streak": streak(logged_days, today),
            "best_day": {"date": best[0].isoformat(), "average": r2(best[1])} if best else None,
            "worst_day": {"date": worst[0].isoformat(), "average": r2(worst[1])} if worst and len(month) > 1 else None,
            "month_days": len(month),
            "common_mood": common,
            "top_good_tag": top_good_tag(recent_moods, day_tags, names),
            "stats_days": STATS_DAYS,
        },
        "weather": {"has_location": user.latitude is not None, "place_name": user.place_name,
                    "today": _weather_dict(wx.get(today))},
    }


@bp.get("")
@login_required
@limiter.limit("30 per minute; 500 per day", key_func=_user_key)  # each call may fetch weather from Open-Meteo
def dashboard():
    user = current_user()
    try:
        days = int(request.args.get("days", 30))
    except ValueError:
        days = 0
    if days not in RANGES:
        return jsonify(error="days must be 7, 30 or 90."), 400
    today = weather.local_today(user)
    start = today - timedelta(days=days - 1)
    # Earlier days too: the moving average, last week and this month reach back before a short range.
    fetch_from = min(start - timedelta(days=MOVING_DAYS - 1), today - timedelta(days=max(13, STATS_DAYS - 1)),
                     today.replace(day=1))
    entries = db.session.execute(
        db.select(MoodEntry).options(selectinload(MoodEntry.tags))
        .where(MoodEntry.user_id == user.id, MoodEntry.date >= fetch_from, MoodEntry.date <= today)
        .order_by(MoodEntry.date, MoodEntry.slot)
    ).scalars().all()
    logged_days = set(db.session.execute(
        db.select(MoodEntry.date).distinct()
        .where(MoodEntry.user_id == user.id, MoodEntry.date > today - timedelta(days=STREAK_LOOKBACK),
               MoodEntry.date <= today)
    ).scalars())

    range_days = {start + timedelta(days=i) for i in range(days)}
    weather_status = weather.ensure_weather(user, range_days)
    weather_rows = db.session.execute(
        db.select(DailyWeather).where(DailyWeather.user_id == user.id,
                                      DailyWeather.date >= start, DailyWeather.date <= today)
    ).scalars().all()
    data = build_dashboard(user, days, entries, weather_rows, logged_days)
    data["weather"]["fetch_ok"] = weather_status["ok"]
    return jsonify(data)
