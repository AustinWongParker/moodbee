"""The signed-in user's tags (dog walk, coffee, slept badly...), grouped by category.

GET    /api/tags                  active tags; add ?archived=1 to include archived ones
POST   /api/tags                  {name, category?}  creates a tag (or brings back an archived one of that name)
PATCH  /api/tags/<id>             {name?, category?, archived?}  rename, recategorise, archive or restore

Tags are never deleted here: archiving hides a tag from the pickers but keeps it on old entries.
Another user's tag id gives 404.
"""
import re

from flask import Blueprint, jsonify, request
from sqlalchemy import func

from ..auth import current_user, login_required
from ..extensions import limiter
from ..models import TAG_CATEGORIES, TAG_NAME_MAX, Tag, db

bp = Blueprint("tags", __name__, url_prefix="/api/tags")

MAX_TAGS = 200  # per user, archived included
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _user_key():
    user = current_user()
    return f"user:{user.id}" if user else request.remote_addr or "anon"


def clean_name(value) -> str | None:
    """A tag name: 1-40 characters, single spaces, no control characters. None if invalid."""
    if not isinstance(value, str) or _CONTROL.search(value):
        return None
    name = " ".join(value.split())
    return name if 0 < len(name) <= TAG_NAME_MAX else None


def own_tag(tag_id: int) -> Tag | None:
    return db.session.execute(
        db.select(Tag).where(Tag.id == tag_id, Tag.user_id == current_user().id)
    ).scalar_one_or_none()


def _find_by_name(name: str, exclude_id: int | None = None) -> Tag | None:
    query = db.select(Tag).where(Tag.user_id == current_user().id, func.lower(Tag.name) == name.lower())
    if exclude_id is not None:
        query = query.where(Tag.id != exclude_id)
    return db.session.execute(query).scalars().first()


def _json_object():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


@bp.get("")
@login_required
def list_tags():
    query = db.select(Tag).where(Tag.user_id == current_user().id)
    if request.args.get("archived") not in ("1", "true"):
        query = query.where(Tag.archived.is_(False))
    tags = db.session.execute(query.order_by(Tag.category, func.lower(Tag.name))).scalars().all()
    return jsonify(tags=[t.to_dict() for t in tags], categories=list(TAG_CATEGORIES))


@bp.post("")
@login_required
@limiter.limit("60 per minute", key_func=_user_key)
def create_tag():
    data = _json_object()
    if data is None:
        return jsonify(error="Send a JSON object."), 400
    name = clean_name(data.get("name"))
    if name is None:
        return jsonify(error=f"A tag name is 1 to {TAG_NAME_MAX} characters."), 400
    category = data.get("category", "other")
    if category not in TAG_CATEGORIES:
        return jsonify(error=f"Category must be one of: {', '.join(TAG_CATEGORIES)}."), 400

    existing = _find_by_name(name)
    if existing is not None:
        if not existing.archived:
            return jsonify(error="You already have a tag with that name.", tag=existing.to_dict()), 409
        existing.archived = False  # bring it back, history and all
        existing.category = category
        db.session.commit()
        return jsonify(tag=existing.to_dict()), 200

    count = db.session.execute(
        db.select(func.count()).select_from(Tag).where(Tag.user_id == current_user().id)
    ).scalar_one()
    if count >= MAX_TAGS:
        return jsonify(error=f"You can have up to {MAX_TAGS} tags. Archive or rename one instead."), 400
    tag = Tag(user_id=current_user().id, name=name, category=category)
    db.session.add(tag)
    db.session.commit()
    return jsonify(tag=tag.to_dict()), 201


@bp.patch("/<int:tag_id>")
@login_required
@limiter.limit("60 per minute", key_func=_user_key)
def update_tag(tag_id):
    tag = own_tag(tag_id)
    if tag is None:
        return jsonify(error="Tag not found."), 404
    data = _json_object()
    if data is None:
        return jsonify(error="Send a JSON object."), 400

    if "name" in data:
        name = clean_name(data["name"])
        if name is None:
            return jsonify(error=f"A tag name is 1 to {TAG_NAME_MAX} characters."), 400
        if _find_by_name(name, exclude_id=tag.id) is not None:
            return jsonify(error="You already have a tag with that name."), 409
        tag.name = name
    if "category" in data:
        if data["category"] not in TAG_CATEGORIES:
            return jsonify(error=f"Category must be one of: {', '.join(TAG_CATEGORIES)}."), 400
        tag.category = data["category"]
    if "archived" in data:
        if not isinstance(data["archived"], bool):
            return jsonify(error="archived must be true or false."), 400
        tag.archived = data["archived"]
    db.session.commit()
    return jsonify(tag=tag.to_dict())
