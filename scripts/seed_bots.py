"""Fill a test database with simulated users ("bots") so Community and What's buzzing have something to show.

    .venv\\Scripts\\python scripts\\seed_bots.py                 (about 220 bots, 45 days)
    .venv\\Scripts\\python scripts\\seed_bots.py --days 90 --seed 3
    .venv\\Scripts\\python scripts\\seed_bots.py --remove        (delete every bot and the sample events)

Start the server once first (it updates the database). Refuses to run in production. Re-running replaces all bots and the sample events. Bots have is_bot=True and
addresses at bots.moodbee.invalid, so they can never sign in. About 60% of their check-ins are public.
Austin, Texas gets a big cluster (more than 10 bots), so the map shows a hive there.
Sample events: a Texas state election (mood splits by each bot's side), a national US holiday, and a
worldwide football final; moods around those dates shift so the trends show it.
"""
import argparse
import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from app.models import CommunityEvent, MoodEntry, User, db  # noqa: E402
from app.weather import local_today  # noqa: E402

BOT_DOMAIN = "bots.moodbee.invalid"

# (place, region, country code, country, latitude, longitude, time zone, how many bots)
CITIES = [
    ("Austin", "Texas", "US", "United States", 30.27, -97.74, "America/Chicago", 28),
    ("Houston", "Texas", "US", "United States", 29.76, -95.37, "America/Chicago", 14),
    ("Dallas", "Texas", "US", "United States", 32.78, -96.80, "America/Chicago", 12),
    ("San Antonio", "Texas", "US", "United States", 29.42, -98.49, "America/Chicago", 8),
    ("El Paso", "Texas", "US", "United States", 31.76, -106.49, "America/Denver", 4),
    ("Los Angeles", "California", "US", "United States", 34.05, -118.24, "America/Los_Angeles", 12),
    ("San Francisco", "California", "US", "United States", 37.77, -122.42, "America/Los_Angeles", 6),
    ("New York", "New York", "US", "United States", 40.71, -74.01, "America/New_York", 14),
    ("Chicago", "Illinois", "US", "United States", 41.88, -87.63, "America/Chicago", 7),
    ("Miami", "Florida", "US", "United States", 25.76, -80.19, "America/New_York", 6),
    ("Seattle", "Washington", "US", "United States", 47.61, -122.33, "America/Los_Angeles", 5),
    ("Denver", "Colorado", "US", "United States", 39.74, -104.99, "America/Denver", 4),
    ("Atlanta", "Georgia", "US", "United States", 33.75, -84.39, "America/New_York", 4),
    ("Toronto", "Ontario", "CA", "Canada", 43.65, -79.38, "America/Toronto", 7),
    ("Vancouver", "British Columbia", "CA", "Canada", 49.28, -123.12, "America/Vancouver", 4),
    ("Mexico City", "Mexico City", "MX", "Mexico", 19.43, -99.13, "America/Mexico_City", 7),
    ("São Paulo", "São Paulo", "BR", "Brazil", -23.55, -46.63, "America/Sao_Paulo", 7),
    ("London", "England", "GB", "United Kingdom", 51.51, -0.13, "Europe/London", 11),
    ("Manchester", "England", "GB", "United Kingdom", 53.48, -2.24, "Europe/London", 4),
    ("Paris", "Île-de-France", "FR", "France", 48.86, 2.35, "Europe/Paris", 6),
    ("Berlin", "Berlin", "DE", "Germany", 52.52, 13.40, "Europe/Berlin", 6),
    ("Lagos", "Lagos", "NG", "Nigeria", 6.52, 3.38, "Africa/Lagos", 5),
    ("Nairobi", "Nairobi", "KE", "Kenya", -1.29, 36.82, "Africa/Nairobi", 3),
    ("Mumbai", "Maharashtra", "IN", "India", 19.08, 72.88, "Asia/Kolkata", 8),
    ("Tokyo", "Tokyo", "JP", "Japan", 35.68, 139.69, "Asia/Tokyo", 8),
    ("Seoul", "Seoul", "KR", "South Korea", 37.57, 126.98, "Asia/Seoul", 4),
    ("Sydney", "New South Wales", "AU", "Australia", -33.87, 151.21, "Australia/Sydney", 7),
    ("Auckland", "Auckland", "NZ", "New Zealand", -36.85, 174.76, "Pacific/Auckland", 3),
]

