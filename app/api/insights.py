"""Insights: how mood relates to time of day, weekday, weather, tags and the words in notes.

GET  /api/insights?days=30|60|90    everything the Insights page draws (fetches missing weather first)
GET  /api/insights?start=YYYY-MM-DD&end=YYYY-MM-DD   the same for a custom range (at most MAX_CUSTOM_DAYS days)
GET  /api/insights/places?q=...     place search for Settings (Open-Meteo geocoding, proxied: CSP stays 'self')
POST /api/insights/weather/reset    forget cached weather, after the user changes their area
GET  /api/insights/summary          AI summary status and the latest summary
POST /api/insights/summary          write a new AI summary of the last 30 days (opt-in, rate limited)

Patterns are only claimed with at least MIN_DAYS days of data, and every claim says how many days it rests on.
"""
import math
import re
from collections import Counter, defaultdict
from datetime import date, timedelta

from flask import Blueprint, jsonify, request
from sqlalchemy.orm import selectinload

from .. import ai_summary, weather
from ..auth import current_user, login_required
from ..extensions import limiter
from ..models import SLOTS, DailyWeather, MoodEntry, User, db
from .account import sign_place

bp = Blueprint("insights", __name__, url_prefix="/api/insights")


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


RANGES = (30, 60, 90)
MAX_CUSTOM_DAYS = 366   # a custom range: at most about a year, as weather may be fetched for each day
MIN_DAYS = 10          # fewest days before we describe a pattern
MIN_GROUP_DAYS = 3     # fewest days on each side of a comparison (with/without a tag, sunny/other)
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
CONDITIONS = ("sunny", "cloudy", "rainy")
TAG_GROUPS = (("activity", "Activities"), ("food", "Food and drink"), ("sleep", "Sleep"),
              ("social", "People"), ("other", "Other"))

STOP_WORDS = frozenset("""
a about above after again against all also am an and any are aren't as at be because been before being below
between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down during each few
for from further get got had hadn't has hasn't have haven't having he he'd he'll he's her here here's hers herself
him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself just let's like me more most
much mustn't my myself no nor not now of off on once only or other ought our ours ourselves out over own really
same shan't she she'd she'll she's should shouldn't so some still such than that that's the their theirs them
themselves then there there's these they they'd they'll they're they've this those through to too today tonight
under until up very was wasn't we we'd we'll we're we've went were weren't what what's when when's where where's
which while who who's whom why why's will with won't would wouldn't you you'd you'll you're you've your yours
yourself yourselves day bit lot quite pretty feel feeling felt kind sort thing things morning afternoon evening
night going go gone getting one two back made make way well even though yet ok okay im ive dont didnt cant
""".split())
WORD = re.compile(r"[a-z][a-z']+")


# --- Maths (pure functions, tested directly) ----------------------------------------------------

def mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def pearson(xs, ys):
    """Pearson correlation of paired values, or None when it can't be computed."""
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    n = len(pairs)
    if n < 2:
        return None
    mx = sum(p[0] for p in pairs) / n
    my = sum(p[1] for p in pairs) / n
    sxx = sum((x - mx) ** 2 for x, _ in pairs)
    syy = sum((y - my) ** 2 for _, y in pairs)
    if sxx == 0 or syy == 0:
        return None
    sxy = sum((x - mx) * (y - my) for x, y in pairs)
    return max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))


def r1(value, digits=1):
    return None if value is None else round(value, digits)


def tag_effects(day_moods: dict, day_tags: dict) -> list[dict]:
    """For each tag: average daily mood on days with it vs days without, the difference and the counts.

    day_moods: {date: average mood}; day_tags: {date: set of tag ids}."""
    all_tags = set().union(*day_tags.values()) if day_tags else set()
    out = []
    for tag in all_tags:
        with_tag = [m for d, m in day_moods.items() if tag in day_tags.get(d, ())]
        without = [m for d, m in day_moods.items() if tag not in day_tags.get(d, ())]
        avg_with, avg_without = mean(with_tag), mean(without)
        effect = avg_with - avg_without if avg_with is not None and avg_without is not None else None
        enough = (len(with_tag) >= MIN_GROUP_DAYS and len(without) >= MIN_GROUP_DAYS
                  and len(day_moods) >= MIN_DAYS)
        out.append({"tag": tag, "days_with": len(with_tag), "days_without": len(without),
                    "mood_with": avg_with, "mood_without": avg_without, "effect": effect, "enough": enough})
    out.sort(key=lambda t: (not t["enough"], -(t["effect"] if t["effect"] is not None else -99)))
    return out


def correlation_sentence(r, n, subject="warmer days", opposite="cooler days"):
    if n < MIN_DAYS or r is None:
        return None
    strength = abs(r)
    if strength < 0.2:
        return f"No clear link between temperature and your mood so far."
    side = subject if r > 0 else opposite
    if strength < 0.4:
        return f"You tend to feel a little better on {side}."
    return f"You tend to feel noticeably better on {side}."


