"""Fill a test database with simulated users ("bots") so Community and What's buzzing have something to show.

    .venv\\Scripts\\python scripts\\seed_bots.py                 (about 850 bots in 121 cities on every inhabited continent, 45 days)
    .venv\\Scripts\\python scripts\\seed_bots.py --days 90 --seed 3
    .venv\\Scripts\\python scripts\\seed_bots.py --remove        (delete every bot and the sample events)

Start the server once first (it updates the database). Refuses to run in production or with DATABASE_URL set. Re-running replaces all bots and the sample events. Bots have is_bot=True and
addresses at bots.moodbee.invalid, so they can never sign in. About 60% of their check-ins are public.
Austin, Texas gets the biggest cluster, and about 20 big cities worldwide get more than 10 bots, so the map
shows hives around the world.
Sample events: a Texas state election (mood splits by each bot's side), a national US holiday, and a
worldwide football final; moods around those dates shift so the trends show it.
"""
import argparse
import os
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
    # --- United States (Texas gets the most: the local election, and Austin's hive) ---
    ("Austin", "Texas", "US", "United States", 30.27, -97.74, "America/Chicago", 28),
    ("Houston", "Texas", "US", "United States", 29.76, -95.37, "America/Chicago", 22),
    ("Dallas", "Texas", "US", "United States", 32.78, -96.80, "America/Chicago", 19),
    ("San Antonio", "Texas", "US", "United States", 29.42, -98.49, "America/Chicago", 8),
    ("El Paso", "Texas", "US", "United States", 31.76, -106.49, "America/Denver", 4),
    ("Round Rock", "Texas", "US", "United States", 30.51, -97.68, "America/Chicago", 4),
    ("San Marcos", "Texas", "US", "United States", 29.88, -97.94, "America/Chicago", 3),
    ("Lubbock", "Texas", "US", "United States", 33.58, -101.86, "America/Chicago", 3),
    ("Corpus Christi", "Texas", "US", "United States", 27.80, -97.40, "America/Chicago", 3),
    ("Los Angeles", "California", "US", "United States", 34.05, -118.24, "America/Los_Angeles", 19),
    ("San Francisco", "California", "US", "United States", 37.77, -122.42, "America/Los_Angeles", 6),
    ("San Diego", "California", "US", "United States", 32.72, -117.16, "America/Los_Angeles", 5),
    ("Sacramento", "California", "US", "United States", 38.58, -121.49, "America/Los_Angeles", 3),
    ("New York", "New York", "US", "United States", 40.71, -74.01, "America/New_York", 22),
    ("Buffalo", "New York", "US", "United States", 42.89, -78.88, "America/New_York", 3),
    ("Chicago", "Illinois", "US", "United States", 41.88, -87.63, "America/Chicago", 7),
    ("Miami", "Florida", "US", "United States", 25.76, -80.19, "America/New_York", 6),
    ("Orlando", "Florida", "US", "United States", 28.54, -81.38, "America/New_York", 4),
    ("Tampa", "Florida", "US", "United States", 27.95, -82.46, "America/New_York", 3),
    ("Seattle", "Washington", "US", "United States", 47.61, -122.33, "America/Los_Angeles", 5),
    ("Portland", "Oregon", "US", "United States", 45.52, -122.68, "America/Los_Angeles", 4),
    ("Denver", "Colorado", "US", "United States", 39.74, -104.99, "America/Denver", 4),
    ("Atlanta", "Georgia", "US", "United States", 33.75, -84.39, "America/New_York", 4),
    ("Phoenix", "Arizona", "US", "United States", 33.45, -112.07, "America/Phoenix", 5),
    ("Las Vegas", "Nevada", "US", "United States", 36.17, -115.14, "America/Los_Angeles", 3),
    ("Salt Lake City", "Utah", "US", "United States", 40.76, -111.89, "America/Denver", 3),
    ("Minneapolis", "Minnesota", "US", "United States", 44.98, -93.27, "America/Chicago", 3),
    ("Kansas City", "Missouri", "US", "United States", 39.10, -94.58, "America/Chicago", 3),
    ("Nashville", "Tennessee", "US", "United States", 36.16, -86.78, "America/Chicago", 4),
    ("New Orleans", "Louisiana", "US", "United States", 29.95, -90.07, "America/Chicago", 3),
    ("Boston", "Massachusetts", "US", "United States", 42.36, -71.06, "America/New_York", 5),
    ("Philadelphia", "Pennsylvania", "US", "United States", 39.95, -75.17, "America/New_York", 4),
    ("Washington", "District of Columbia", "US", "United States", 38.91, -77.04, "America/New_York", 4),
    ("Detroit", "Michigan", "US", "United States", 42.33, -83.05, "America/Detroit", 3),
    ("Charlotte", "North Carolina", "US", "United States", 35.23, -80.84, "America/New_York", 3),
    ("Anchorage", "Alaska", "US", "United States", 61.22, -149.90, "America/Anchorage", 2),
    ("Honolulu", "Hawaii", "US", "United States", 21.31, -157.86, "Pacific/Honolulu", 3),
    # --- Canada and Latin America ---
    ("Toronto", "Ontario", "CA", "Canada", 43.65, -79.38, "America/Toronto", 9),
    ("Montreal", "Québec", "CA", "Canada", 45.50, -73.57, "America/Toronto", 5),
    ("Vancouver", "British Columbia", "CA", "Canada", 49.28, -123.12, "America/Vancouver", 5),
    ("Calgary", "Alberta", "CA", "Canada", 51.05, -114.07, "America/Edmonton", 3),
    ("Mexico City", "Mexico City", "MX", "Mexico", 19.43, -99.13, "America/Mexico_City", 19),
    ("Guadalajara", "Jalisco", "MX", "Mexico", 20.67, -103.35, "America/Mexico_City", 4),
    ("Monterrey", "Nuevo León", "MX", "Mexico", 25.69, -100.32, "America/Monterrey", 4),
    ("Havana", "La Habana", "CU", "Cuba", 23.11, -82.37, "America/Havana", 3),
    ("Bogotá", "Bogotá", "CO", "Colombia", 4.71, -74.07, "America/Bogota", 6),
    ("Lima", "Lima", "PE", "Peru", -12.05, -77.04, "America/Lima", 5),
    ("Santiago", "Santiago Metropolitan", "CL", "Chile", -33.45, -70.67, "America/Santiago", 5),
    ("Buenos Aires", "Buenos Aires", "AR", "Argentina", -34.60, -58.38, "America/Argentina/Buenos_Aires", 19),
    ("São Paulo", "São Paulo", "BR", "Brazil", -23.55, -46.63, "America/Sao_Paulo", 21),
    ("Rio de Janeiro", "Rio de Janeiro", "BR", "Brazil", -22.91, -43.17, "America/Sao_Paulo", 7),
    ("Brasília", "Distrito Federal", "BR", "Brazil", -15.79, -47.88, "America/Sao_Paulo", 3),
    ("Salvador", "Bahia", "BR", "Brazil", -12.97, -38.50, "America/Bahia", 3),
    # --- Europe ---
    ("London", "England", "GB", "United Kingdom", 51.51, -0.13, "Europe/London", 22),
    ("Manchester", "England", "GB", "United Kingdom", 53.48, -2.24, "Europe/London", 4),
    ("Edinburgh", "Scotland", "GB", "United Kingdom", 55.95, -3.19, "Europe/London", 3),
    ("Dublin", "Dublin", "IE", "Ireland", 53.35, -6.26, "Europe/Dublin", 4),
    ("Paris", "Île-de-France", "FR", "France", 48.86, 2.35, "Europe/Paris", 19),
    ("Lyon", "Auvergne-Rhône-Alpes", "FR", "France", 45.76, 4.84, "Europe/Paris", 3),
    ("Madrid", "Madrid", "ES", "Spain", 40.42, -3.70, "Europe/Madrid", 7),
    ("Barcelona", "Catalonia", "ES", "Spain", 41.39, 2.17, "Europe/Madrid", 6),
    ("Lisbon", "Lisbon", "PT", "Portugal", 38.72, -9.14, "Europe/Lisbon", 4),
    ("Rome", "Lazio", "IT", "Italy", 41.90, 12.50, "Europe/Rome", 6),
    ("Milan", "Lombardy", "IT", "Italy", 45.46, 9.19, "Europe/Rome", 4),
    ("Berlin", "Berlin", "DE", "Germany", 52.52, 13.40, "Europe/Berlin", 19),
    ("Munich", "Bavaria", "DE", "Germany", 48.14, 11.58, "Europe/Berlin", 4),
    ("Amsterdam", "North Holland", "NL", "Netherlands", 52.37, 4.90, "Europe/Amsterdam", 6),
    ("Brussels", "Brussels", "BE", "Belgium", 50.85, 4.35, "Europe/Brussels", 3),
    ("Zurich", "Zurich", "CH", "Switzerland", 47.38, 8.54, "Europe/Zurich", 3),
    ("Vienna", "Vienna", "AT", "Austria", 48.21, 16.37, "Europe/Vienna", 4),
    ("Copenhagen", "Capital Region", "DK", "Denmark", 55.68, 12.57, "Europe/Copenhagen", 3),
    ("Stockholm", "Stockholm", "SE", "Sweden", 59.33, 18.07, "Europe/Stockholm", 4),
    ("Oslo", "Oslo", "NO", "Norway", 59.91, 10.75, "Europe/Oslo", 3),
    ("Helsinki", "Uusimaa", "FI", "Finland", 60.17, 24.94, "Europe/Helsinki", 3),
    ("Warsaw", "Masovia", "PL", "Poland", 52.23, 21.01, "Europe/Warsaw", 5),
    ("Prague", "Prague", "CZ", "Czechia", 50.08, 14.44, "Europe/Prague", 3),
    ("Budapest", "Budapest", "HU", "Hungary", 47.50, 19.04, "Europe/Budapest", 3),
    ("Athens", "Attica", "GR", "Greece", 37.98, 23.73, "Europe/Athens", 4),
    ("Istanbul", "Istanbul", "TR", "Turkey", 41.01, 28.98, "Europe/Istanbul", 18),
    ("Kyiv", "Kyiv", "UA", "Ukraine", 50.45, 30.52, "Europe/Kyiv", 3),
    # --- Africa and the Middle East ---
    ("Lagos", "Lagos", "NG", "Nigeria", 6.52, 3.38, "Africa/Lagos", 19),
    ("Abuja", "Federal Capital Territory", "NG", "Nigeria", 9.08, 7.40, "Africa/Lagos", 3),
    ("Accra", "Greater Accra", "GH", "Ghana", 5.60, -0.19, "Africa/Accra", 4),
    ("Dakar", "Dakar", "SN", "Senegal", 14.72, -17.47, "Africa/Dakar", 3),
    ("Cairo", "Cairo", "EG", "Egypt", 30.04, 31.24, "Africa/Cairo", 18),
    ("Casablanca", "Casablanca-Settat", "MA", "Morocco", 33.57, -7.59, "Africa/Casablanca", 4),
    ("Nairobi", "Nairobi", "KE", "Kenya", -1.29, 36.82, "Africa/Nairobi", 6),
    ("Addis Ababa", "Addis Ababa", "ET", "Ethiopia", 9.03, 38.74, "Africa/Addis_Ababa", 4),
    ("Kinshasa", "Kinshasa", "CD", "DR Congo", -4.44, 15.27, "Africa/Kinshasa", 3),
    ("Johannesburg", "Gauteng", "ZA", "South Africa", -26.20, 28.05, "Africa/Johannesburg", 7),
    ("Cape Town", "Western Cape", "ZA", "South Africa", -33.92, 18.42, "Africa/Johannesburg", 5),
    ("Dubai", "Dubai", "AE", "United Arab Emirates", 25.20, 55.27, "Asia/Dubai", 6),
    ("Riyadh", "Riyadh", "SA", "Saudi Arabia", 24.71, 46.68, "Asia/Riyadh", 4),
    ("Tel Aviv", "Tel Aviv", "IL", "Israel", 32.09, 34.78, "Asia/Jerusalem", 3),
    # --- Asia ---
    ("Mumbai", "Maharashtra", "IN", "India", 19.08, 72.88, "Asia/Kolkata", 21),
    ("Delhi", "Delhi", "IN", "India", 28.61, 77.21, "Asia/Kolkata", 18),
    ("Bengaluru", "Karnataka", "IN", "India", 12.97, 77.59, "Asia/Kolkata", 7),
    ("Chennai", "Tamil Nadu", "IN", "India", 13.08, 80.27, "Asia/Kolkata", 4),
    ("Kolkata", "West Bengal", "IN", "India", 22.57, 88.36, "Asia/Kolkata", 4),
    ("Karachi", "Sindh", "PK", "Pakistan", 24.86, 67.01, "Asia/Karachi", 5),
    ("Dhaka", "Dhaka", "BD", "Bangladesh", 23.81, 90.41, "Asia/Dhaka", 5),
    ("Bangkok", "Bangkok", "TH", "Thailand", 13.76, 100.50, "Asia/Bangkok", 7),
    ("Singapore", "Singapore", "SG", "Singapore", 1.35, 103.82, "Asia/Singapore", 6),
    ("Kuala Lumpur", "Kuala Lumpur", "MY", "Malaysia", 3.14, 101.69, "Asia/Kuala_Lumpur", 4),
    ("Jakarta", "Jakarta", "ID", "Indonesia", -6.21, 106.85, "Asia/Jakarta", 18),
    ("Manila", "Metro Manila", "PH", "Philippines", 14.60, 120.98, "Asia/Manila", 7),
    ("Ho Chi Minh City", "Ho Chi Minh City", "VN", "Vietnam", 10.82, 106.63, "Asia/Ho_Chi_Minh", 5),
    ("Hong Kong", "Hong Kong", "HK", "Hong Kong", 22.32, 114.17, "Asia/Hong_Kong", 5),
    ("Shanghai", "Shanghai", "CN", "China", 31.23, 121.47, "Asia/Shanghai", 7),
    ("Beijing", "Beijing", "CN", "China", 39.90, 116.41, "Asia/Shanghai", 5),
    ("Taipei", "Taipei", "TW", "Taiwan", 25.03, 121.57, "Asia/Taipei", 4),
    ("Seoul", "Seoul", "KR", "South Korea", 37.57, 126.98, "Asia/Seoul", 18),
    ("Busan", "Busan", "KR", "South Korea", 35.18, 129.08, "Asia/Seoul", 3),
    ("Tokyo", "Tokyo", "JP", "Japan", 35.68, 139.69, "Asia/Tokyo", 22),
    ("Osaka", "Osaka", "JP", "Japan", 34.69, 135.50, "Asia/Tokyo", 5),
    # --- Oceania ---
    ("Sydney", "New South Wales", "AU", "Australia", -33.87, 151.21, "Australia/Sydney", 19),
    ("Melbourne", "Victoria", "AU", "Australia", -37.81, 144.96, "Australia/Melbourne", 8),
    ("Brisbane", "Queensland", "AU", "Australia", -27.47, 153.03, "Australia/Brisbane", 4),
    ("Perth", "Western Australia", "AU", "Australia", -31.95, 115.86, "Australia/Perth", 4),
    ("Auckland", "Auckland", "NZ", "New Zealand", -36.85, 174.76, "Pacific/Auckland", 5),
    ("Wellington", "Wellington", "NZ", "New Zealand", -41.29, 174.78, "Pacific/Auckland", 2),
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
    if app.config["MOODBEE_ENV"] == "production" or os.environ.get("DATABASE_URL", "").strip():
        sys.exit("seed_bots.py only runs on a local test database: never in production or with DATABASE_URL set.")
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
