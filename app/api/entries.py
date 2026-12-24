"""Mood entries: one per user, date and slot (morning | afternoon | night).

GET    /api/entries?from=YYYY-MM-DD&to=YYYY-MM-DD   entries in that range (both ends included, at most 400 days)
POST   /api/entries     {date, slot, mood, note?, tag_ids?, is_public?}  saves the entry for that date + slot
                        (creates or replaces; is_public left out keeps the saved value, false for a new entry)
GET    /api/entries/<id>
PATCH  /api/entries/<id>  {mood?, note?, tag_ids?, is_public?}
DELETE /api/entries/<id>

Rules: mood 1-5, note up to 2000 characters, dates not in the future by the user's own time zone and at most
BACKFILL_DAYS back, tag ids must be the user's own (archived tags only if the entry already has them).
is_public must be true or false. Another user's ids give 404. Responses also carry `today`, the user's local date;
the list also carries `last_is_public`, the choice on the user's most recently saved check-in (false if none).
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request
from sqlalchemy.exc import IntegrityError

from ..auth import current_user, login_required
from ..extensions import limiter
from ..models import MOODS, NOTE_MAX, SLOTS, MoodEntry, Tag, db, utcnow

bp = Blueprint("entries", __name__, url_prefix="/api/entries")

MAX_RANGE_DAYS = 400   # per GET request
BACKFILL_DAYS = 365    # how far back an entry can be logged or changed
MAX_TAGS_PER_ENTRY = 20


class Invalid(ValueError):
    pass


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


def local_today(user) -> date:
    """Today's date where the user is."""
    try:
        tz = ZoneInfo(user.timezone or "UTC")
    except Exception:
        tz = ZoneInfo("UTC")
    return datetime.now(tz).date()