def condition_sentence(groups: dict) -> str | None:
    """groups: {"sunny": [moods], ...}. Picks the kind of day that stands out most, if any."""
    total = sum(len(v) for v in groups.values())
    if total < MIN_DAYS:
        return None
    best = None
    for kind, moods in groups.items():
        others = [m for k, v in groups.items() if k != kind for m in v]
        if len(moods) < MIN_GROUP_DAYS or len(others) < MIN_GROUP_DAYS:
            continue
        diff = mean(moods) - mean(others)
        if best is None or abs(diff) > abs(best[1]):
            best = (kind, diff, len(moods))
    if best is None:
        return None
    kind, diff, _ = best
    if abs(diff) < 0.25:
        return "Sunny, cloudy or rainy, your mood looks about the same so far."
    amount = "a bit" if abs(diff) < 0.6 else "quite a lot"
    better = "better" if diff > 0 else "lower"
    return f"You tend to feel {amount} {better} on {kind} days ({diff:+.1f} compared with other days)."


def words(text: str) -> set[str]:
    found = set()
    for w in WORD.findall(text.lower()):
        w = w.strip("'")
        if w.endswith("'s"):
            w = w[:-2]
        if len(w) >= 3 and w not in STOP_WORDS:
            found.add(w)
    return found


def keywords(entries, limit=8) -> dict:
    """Words used more on good check-ins (mood 4-5) than on hard ones (mood 1-2), and the other way round.
    Counts how many check-ins use a word, not how often it is repeated in one note."""
    good, bad = Counter(), Counter()
    n_good = n_bad = 0
    for e in entries:
        if not e.note:
            continue
        found = words(e.note)
        if e.mood >= 4:
            n_good += 1
            good.update(found)
        elif e.mood <= 2:
            n_bad += 1
            bad.update(found)

    def side(mine, theirs, n_mine, n_theirs):
        picked = []
        for word, count in mine.items():
            if count < 2:
                continue
            rate_mine = count / n_mine
            rate_theirs = theirs[word] / n_theirs if n_theirs else 0
            if rate_mine > rate_theirs * 1.5:
                picked.append((count, rate_mine - rate_theirs, word))
        picked.sort(reverse=True)
        return [{"word": w, "count": c} for c, _, w in picked[:limit]]

    return {"good": side(good, bad, n_good, n_bad), "bad": side(bad, good, n_bad, n_good),
            "good_notes": n_good, "bad_notes": n_bad}


# --- Building the page's data -------------------------------------------------------------------

def build_insights(user: User, start, end, entries, weather_rows, custom=False) -> dict:
    days = (end - start).days + 1

    by_day = defaultdict(dict)
    day_tags = defaultdict(set)
    tag_info = {}
    for e in entries:
        by_day[e.date][e.slot] = e.mood
        for t in e.tags:
            day_tags[e.date].add(t.id)
            tag_info[t.id] = t
    day_moods = {d: mean(slots.values()) for d, slots in by_day.items()}

    series = [{"date": d.isoformat(), "average": r1(day_moods[d], 2),
               **{s: by_day[d].get(s) for s in SLOTS}} for d in sorted(by_day)]

    slot_stats = []
    for s in SLOTS:
        moods = [e.mood for e in entries if e.slot == s]
        slot_stats.append({"slot": s, "average": r1(mean(moods), 2), "count": len(moods)})
    weekday_stats = []
    for i, name in enumerate(WEEKDAYS):
        moods = [e.mood for e in entries if e.date.weekday() == i]
        weekday_stats.append({"weekday": name, "average": r1(mean(moods), 2), "count": len(moods)})

    # Weather vs mood
    wx = {w.date: w for w in weather_rows}
    points, groups = [], {k: [] for k in CONDITIONS}
    for d in sorted(day_moods):
        w = wx.get(d)
        if w is None:
            continue
        kind = weather.condition(w)
        points.append({"date": d.isoformat(), "temp_high_c": w.temp_high_c, "mood": r1(day_moods[d], 2),
                       "condition": kind, "precipitation_mm": w.precipitation_mm,
                       "sunshine_hours": w.sunshine_hours})
        if kind:
            groups[kind].append(day_moods[d])
    temp_pairs = [(p["temp_high_c"], p["mood"]) for p in points if p["temp_high_c"] is not None]
    r = pearson([p[0] for p in temp_pairs], [p[1] for p in temp_pairs])
    weather_days = len(points)
    weather_block = {
        "has_location": user.latitude is not None,
        "place_name": user.place_name,
        "days": weather_days,
        "enough": weather_days >= MIN_DAYS,
        "min_days": MIN_DAYS,
        "points": points,
        "temperature": {"r": r1(r, 2), "days": len(temp_pairs),
                        "sentence": correlation_sentence(r, len(temp_pairs))},
        "conditions": [{"condition": k, "average": r1(mean(v), 2), "days": len(v)} for k, v in groups.items()],
        "conditions_sentence": condition_sentence(groups),
    }

    # Tags, split by category
    effects = tag_effects(day_moods, day_tags)
    tag_groups = []
    for category, label in TAG_GROUPS:
        items = []
        for t in effects:
            tag = tag_info[t["tag"]]
            if tag.category != category:
                continue
            items.append({"name": tag.name, "days_with": t["days_with"], "days_without": t["days_without"],
                          "mood_with": r1(t["mood_with"], 2), "mood_without": r1(t["mood_without"], 2),
                          "effect": r1(t["effect"], 2), "enough": t["enough"]})
        if items:
            tag_groups.append({"category": category, "label": label, "tags": items})

    return {
        "range": {"days": days, "start": start.isoformat(), "end": end.isoformat(), "custom": custom},
        "min_days": MIN_DAYS,
        "totals": {"entries": len(entries), "days": len(day_moods), "average": r1(mean(day_moods.values()), 2),
                   "notes": sum(1 for e in entries if e.note)},
        "series": series,
        "slots": slot_stats,
        "weekdays": weekday_stats,
        "weather": weather_block,
        "tags": tag_groups,
        "keywords": keywords(entries),
    }