NOTES = {
    5: ["Best day in ages!", "Sunshine and good company", "Got great news today", "Feeling on top of the world",
        "Lovely long walk, buzzing"],
    4: ["Good coffee, good mood", "Productive day at work", "Nice dinner with friends", "Walked the dog by the lake",
        "Gym session felt great", "Quiet, happy evening"],
    3: ["Pretty normal day", "Bit tired but fine", "Errands and chores", "Nothing special", "Rainy, stayed in"],
    2: ["Long day, feeling flat", "Didn't sleep well", "Traffic was awful", "Work stress again", "Missing home"],
    1: ["Really rough day", "Everything went wrong", "Frustrated and drained", "Not a good one"],
}
ELECTION_NOTES = {
    "up": ["So happy with the election result!", "My candidate won, celebrating", "Great night for Texas"],
    "down": ["Disappointed by the election", "Can't believe that result", "Rough night after the vote count"],
}


def events_for(today: date) -> list[dict]:
    return [
        {"scope": "local", "region": "Texas", "country_code": "US", "date": today - timedelta(days=12),
         "title": "Texas state election results",
         "description": "Results came in overnight. Simulated: bots on the winning side feel better, the rest worse."},
        {"scope": "country", "region": None, "country_code": "US", "date": today - timedelta(days=26),
         "title": "Long holiday weekend",
         "description": "A national day off. Simulated: moods across the country lift for a few days."},
        {"scope": "global", "region": None, "country_code": None, "date": today - timedelta(days=5),
         "title": "World football final",
         "description": "Watched around the world. Simulated: a global bump on the day, then back to normal."},
    ]


def remove_bots() -> int:
    ids = db.session.execute(db.select(User.id).where(User.is_bot.is_(True))).scalars().all()
    # Delete entries first: bulk deletes skip ORM cascades, and SQLite cascades only with foreign keys on.
    db.session.execute(db.delete(MoodEntry).where(MoodEntry.user_id.in_(ids)))
    db.session.execute(db.delete(User).where(User.is_bot.is_(True)))
    titles = [e["title"] for e in events_for(date.today())]
    db.session.execute(db.delete(CommunityEvent).where(CommunityEvent.title.in_(titles)))
    return len(ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--days", type=int, default=45)
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--remove", action="store_true", help="delete every bot and the sample events")
    args = parser.parse_args()

    app = create_app()
    if app.config["MOODBEE_ENV"] == "production":
        sys.exit("seed_bots.py never runs in production.")
    rng = random.Random(args.seed)

    with app.app_context():
        removed = remove_bots()
        if args.remove:
            db.session.commit()
            print(f"Removed {removed} bots and the sample events.")
            return

        events = events_for(date.today())
        for e in events:
            db.session.add(CommunityEvent(**e))
        election, holiday, final = (e["date"] for e in events)

        bots = 0
        entries = 0
        for place, region, code, country, lat, lon, tz, count in CITIES:
            for _ in range(count):
                bots += 1
                user = User(
                    email=f"bot-{bots:04d}@{BOT_DOMAIN}", is_bot=True, timezone=tz,
                    # Spread around the city, still rounded to 2 decimals like real users.
                    latitude=round(lat + rng.uniform(-0.25, 0.25), 2),
                    longitude=round(lon + rng.uniform(-0.25, 0.25), 2),
                    place_name=f"{place}, {region}, {country}", region=region, country_code=code,
                    country_name=country,
                )
                db.session.add(user)
                db.session.flush()

                temper = rng.uniform(2.6, 3.9)           # how this bot usually feels
                sharer = rng.random() < 0.8               # most bots share; 20% keep everything private
                side = "up" if rng.random() < 0.55 else "down"  # Texas election side
                today = local_today(user)
                start = today - timedelta(days=args.days - 1)
                for i in range(args.days):
                    day = start + timedelta(days=i)
                    if rng.random() < 0.15:
                        continue  # forgot a day
                    shift = 0.3 * (day.weekday() >= 5)
                    if region == "Texas" and 0 <= (day - election).days <= 6:
                        shift += (1.3 if side == "up" else -1.3) * (1 - (day - election).days / 8)
                    if code == "US" and 0 <= (day - holiday).days <= 3:
                        shift += 0.7
                    if day == final:
                        shift += 0.8
                    for slot in ("morning", "afternoon", "night"):
                        if rng.random() < 0.35:
                            continue
                        mood = min(5, max(1, round(temper + shift + rng.gauss(0, 0.7))))
                        note = ""
                        if rng.random() < 0.6:
                            if region == "Texas" and 0 <= (day - election).days <= 2 and rng.random() < 0.6:
                                note = rng.choice(ELECTION_NOTES[side])
                            elif day == final and rng.random() < 0.4:
                                note = "Watched the final with everyone!"
                            else:
                                note = rng.choice(NOTES[mood])
                        db.session.add(MoodEntry(user_id=user.id, date=day, slot=slot, mood=mood, note=note,
                                                 is_public=sharer and rng.random() < 0.75))
                        entries += 1
        db.session.commit()
        print(f"Removed {removed} old bots. Added {bots} bots with {entries} check-ins and {len(events)} events.")


if __name__ == "__main__":
    main()
