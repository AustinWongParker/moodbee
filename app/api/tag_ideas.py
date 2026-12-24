"""Tag ideas, for someone who isn't sure what to tag: tags other bees use a lot, then a list of common ones.

GET /api/tag-ideas   {"ideas": [{"name", "category", "popular"}], "min_users": 5}

- Popular: a tag name (case ignored) that at least MIN_USERS different real users have, so no one's own
  wording is ever shown back to others. Simulated users (scripts/seed_bots.py) don't count. Only plain short
  names qualify (letters, spaces and a little punctuation): no digits, emails or links.
- Then IDEA_POOL below, in a new random order each time.
- Never a tag the user already has (archived ones may come back: POST /api/tags restores them).
"""
import random
import re

from flask import Blueprint, jsonify, request
from sqlalchemy import func

from ..auth import current_user, login_required
from ..extensions import limiter
from ..models import TAG_CATEGORIES, Tag, User, db

bp = Blueprint("tag_ideas", __name__, url_prefix="/api/tag-ideas")

MIN_USERS = 5        # a name needs this many different users before it's suggested to anyone else
MAX_POPULAR = 15
PLAIN_NAME = re.compile(r"^[a-z][a-z '&-]{1,28}[a-z]$")

IDEA_POOL = {
    "activity": ("went for a walk", "went for a run", "yoga", "gym", "went swimming", "cycled", "stretched",
                 "gardening", "cleaned the house", "got outside", "read a book", "played games", "watched a film",
                 "made music", "drew or painted", "meditated", "journaled", "studied", "worked from home",
                 "long commute", "travelled", "did chores", "went hiking", "danced"),
    "food": ("ate breakfast", "skipped a meal", "ate healthy", "sweets", "tea", "drank lots of water",
             "cooked something new", "ate out", "takeaway", "snacked a lot", "no caffeine", "fruit and veg"),
    "social": ("family time", "called a friend", "date night", "alone time", "met someone new", "party",
               "helped someone", "argument", "felt lonely", "video call", "played with the kids",
               "pet cuddles"),
    "sleep": ("napped", "stayed up late", "early night", "woke up early", "bad dreams", "slept in",
              "restless night"),
    "other": ("sunshine", "rainy day", "headache", "felt unwell", "deadline", "day off", "good news",
              "money worries", "lots of screen time", "social media", "therapy", "took medication",
              "reached a goal", "creative day", "busy day", "quiet day", "time in nature"),
}


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


def popular_tags(exclude: set[str]) -> list[dict]:
    """Names at least MIN_USERS real users have, most-used first, with the category most of them chose."""
    name = func.lower(Tag.name)
    rows = db.session.execute(
        db.select(name, Tag.category, func.count(func.distinct(Tag.user_id)))
        .join(User, User.id == Tag.user_id)
        .where(User.is_bot.is_(False))
        .group_by(name, Tag.category)
    ).all()
    users, best = {}, {}
    for n, category, count in rows:
        users[n] = users.get(n, 0) + count  # one user has a name once, so this counts users
        if count > best.get(n, ("", 0))[1]:
            best[n] = (category, count)
    out = [{"name": n, "category": best[n][0], "popular": True}
           for n, total in users.items()
           if total >= MIN_USERS and n not in exclude and PLAIN_NAME.match(n) and best[n][0] in TAG_CATEGORIES]
    out.sort(key=lambda t: (-users[t["name"]], t["name"]))
    return out[:MAX_POPULAR]


def tag_ideas(user: User, rng=random) -> list[dict]:
    have = {name.lower() for name in db.session.execute(
        db.select(Tag.name).where(Tag.user_id == user.id, Tag.archived.is_(False))).scalars()}
    ideas = popular_tags(have)
    taken = have | {t["name"] for t in ideas}
    pool = [{"name": n, "category": c, "popular": False}
            for c, names in IDEA_POOL.items() for n in names if n not in taken]
    rng.shuffle(pool)
    return ideas + pool


@bp.get("")
@login_required
@limiter.limit("30 per minute", key_func=_user_key)
def ideas():
    return jsonify(ideas=tag_ideas(current_user()), min_users=MIN_USERS)