@bp.get("")
@login_required
@limiter.limit("30 per minute; 500 per day", key_func=_user_key)  # each call may fetch weather from Open-Meteo
def insights():
    user = current_user()
    today = weather.local_today(user)
    custom = "start" in request.args or "end" in request.args
    if custom:
        try:
            start = date.fromisoformat(request.args.get("start", ""))
            end = date.fromisoformat(request.args.get("end", ""))
        except ValueError:
            return jsonify(error="Pick a start and an end date."), 400
        if start > end:
            return jsonify(error="The start date must be on or before the end date."), 400
        if end > today:
            return jsonify(error="The end date can't be after today."), 400
        if (end - start).days + 1 > MAX_CUSTOM_DAYS:
            return jsonify(error="A custom range can be at most a year long."), 400
    else:
        try:
            days = int(request.args.get("days", 30))
        except ValueError:
            days = 0
        if days not in RANGES:
            return jsonify(error="days must be 30, 60 or 90."), 400
        end = today
        start = end - timedelta(days=days - 1)
    entries = db.session.execute(
        db.select(MoodEntry).options(selectinload(MoodEntry.tags))
        .where(MoodEntry.user_id == user.id, MoodEntry.date >= start, MoodEntry.date <= end)
        .order_by(MoodEntry.date, MoodEntry.slot)
    ).scalars().all()

    weather_status = weather.ensure_weather(user, {e.date for e in entries})
    weather_rows = db.session.execute(
        db.select(DailyWeather).where(DailyWeather.user_id == user.id,
                                      DailyWeather.date >= start, DailyWeather.date <= end)
    ).scalars().all()
    data = build_insights(user, start, end, entries, weather_rows, custom)
    data["weather"]["fetch_ok"] = weather_status["ok"]
    data["range"]["today"] = today.isoformat()  # the user's today, for the custom range's "to today"
    return jsonify(data)


@bp.get("/places")
@login_required
@limiter.limit("30 per minute")
@limiter.limit("30 per minute; 300 per day", key_func=_user_key)
def places():
    q = (request.args.get("q") or "").strip()
    if not 2 <= len(q) <= 80:
        return jsonify(error="Type at least 2 letters of a town or city."), 400
    try:
        found = weather.geocode(q)
    except RuntimeError as err:
        return jsonify(error=str(err)), 502
    # Signed, so Settings can save one of these as the user's area and nothing else (the name is shown to all).
    for place in found:
        place["signature"] = sign_place({"latitude": place["latitude"], "longitude": place["longitude"],
                                         "place_name": place["name"], "region": place["region"],
                                         "country_code": place["country_code"], "country_name": place["country_name"]})
    return jsonify(places=found)


@bp.post("/weather/reset")
@login_required
@limiter.limit("10 per hour", key_func=_user_key)
def reset_weather():
    return jsonify(cleared=weather.clear_weather(current_user()))


@bp.get("/summary")
@login_required
def summary_status():
    return jsonify(ai_summary.status(current_user()))


@bp.post("/summary")
@login_required
@limiter.limit("6 per hour")
def summary_create():
    user = current_user()
    try:
        summary = ai_summary.generate(user)
    except ai_summary.SummaryError as err:
        return jsonify(error=err.message, code=err.code), err.status
    return jsonify(summary=summary.to_dict(), status=ai_summary.status(user))
