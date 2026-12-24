"""Simulate one person using moodbee for 30, 90, 180 or 360 days, to try Home, Calendar and Insights with history.

    .venv\\Scripts\\python scripts\\simulate_user.py               (all four: 30, 90, 180 and 360 days)
    .venv\\Scripts\\python scripts\\simulate_user.py --days 90     (just one)
    .venv\\Scripts\\python scripts\\simulate_user.py --remove      (delete the simulated people)

Each length gets its own account, so you can compare them: sim-30@uat.test, sim-90@uat.test, sim-180@uat.test
and sim-360@uat.test. To look at one, open the sign-in page, type its address and press "Skip sign-in (UAT only)".
Re-running replaces that account's history. Refuses to run in production, and never touches anyone else.

The person ("Sam", in Austin, Texas) behaves like a real user rather than a random one:
- Keeps the habit up at first, then has lapses: a forgotten check-in here and there, busy days with just one,
  and a couple of breaks of several days (a trip, a bad week). Weekend mornings are skipped more often.
- Mood has a baseline that drifts slowly (a better month, a worse one), a small winter dip, and is lifted by
  weekends, walking the dog, exercise, seeing friends and sunny mild days; lowered by sleeping badly, work
  stress, rain and heat. Two "life events": a rough patch and a holiday.
- Uses the starter tags the way people do (some daily, some weekly), and writes short notes about half the time,
  matching the mood and tags. Most check-ins are private; a few are shared.
- Weather for each day is simulated (Austin seasons, rainy spells) and saved as already fetched, so Insights'
  weather charts work without calling the weather service.
"""
import argparse
import math
import os
import random
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from app.models import DailyWeather, MoodEntry, User, db, seed_starter_tags  # noqa: E402
from app.weather import local_today  # noqa: E402

PRESETS = (30, 90, 180, 360)
DOMAIN = "uat.test"
TZ = "America/Chicago"
HOME = dict(latitude=30.27, longitude=-97.74, place_name="Austin, Texas, United States", region="Texas",
            country_code="US", country_name="United States", timezone=TZ)

NOTES = {
    "walked the dog": ["Long walk with Biscuit by the lake", "Dog walk before work", "Biscuit made a new friend at the park"],
    "exercise": ["Good run along the trail", "Gym after work, felt strong", "Yoga class, much calmer"],
    "coffee": ["Coffee with a view", "Needed that coffee", "Tried the new café on South Congress"],
    "alcohol": ["Drinks after work", "Wine with dinner", "One too many last night"],
    "fast food": ["Grabbed tacos on the way home", "Fast food again, too tired to cook"],
    "home cooked": ["Cooked a proper dinner", "Made soup for the week", "Pancakes for breakfast"],
    "slept well": ["Slept like a log", "Finally a full night's sleep"],
    "slept badly": ["Barely slept", "Woke up at 3am and couldn't drop off", "Tired all day"],
    "saw friends": ["Dinner with friends", "Game night with the group", "Caught up with Maya"],
    "work stress": ["Deadline day, stressful", "Too many meetings", "Boss was on my case"],
}
MOOD_NOTES = {
    5: ["Brilliant day", "Everything clicked today", "So grateful today"],
    4: ["Good day overall", "Feeling pretty good", "Nice and steady"],
    3: ["Fine, nothing special", "Ordinary day", "A bit meh"],
    2: ["Flat today", "Bit low", "Not my best day"],
    1: ["Really rough day", "Just want this day to end", "Awful day"],
}
SLOT_HOURS = {"morning": (7, 10), "afternoon": (12, 16), "night": (19, 23)}


def simulate_weather(rng, day):
    """A plausible Austin day: hot summers, mild winters, rainy spells in spring and autumn."""
    season = math.cos((day.timetuple().tm_yday - 200) / 365 * 2 * math.pi)  # 1 in mid July, -1 in mid January
    high = 26 + 10 * season + rng.gauss(0, 3)
    low = high - 10 - rng.uniform(0, 3)
    wet = 0.18 + 0.12 * math.cos((day.timetuple().tm_yday - 130) / 365 * 4 * math.pi)  # wetter May and October
    rain = rng.expovariate(1 / 9) if rng.random() < wet else 0.0
    cloud = min(100, max(0, (70 if rain else 30) + rng.gauss(0, 20)))
    sun = max(0.0, (13 + 1.5 * season) * (1 - cloud / 110))
    code = 63 if rain > 10 else 61 if rain > 2 else 51 if rain else 3 if cloud > 70 else 2 if cloud > 40 else 0
    return dict(temp_high_c=round(high, 1), temp_low_c=round(low, 1), precipitation_mm=round(rain, 1),
                cloud_cover_pct=round(cloud), sunshine_hours=round(sun, 1), weather_code=code)


