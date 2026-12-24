"""Community: how other bees are doing, in the viewer's region (Local), country and the whole world.

GET /api/community?days=7|30|90   all three areas at once (Local, Country, Global)

Privacy: only public check-ins count. Nothing here returns an email, a user id, a note, a place name below
region level or coordinates. Any figure (a day, a window around an event, a ranked area) built from fewer than
MIN_BEES different people is hidden, and the response says "enough": false instead. Each area says whether its
figures include simulated users (scripts/seed_bots.py), so the page can say so.

Each area's figures are the same for everyone who shares its country or region and calendar day, so each is
kept for a minute (app/cache.py), keyed by exactly those. Each area reads only its own check-ins.
"""
from collections import Counter, defaultdict
from datetime import timedelta

from flask import Blueprint, jsonify, request

from .. import cache
from ..auth import current_user, login_required
from ..extensions import limiter
from ..models import MOODS, CommunityEvent, MoodEntry, User, db
from ..weather import local_today

bp = Blueprint("community", __name__, url_prefix="/api/community")

RANGES = (7, 30, 90)
MIN_BEES = 5        # fewest different people behind any figure we show
EVENT_WINDOW = 3    # days before an event vs the event day and the two days after
RANK_LIMIT = 10


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


def r2(value):
    return None if value is None else round(value, 2)


def pct_change(new, old):
    if new is None or old is None or old == 0:
        return None
    return round((new - old) / old * 100, 1)


# --- Aggregation (pure functions over rows, tested directly) ------------------------------------
# A row is (user_id, date, mood, is_bot). User ids are used only to count different people and
# never leave this module.

def summarise(rows) -> dict:
    """Average mood, number of different bees and check-ins, or only {"enough": False} under the floor."""
    users = {r[0] for r in rows}
    if len(users) < MIN_BEES:
        return {"enough": False}
    moods = [r[2] for r in rows]
    return {"enough": True, "average": r2(sum(moods) / len(moods)), "bees": len(users), "checkins": len(moods)}


def mood_mix(rows) -> dict:
    users = {r[0] for r in rows}
    if len(users) < MIN_BEES:
        return {"enough": False}
    counts = Counter(r[2] for r in rows)
    total = sum(counts.values())
    return {"enough": True, "bees": len(users), "checkins": total,
            "shares": [{"mood": m, "name": MOODS[m], "share": round(counts[m] / total, 3)} for m in sorted(MOODS)]}


def _window(rows_by_day, first, last):
    out = []
    d = first
    while d <= last:
        out.extend(rows_by_day.get(d, ()))
        d += timedelta(days=1)
    return out


def event_effect(rows_by_day, day) -> dict:
    """Mood in the EVENT_WINDOW days before `day` vs `day` and the days after it, with the % change and
    how the share of good (happy, great) and hard (upset, mad) check-ins moved."""
    before_rows = _window(rows_by_day, day - timedelta(days=EVENT_WINDOW), day - timedelta(days=1))
    after_rows = _window(rows_by_day, day, day + timedelta(days=EVENT_WINDOW - 1))
    before, after = summarise(before_rows), summarise(after_rows)
    out = {"before": before, "after": after, "enough": before["enough"] and after["enough"]}
    if out["enough"]:
        out["change_pct"] = pct_change(after["average"], before["average"])
        for key, rows in (("before", before_rows), ("after", after_rows)):
            n = len(rows)
            out[key]["good_share"] = round(sum(1 for r in rows if r[2] >= 4) / n, 3)
            out[key]["hard_share"] = round(sum(1 for r in rows if r[2] <= 2) / n, 3)
    return out


def build_area(rows, today, days, events=(), groups=None) -> dict:
    """Everything one tab draws. rows: public check-ins of the area from (start - EVENT_WINDOW) to today.
    events: [(CommunityEvent, rows of the people it applies to)]. groups: {name: rows} for the ranking."""
    start = today - timedelta(days=days - 1)
    by_day = defaultdict(list)
    for r in rows:
        by_day[r[1]].append(r)
    in_range = [r for r in rows if start <= r[1] <= today]

    series = []
    d = start
    while d <= today:
        series.append({"date": d.isoformat(), **summarise(by_day.get(d, ()))})
        d += timedelta(days=1)

    def day(offset):
        return summarise(by_day.get(today - timedelta(days=offset), ()))

    now, yesterday, last_week = day(0), day(1), day(7)
    today_block = {
        "today": now, "yesterday": yesterday, "last_week": last_week,
        "vs_yesterday_pct": pct_change(now.get("average"), yesterday.get("average")),
        "vs_last_week_pct": pct_change(now.get("average"), last_week.get("average")),
    }

    event_list = []
    for ev, ev_rows in events:
        ev_by_day = defaultdict(list)
        for r in ev_rows:
            ev_by_day[r[1]].append(r)
        event_list.append({"date": ev.date.isoformat(), "title": ev.title, "description": ev.description,
                           "scope": ev.scope, "region": ev.region, **event_effect(ev_by_day, ev.date)})
    event_list.sort(key=lambda e: e["date"])

    ranking = None
    if groups is not None:
        ranking = []
        for name, g_rows in groups.items():
            s = summarise([r for r in g_rows if r[1] == today])
            if s["enough"]:
                ranking.append({"name": name, "average": s["average"], "bees": s["bees"]})
        ranking.sort(key=lambda g: (-g["average"], g["name"]))
        ranking = ranking[:RANK_LIMIT]

    bees = {r[0] for r in in_range}
    return {
        "available": True,
        "range": {"days": days, "start": start.isoformat(), "end": today.isoformat()},
        "min_bees": MIN_BEES,
        "bees": len(bees) if len(bees) >= MIN_BEES else None,
        "enough": len(bees) >= MIN_BEES,
        "series": series,
        "today": today_block,
        "mix": mood_mix(in_range),
        "events": event_list,
        "ranking": ranking,
        "includes_bots": any(r[3] for r in rows),
    }


