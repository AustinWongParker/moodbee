"""Time Community and What's buzzing on a test database full of bots (scripts/seed_bots.py first).

    .venv\\Scripts\\python scripts\\measure_community.py
    .venv\\Scripts\\python scripts\\measure_community.py --repeat 5

Signs in as a throwaway viewer in Austin (a bearer token made here, removed at the end), calls each endpoint
the way the page does, and prints the time, peak Python memory and response size of the first (uncached)
call and of a repeat call (cached, if a cache is in place). Refuses to run in production.
"""
import argparse
import secrets
import sys
import time
import tracemalloc
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app  # noqa: E402
from app.auth import hash_token  # noqa: E402
from app.models import AuthToken, User, db, utcnow  # noqa: E402

VIEWER = "measure@measure.invalid"
CALLS = [
    "/api/community?days=7", "/api/community?days=30", "/api/community?days=90",
    "/api/buzzing?scope=global&hours=24", "/api/buzzing?scope=global&hours=168",
    "/api/buzzing?scope=country&hours=168", "/api/buzzing?scope=local&hours=168",
]


def clear_caches(app):
    try:
        from app import cache
    except ImportError:  # before app/cache.py existed
        return
    with app.app_context():
        cache.clear_all()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repeat", type=int, default=3, help="cached calls to average")
    args = parser.parse_args()

    app = create_app({"RATELIMIT_ENABLED": False})
    if app.config["MOODBEE_ENV"] == "production":
        sys.exit("Not in production.")
    raw = secrets.token_urlsafe(32)
    with app.app_context():
        user = db.session.execute(db.select(User).where(User.email == VIEWER)).scalar_one_or_none()
        if user is None:
            user = User(email=VIEWER, timezone="America/Chicago", latitude=30.27, longitude=-97.74,
                        place_name="Austin, Texas, United States", region="Texas", country_code="US",
                        country_name="United States")
            db.session.add(user)
            db.session.flush()
        db.session.add(AuthToken(user_id=user.id, token_hash=hash_token(raw), kind="bearer",
                                 expires_at=utcnow() + timedelta(hours=1)))
        db.session.commit()
        user_id = user.id

    client = app.test_client()
    headers = {"Authorization": f"Bearer {raw}", "X-Moodbee-Client": "app"}
    print(f"{'call':42} {'first s':>8} {'peak MB':>8} {'kB':>6} {'repeat s':>9}")
    try:
        for path in CALLS:
            clear_caches(app)
            t0 = time.perf_counter()
            r = client.get(path, headers=headers)
            first = time.perf_counter() - t0
            assert r.status_code == 200, (path, r.status_code, r.get_data(as_text=True)[:200])
            t0 = time.perf_counter()
            for _ in range(args.repeat):
                client.get(path, headers=headers)
            again = (time.perf_counter() - t0) / args.repeat
            clear_caches(app)  # memory of an uncached call, measured apart because tracing slows it down
            tracemalloc.start()
            client.get(path, headers=headers)
            peak = tracemalloc.get_traced_memory()[1] / 1e6
            tracemalloc.stop()
            print(f"{path:42} {first:8.3f} {peak:8.1f} {len(r.data) / 1000:6.0f} {again:9.4f}")
    finally:
        with app.app_context():
            db.session.execute(db.delete(AuthToken).where(AuthToken.user_id == user_id))
            db.session.execute(db.delete(User).where(User.id == user_id))
            db.session.commit()


if __name__ == "__main__":
    main()