def build_history(user, days, rng):
    tz = ZoneInfo(TZ)
    today = local_today(user)
    start = today - timedelta(days=days - 1)
    tags = {t.name: t for t in user.tags}

    # Two breaks of a few days (a trip, a bad week) and two life events, placed by the length of the history.
    breaks = set()
    for _ in range(max(1, days // 120)):
        b = start + timedelta(days=rng.randrange(10, max(11, days - 10)))
        breaks.update(b + timedelta(days=i) for i in range(rng.randint(3, 6)))
    rough = start + timedelta(days=int(days * 0.45))       # a hard couple of weeks
    holiday = start + timedelta(days=int(days * 0.75))     # a happy week away

    baseline = 3.35
    entries = 0
    for i in range(days):
        day = start + timedelta(days=i)
        weather = simulate_weather(rng, day)
        db.session.add(DailyWeather(user_id=user.id, date=day, **weather,
                                    # fetched the evening after: final, so it's never fetched again
                                    fetched_at=datetime.combine(day + timedelta(days=1), time(23, 0))))
        baseline += rng.gauss(0, 0.05) - (baseline - 3.35) * 0.03  # slow drift, pulled back to normal
        if day in breaks or (day != today and rng.random() < 0.06):
            continue
        weekend = day.weekday() >= 5
        engaged = 0.92 - 0.12 * min(1, i / 120)  # keen at first, a little less over time

        # How the day goes: habits and luck, decided once for the day.
        day_tags = set()
        if rng.random() < (0.8 if weekend else 0.65):
            day_tags.add("walked the dog")
        if rng.random() < 0.3:
            day_tags.add("exercise")
        if rng.random() < 0.85:
            day_tags.add("coffee")
        if rng.random() < (0.35 if weekend else 0.12):
            day_tags.add("alcohol")
        day_tags.add("home cooked" if rng.random() < 0.6 else "fast food")
        if rng.random() < (0.45 if weekend else 0.15):
            day_tags.add("saw friends")
        if not weekend and rng.random() < 0.25:
            day_tags.add("work stress")
        sleep = rng.random()
        if sleep < 0.2 or ("alcohol" in day_tags and sleep < 0.4):
            day_tags.add("slept badly")
        elif sleep > 0.7:
            day_tags.add("slept well")

        lift = 0.0
        lift += 0.35 if weekend else 0
        lift += 0.3 * ("walked the dog" in day_tags) + 0.35 * ("exercise" in day_tags) + 0.4 * ("saw friends" in day_tags)
        lift -= 0.7 * ("slept badly" in day_tags) - 0.25 * ("slept well" in day_tags) + 0.6 * ("work stress" in day_tags)
        lift -= 0.35 * (weather["precipitation_mm"] > 5) + 0.3 * (weather["temp_high_c"] > 36)
        lift += 0.25 * (weather["sunshine_hours"] > 9 and 15 < weather["temp_high_c"] < 30)
        lift -= 0.25 * math.cos((day.timetuple().tm_yday - 15) / 365 * 2 * math.pi) * (day.month in (12, 1, 2))
        if 0 <= (day - rough).days < 12:
            lift -= 1.1
        if 0 <= (day - holiday).days < 6:
            lift += 0.9

        # Which check-ins happen: one-check-in days when busy, weekend mornings often slept through.
        slots = ["morning", "afternoon", "night"]
        if rng.random() > engaged:
            slots = [rng.choice(slots)]
        for slot in slots:
            if slot == "morning" and weekend and rng.random() < 0.4:
                continue
            if rng.random() < 0.12:
                continue
            slot_lift = {"morning": -0.15 * ("slept badly" in day_tags), "afternoon": -0.1 * ("work stress" in day_tags),
                         "night": 0.1}[slot]
            mood = min(5, max(1, round(baseline + lift + slot_lift + rng.gauss(0, 0.75))))
            # Tags are mostly added where they belong in the day.
            fits = {"morning": {"coffee", "slept well", "slept badly", "walked the dog", "exercise"},
                    "afternoon": {"work stress", "fast food", "coffee", "walked the dog", "slept badly", "slept well"},
                    "night": {"home cooked", "fast food", "alcohol", "saw friends", "exercise", "walked the dog",
                              "work stress", "slept badly"}}[slot]
            chosen = [tags[n] for n in sorted(day_tags & fits) if n in tags and rng.random() < 0.7]
            note = ""
            if rng.random() < 0.5:
                if chosen and rng.random() < 0.6:
                    note = rng.choice(NOTES[rng.choice(chosen).name])
                else:
                    note = rng.choice(MOOD_NOTES[mood])
            if day == today and slot != "morning" and datetime.now(tz).hour < SLOT_HOURS[slot][0]:
                continue  # not that time yet today
            h0, h1 = SLOT_HOURS[slot]
            local = datetime.combine(day, time(rng.randint(h0, h1 - 1), rng.randint(0, 59)), tz)
            when = local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
            entry = MoodEntry(user_id=user.id, date=day, slot=slot, mood=mood, note=note,
                              is_public=rng.random() < 0.15, created_at=when, updated_at=when)
            entry.tags = chosen
            db.session.add(entry)
            entries += 1
    return entries


def remove(email):
    user = db.session.execute(db.select(User).where(User.email == email)).scalar_one_or_none()
    if user:
        db.session.delete(user)  # its check-ins, tags, weather and sessions go with it
        db.session.flush()
    return user is not None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, choices=PRESETS, help="just one length (default: all four)")
    parser.add_argument("--seed", type=int, default=7, help="change it for a different but equally real person")
    parser.add_argument("--remove", action="store_true", help="delete the simulated people")
    args = parser.parse_args()

    app = create_app()
    if app.config["MOODBEE_ENV"] == "production" or os.environ.get("DATABASE_URL", "").strip():
        sys.exit("simulate_user.py only runs on a local test database: never in production or with DATABASE_URL set.")

    with app.app_context():
        for days in ([args.days] if args.days else PRESETS):
            email = f"sim-{days}@{DOMAIN}"
            remove(email)
            if args.remove:
                print(f"Removed {email}")
                continue
            today = datetime.now(ZoneInfo(TZ)).date()
            user = User(email=email, **HOME,
                        created_at=datetime.combine(today - timedelta(days=days - 1), time(14, 0)))
            seed_starter_tags(user)
            db.session.add(user)
            db.session.flush()
            n = build_history(user, days, random.Random(args.seed * 1000 + days))
            print(f"{email}: {n} check-ins over {days} days")
        db.session.commit()
    if not args.remove:
        print("To look: sign-in page, type one of these addresses, press 'Skip sign-in (UAT only)'.")


if __name__ == "__main__":
    main()
