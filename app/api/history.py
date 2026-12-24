"""History Fun Fact: three light "on this day" facts for the user's local date, for the dashboard card.

GET /api/history/today   {"date": "2026-12-23", "label": "December 23", "facts": [{"year", "text"}, x3],
                          "source": {...}}

The facts come from app/content/history_facts.json (built once by scripts/build_history_facts.py from Wikipedia,
CC BY-SA 4.0). Nothing is fetched at request time, so no visitor data leaves moodbee.
"""
import json
import random
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, jsonify

from .. import weather
from ..auth import current_user, login_required

bp = Blueprint("history", __name__, url_prefix="/api/history")

DATA_FILE = Path(__file__).resolve().parent.parent / "content" / "history_facts.json"
PICK = 3
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
LICENSE = {"name": "CC BY-SA 4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/"}


@lru_cache(maxsize=1)
def all_facts() -> dict:
    """{"MM-DD": [{"year": int, "text": str}, ...]}, read once per process."""
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))["facts"]


def pick(day, rng=random) -> dict:
    """Three different facts for `day`'s month and day (any year), oldest first."""
    pool = all_facts().get(f"{day.month:02d}-{day.day:02d}", [])
    chosen = sorted(rng.sample(pool, min(PICK, len(pool))), key=lambda f: f["year"])
    label = f"{MONTHS[day.month - 1]} {day.day}"
    return {
        "date": day.isoformat(),
        "label": label,
        "facts": [{"year": f["year"], "text": f["text"]} for f in chosen],
        "source": {"name": "Wikipedia", "url": f"https://en.wikipedia.org/wiki/{label.replace(' ', '_')}",
                   "license": LICENSE},
    }


@bp.get("/today")
@login_required
def today():
    return jsonify(pick(weather.local_today(current_user())))