def parse_date(value, what="date") -> date:
    if not isinstance(value, str) or len(value) != 10:
        raise Invalid(f"{what} must look like 2026-12-31.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise Invalid(f"{what} must look like 2026-12-31.") from None


def check_loggable(day: date, user) -> None:
    today = local_today(user)
    if day > today:
        raise Invalid("That date is in the future.")
    if day < today - timedelta(days=BACKFILL_DAYS):
        raise Invalid(f"You can log up to {BACKFILL_DAYS} days back.")


def parse_mood(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value not in MOODS:
        raise Invalid("mood must be a whole number from 1 to 5.")
    return value


def parse_note(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise Invalid("note must be text.")
    note = value.strip()
    if len(note) > NOTE_MAX:
        raise Invalid(f"A note can be up to {NOTE_MAX} characters.")
    return note


def parse_public(value) -> bool:
    if not isinstance(value, bool):
        raise Invalid("is_public must be true or false.")
    return value


def parse_tags(value, user, entry: MoodEntry | None) -> list[Tag]:
    if value is None:
        return []
    if not isinstance(value, list) or any(isinstance(i, bool) or not isinstance(i, int) for i in value):
        raise Invalid("tag_ids must be a list of tag ids.")
    ids = list(dict.fromkeys(value))
    if len(ids) > MAX_TAGS_PER_ENTRY:
        raise Invalid(f"An entry can have up to {MAX_TAGS_PER_ENTRY} tags.")
    if not ids:
        return []
    tags = db.session.execute(db.select(Tag).where(Tag.user_id == user.id, Tag.id.in_(ids))).scalars().all()
    if len(tags) != len(ids):
        raise Invalid("One of those tags doesn't exist.")
    already = {t.id for t in entry.tags} if entry is not None else set()
    if any(t.archived and t.id not in already for t in tags):
        raise Invalid("One of those tags is archived. Restore it first.")
    by_id = {t.id: t for t in tags}
    return [by_id[i] for i in ids]


def entry_json(entry: MoodEntry) -> dict:
    return {
        "id": entry.id,
        "date": entry.date.isoformat(),
        "slot": entry.slot,
        "mood": entry.mood,
        "note": entry.note,
        "tags": [t.to_dict() for t in sorted(entry.tags, key=lambda t: (t.category, t.name.lower()))],
        "is_public": entry.is_public,
        "updated_at": entry.updated_at.isoformat() + "Z",
    }


def own_entry(entry_id: int) -> MoodEntry | None:
    return db.session.execute(
        db.select(MoodEntry).where(MoodEntry.id == entry_id, MoodEntry.user_id == current_user().id)
    ).scalar_one_or_none()


def _json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise Invalid("Send a JSON object.")
    return data


@bp.errorhandler(Invalid)
def invalid(err):
    db.session.rollback()
    return jsonify(error=str(err)), 400


@bp.get("")
@login_required
def list_entries():
    user = current_user()
    today = local_today(user)
    end = parse_date(request.args["to"], "to") if request.args.get("to") else today
    start = parse_date(request.args["from"], "from") if request.args.get("from") else end - timedelta(days=30)
    if start > end:
        raise Invalid("from must be on or before to.")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise Invalid(f"Ask for at most {MAX_RANGE_DAYS} days at a time.")
    entries = db.session.execute(
        db.select(MoodEntry)
        .where(MoodEntry.user_id == user.id, MoodEntry.date >= start, MoodEntry.date <= end)
        .order_by(MoodEntry.date, MoodEntry.slot)
    ).scalars().all()
    order = {s: i for i, s in enumerate(SLOTS)}
    entries.sort(key=lambda e: (e.date, order[e.slot]))
    last = db.session.execute(
        db.select(MoodEntry.is_public).where(MoodEntry.user_id == user.id)
        .order_by(MoodEntry.updated_at.desc(), MoodEntry.id.desc()).limit(1)
    ).scalar_one_or_none()
    return jsonify(
        entries=[entry_json(e) for e in entries],
        today=today.isoformat(),
        last_is_public=bool(last),
        earliest=(today - timedelta(days=BACKFILL_DAYS)).isoformat(),
    )


@bp.post("")
@login_required
@limiter.limit("120 per minute", key_func=_user_key)
def save_entry():
    user = current_user()
    data = _json_object()
    day = parse_date(data.get("date"))
    check_loggable(day, user)
    slot = data.get("slot")
    if slot not in SLOTS:
        raise Invalid("slot must be morning, afternoon or night.")
    mood = parse_mood(data.get("mood"))
    note = parse_note(data.get("note"))
    public = parse_public(data["is_public"]) if "is_public" in data else None

    try:
        return _save(user, data, day, slot, mood, note, public)
    except IntegrityError:
        # Two saves of the same date and slot at once: the other one created the entry first. Save over it.
        db.session.rollback()
        return _save(user, data, day, slot, mood, note, public)


def _save(user, data, day, slot, mood, note, public):
    entry = db.session.execute(
        db.select(MoodEntry).where(MoodEntry.user_id == user.id, MoodEntry.date == day, MoodEntry.slot == slot)
    ).scalar_one_or_none()
    tags = parse_tags(data.get("tag_ids"), user, entry)
    created = entry is None
    if created:
        entry = MoodEntry(user_id=user.id, date=day, slot=slot, mood=mood, note=note, is_public=bool(public))
        db.session.add(entry)
    else:
        entry.mood, entry.note = mood, note
        if public is not None:
            entry.is_public = public
        entry.updated_at = utcnow()
    entry.tags = tags
    db.session.commit()
    return jsonify(entry=entry_json(entry), created=created), 201 if created else 200


@bp.get("/<int:entry_id>")
@login_required
def get_entry(entry_id):
    entry = own_entry(entry_id)
    if entry is None:
        return jsonify(error="Entry not found."), 404
    return jsonify(entry=entry_json(entry))


@bp.patch("/<int:entry_id>")
@login_required
@limiter.limit("120 per minute", key_func=_user_key)
def update_entry(entry_id):
    entry = own_entry(entry_id)
    if entry is None:
        return jsonify(error="Entry not found."), 404
    data = _json_object()
    check_loggable(entry.date, current_user())
    if "mood" in data:
        entry.mood = parse_mood(data["mood"])
    if "note" in data:
        entry.note = parse_note(data["note"])
    if "tag_ids" in data:
        entry.tags = parse_tags(data["tag_ids"], current_user(), entry)
    if "is_public" in data:
        entry.is_public = parse_public(data["is_public"])
    entry.updated_at = utcnow()
    db.session.commit()
    return jsonify(entry=entry_json(entry))


@bp.delete("/<int:entry_id>")
@login_required
@limiter.limit("120 per minute", key_func=_user_key)
def delete_entry(entry_id):
    entry = own_entry(entry_id)
    if entry is None:
        return jsonify(error="Entry not found."), 404
    db.session.delete(entry)
    db.session.commit()
    return jsonify(ok=True)