# --- Queries ------------------------------------------------------------------------------------

def _rows(first, last, *where, extra=()):
    """Public check-ins between two dates as (user_id, date, mood, is_bot, *extra). Never notes or emails."""
    return db.session.execute(
        db.select(MoodEntry.user_id, MoodEntry.date, MoodEntry.mood, User.is_bot, *extra)
        .join(User, User.id == MoodEntry.user_id)
        .where(MoodEntry.is_public.is_(True), MoodEntry.date >= first, MoodEntry.date <= last, *where)
    ).all()


def _events(first, last, *where):
    return db.session.execute(
        db.select(CommunityEvent).where(CommunityEvent.date >= first, CommunityEvent.date <= last, *where)
        .order_by(CommunityEvent.date)
    ).scalars().all()


def _global_area(today, days):
    """Every public check-in; ranked by country."""
    start = today - timedelta(days=days - 1)
    rows = _rows(start - timedelta(days=EVENT_WINDOW), today, extra=(User.country_code,))
    names = dict(db.session.execute(
        db.select(User.country_code, db.func.max(User.country_name)).where(User.country_code.is_not(None))
        .group_by(User.country_code)
    ).all())
    by_country = defaultdict(list)
    for r in rows:
        if r[4]:
            by_country[names.get(r[4]) or r[4]].append(r)
    events = [(ev, rows) for ev in _events(start, today, CommunityEvent.scope == "global")]
    return {"name": "Global", **build_area(rows, today, days, events, dict(by_country))}


def _country_area(today, days, country, name):
    """The viewer's country; its own events plus each region's local events; ranked by region."""
    start = today - timedelta(days=days - 1)
    rows = _rows(start - timedelta(days=EVENT_WINDOW), today, User.country_code == country, extra=(User.region,))
    by_region = defaultdict(list)
    for r in rows:
        if r[4]:
            by_region[r[4]].append(r)
    events = []
    for ev in _events(start, today, CommunityEvent.country_code == country,
                      CommunityEvent.scope.in_(("country", "local"))):
        events.append((ev, rows if ev.scope == "country" else by_region.get(ev.region, [])))
    return {"name": name, **build_area(rows, today, days, events, dict(by_region))}


def _local_area(today, days, country, region):
    """The viewer's region (state, province) within their country."""
    start = today - timedelta(days=days - 1)
    rows = _rows(start - timedelta(days=EVENT_WINDOW), today, User.country_code == country, User.region == region)
    events = [(ev, rows) for ev in _events(start, today, CommunityEvent.scope == "local",
                                           CommunityEvent.country_code == country, CommunityEvent.region == region)]
    return {"name": region, **build_area(rows, today, days, events)}


@bp.get("")
@login_required
@limiter.limit("30 per minute; 600 per day", key_func=_user_key)
def community():
    user = current_user()
    try:
        days = int(request.args.get("days", 30))
    except ValueError:
        days = 0
    if days not in RANGES:
        return jsonify(error="days must be 7, 30 or 90."), 400

    # The viewer's own day (their time zone), country and region choose which shared answers they get.
    # Events near the end of the range still get their days after, as far as they have happened.
    today = local_today(user)
    country = user.country_code
    region = user.region

    areas = {"global": cache.cached(("community", "global", days, today), lambda: _global_area(today, days))}
    if country:
        name = user.country_name or country
        areas["country"] = cache.cached(("community", "country", days, today, country, name),
                                        lambda: _country_area(today, days, country, name))
    else:
        areas["country"] = {"name": "Your country", "available": False, "reason": "no_area"}
    if country and region:
        areas["local"] = cache.cached(("community", "local", days, today, country, region),
                                      lambda: _local_area(today, days, country, region))
    else:
        areas["local"] = {"name": "Your area", "available": False,
                          "reason": "no_region" if country else "no_area"}

    return jsonify(days=days, min_bees=MIN_BEES, areas=areas)
