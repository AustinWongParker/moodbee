"""Fill a test account with about 60 days of realistic check-ins, tags and notes, to try Insights.

    .venv\\Scripts\\python scripts\\seed_demo.py you@example.com            (60 days)
    .venv\\Scripts\\python scripts\\seed_demo.py you@example.com --days 120

Refuses to run in production or with DATABASE_URL set. Replaces that account's check-ins in the period; creates the account if needed.
Weather isn't invented: Insights loads the real weather once the account has an area set in Settings.
"""
import argparse
import os
import random
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from app.models import MoodEntry, Tag, User, db, seed_starter_tags  # noqa: E402
from app.weather import local_today  # noqa: E402

NOTES = {
    "walked the dog": ["Long walk with the dog by the river", "Dog walk in the park, lovely and calm",
                       "Took the dog out early, fresh air helped"],
    "exercise": ["Went for a run", "Gym session, felt strong", "Yoga class after work"],
    "coffee": ["Nice coffee to start", "Coffee with breakfast"],
    "alcohol": ["Few drinks at the pub", "Wine with dinner"],
    "fast food": ["Grabbed a burger, too tired to cook", "Takeaway pizza again"],
    "home cooked": ["Cooked a proper dinner", "Made soup from scratch"],
    "slept well": ["Slept really well", "Good night's sleep"],
    "slept badly": ["Barely slept, tired all day", "Woke up at 4 and couldn't sleep again"],
    "saw friends": ["Dinner with friends, lots of laughing", "Caught up with Sam over lunch"],
    "work stress": ["Deadline stress at work", "Back to back meetings, stressful", "Work was hectic and draining"],
}
PLAIN = ["Quiet one", "Nothing much happened", "Reading on the sofa", "Bit tired", "Rainy and grey outside",
         "Lovely sunshine today", "Chores and errands"]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email")
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    app = create_app()
    if app.config["MOODBEE_ENV"] == "production" or os.environ.get("DATABASE_URL", "").strip():
        sys.exit("seed_demo.py only runs on a local test database: never in production or with DATABASE_URL set.")
    rng = random.Random(args.seed)

    with app.app_context():
        email = args.email.strip().lower()
        user = db.session.execute(db.select(User).where(User.email == email)).scalar_one_or_none()
        if user is None:
            user = User(email=email)
            seed_starter_tags(user)
            db.session.add(user)
            db.session.flush()
        tags = {t.name: t for t in user.tags}
        for name, _ in NOTES.items():
            if name not in tags:
                tags[name] = Tag(user_id=user.id, name=name, category="other")
                db.session.add(tags[name])
        today = local_today(user)
        start = today - timedelta(days=args.days - 1)
        db.session.execute(db.delete(MoodEntry).where(
            MoodEntry.user_id == user.id, MoodEntry.date >= start, MoodEntry.date <= today))

        base = 3.2
        added = 0
        for i in range(args.days):
            day = start + timedelta(days=i)
            weekend = day.weekday() >= 5
            if rng.random() < 0.08:
                continue  # a forgotten day now and then
            base = min(4.0, max(2.4, base + rng.uniform(-0.25, 0.25)))
            today_tags = set()
            if rng.random() < (0.75 if weekend else 0.55):
                today_tags.add("walked the dog")
            if rng.random() < 0.3:
                today_tags.add("exercise")
            if not weekend and rng.random() < 0.45:
                today_tags.add("work stress")
            if rng.random() < (0.5 if weekend else 0.15):
                today_tags.add("saw friends")
            if rng.random() < (0.45 if weekend else 0.15):
                today_tags.add("alcohol")
            today_tags.add("home cooked" if rng.random() < 0.6 else "fast food")
            if rng.random() < 0.7:
                today_tags.add("coffee")
            slept_badly = rng.random() < 0.2
            today_tags.add("slept badly" if slept_badly else "slept well")

            lift = (0.7 * ("walked the dog" in today_tags) + 0.5 * ("exercise" in today_tags)
                    + 0.5 * ("saw friends" in today_tags) + 0.2 * ("home cooked" in today_tags)
                    - 0.7 * ("work stress" in today_tags) - 0.9 * slept_badly
                    - 0.3 * ("fast food" in today_tags) + 0.3 * weekend)
            slot_tags = {
                "morning": {"coffee", "slept well", "slept badly", "walked the dog"} & today_tags,
                "afternoon": {"exercise", "work stress", "saw friends"} & today_tags,
                "night": {"alcohol", "fast food", "home cooked"} & today_tags,
            }
            slot_shift = {"morning": -0.2, "afternoon": 0.0, "night": 0.2}
            for slot in ("morning", "afternoon", "night"):
                if rng.random() < 0.12:
                    continue  # skipped check-in
                mood = round(base + lift + slot_shift[slot] + rng.gauss(0, 0.55))
                mood = min(5, max(1, mood))
                picks = list(slot_tags[slot])
                note = ""
                if rng.random() < 0.65:
                    if picks:
                        note = rng.choice(NOTES[rng.choice(sorted(picks))])
                    else:
                        note = rng.choice(PLAIN)
                entry = MoodEntry(user_id=user.id, date=day, slot=slot, mood=mood, note=note)
                entry.tags = [tags[n] for n in sorted(picks)]
                db.session.add(entry)
                added += 1
        db.session.commit()
        print(f"Added {added} check-ins for {email} from {start} to {today}.")


if __name__ == "__main__":
    main()
