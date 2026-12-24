"""Database models for the whole app.

Later features (logging, calendar, insights, weather, AI summaries) use these as they are.
Every per-user table cascades on delete, so deleting a User removes all of their data.
Times are stored as naive UTC (see `utcnow`); local dates (`date`) are the user's own calendar day.
"""
from datetime import date as Day, datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, Float, ForeignKey, Integer, MetaData, SmallInteger,
    String, Text, UniqueConstraint, event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Stable constraint names, so migrations work the same on SQLite and Postgres.
NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


db = SQLAlchemy(model_class=Base)

SLOTS = ("morning", "afternoon", "night")          # three check-ins a day
MOODS = {1: "mad", 2: "upset", 3: "neutral", 4: "happy", 5: "great"}  # Adrian's faces: web/img/<name><n>.png
NOTE_MAX = 2000
TAG_NAME_MAX = 40
TAG_CATEGORIES = ("activity", "food", "social", "sleep", "other")
STARTER_TAGS = (
    ("walked the dog", "activity"),
    ("exercise", "activity"),
    ("coffee", "food"),
    ("alcohol", "food"),
    ("fast food", "food"),
    ("home cooked", "food"),
    ("slept well", "sleep"),
    ("slept badly", "sleep"),
    ("saw friends", "social"),
    ("work stress", "other"),
)
TOKEN_KINDS = ("web", "bearer")   # web = cookie session, bearer = phone app token
EVENT_SCOPES = ("local", "country", "global")  # CommunityEvent.scope; "local" means a region (state, province)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


@event.listens_for(Engine, "connect")
def _sqlite_foreign_keys(dbapi_connection, _record):
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _user_fk():
    return mapped_column(ForeignKey("user.id", ondelete="CASCADE"), index=True, nullable=False)


class User(db.Model):
    __tablename__ = "user"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)  # always lower-case
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)  # IANA name
    # Approximate location for weather: rounded to 2 decimals (about 1 km). Never store more precision.
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    place_name: Mapped[str | None] = mapped_column(String(120))
    # Community areas, from the place search: region is the state or province (Open-Meteo "admin1"),
    # country_code is ISO 3166-1 alpha-2 upper-case. Unknown (None) when the area came from the device.
    region: Mapped[str | None] = mapped_column(String(120), index=True)
    country_code: Mapped[str | None] = mapped_column(String(2), index=True)
    country_name: Mapped[str | None] = mapped_column(String(120))
    # Simulated user from scripts/seed_bots.py (never in production). Bots can't sign in: no real email.
    is_bot: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    # Notes are sent to the Claude API only when this is True.
    ai_summary_opt_in: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Turns off every animation on the site (the flying bee, glows, map zooms) on all the user's devices.
    animations_off: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    tokens = relationship("AuthToken", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    entries = relationship("MoodEntry", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    tags = relationship("Tag", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    weather = relationship("DailyWeather", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    summaries = relationship("AiSummary", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "email": self.email,
            "created_at": self.created_at.isoformat() + "Z",
            "timezone": self.timezone,
            "location": (
                {"latitude": self.latitude, "longitude": self.longitude, "place_name": self.place_name,
                 "region": self.region, "country_code": self.country_code, "country_name": self.country_name}
                if self.latitude is not None else None
            ),
            "ai_summary_opt_in": self.ai_summary_opt_in,
            "animations_off": self.animations_off,
        }


class LoginCode(db.Model):
    """A one-time sign-in code. Keyed by email, since the account may not exist yet."""
    __tablename__ = "login_code"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), index=True, nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)  # HMAC-SHA256, never the code
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class SignInEvent(db.Model):
    """Sign-in limits that survive restarts: one row per code sent or wrong code entered.

    Keyed by an HMAC of the email (see app/api/auth.py), never the email itself or an IP.
    Rows older than a day are deleted as new ones arrive."""
    __tablename__ = "sign_in_event"
    __table_args__ = (CheckConstraint("kind IN ('sent', 'failed')", name="kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    email_key: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True, nullable=False)


class AuthToken(db.Model):
    """A signed-in session: a web cookie or a phone-app bearer token. Only the SHA-256 is stored."""
    __tablename__ = "auth_token"
    __table_args__ = (CheckConstraint("kind IN ('web', 'bearer')", name="kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    label: Mapped[str | None] = mapped_column(String(120))  # e.g. browser or device name
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    user = relationship("User", back_populates="tokens")


entry_tag = db.Table(
    "entry_tag",
    db.Column("entry_id", ForeignKey("mood_entry.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", ForeignKey("tag.id", ondelete="CASCADE"), primary_key=True, index=True),
)
EntryTag = entry_tag  # the link table between MoodEntry and Tag


class MoodEntry(db.Model):
    __tablename__ = "mood_entry"
    __table_args__ = (
        UniqueConstraint("user_id", "date", "slot", name="uq_mood_entry_user_date_slot"),
        CheckConstraint("slot IN ('morning', 'afternoon', 'night')", name="slot"),
        CheckConstraint("mood BETWEEN 1 AND 5", name="mood"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()
    date: Mapped[Day] = mapped_column(Date, nullable=False)          # the user's local date
    slot: Mapped[str] = mapped_column(String(10), nullable=False)     # see SLOTS
    mood: Mapped[int] = mapped_column(SmallInteger, nullable=False)   # 1-5, see MOODS
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)  # up to NOTE_MAX characters
    # Shared with other users (community trends, the "What's buzzing" map), anonymously and only at the
    # user's rough area. Private unless the user picks public for this check-in.
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    user = relationship("User", back_populates="entries")
    tags = relationship("Tag", secondary=entry_tag, back_populates="entries")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "date": self.date.isoformat(),
            "slot": self.slot,
            "mood": self.mood,
            "note": self.note,
            "tags": sorted(t.name for t in self.tags),
            "is_public": self.is_public,
            "created_at": self.created_at.isoformat() + "Z",
            "updated_at": self.updated_at.isoformat() + "Z",
        }


class Tag(db.Model):
    __tablename__ = "tag"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_tag_user_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()
    name: Mapped[str] = mapped_column(String(TAG_NAME_MAX), nullable=False)
    category: Mapped[str] = mapped_column(String(20), default="other", nullable=False)  # see TAG_CATEGORIES
    archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)  # hidden from pickers, kept in history
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    user = relationship("User", back_populates="tags")
    entries = relationship("MoodEntry", secondary=entry_tag, back_populates="tags")

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "category": self.category, "archived": self.archived}


class DailyWeather(db.Model):
    __tablename__ = "daily_weather"
    __table_args__ = (UniqueConstraint("user_id", "date", name="uq_daily_weather_user_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()
    date: Mapped[Day] = mapped_column(Date, nullable=False)
    temp_high_c: Mapped[float | None] = mapped_column(Float)
    temp_low_c: Mapped[float | None] = mapped_column(Float)
    precipitation_mm: Mapped[float | None] = mapped_column(Float)
    cloud_cover_pct: Mapped[float | None] = mapped_column(Float)
    sunshine_hours: Mapped[float | None] = mapped_column(Float)
    weather_code: Mapped[int | None] = mapped_column(Integer)  # WMO code
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    user = relationship("User", back_populates="weather")

    def to_dict(self) -> dict:
        return {
            "date": self.date.isoformat(),
            "temp_high_c": self.temp_high_c,
            "temp_low_c": self.temp_low_c,
            "precipitation_mm": self.precipitation_mm,
            "cloud_cover_pct": self.cloud_cover_pct,
            "sunshine_hours": self.sunshine_hours,
            "weather_code": self.weather_code,
        }


class AiSummary(db.Model):
    __tablename__ = "ai_summary"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()
    period: Mapped[str] = mapped_column(String(20), nullable=False)  # e.g. "week", "month"
    period_start: Mapped[Day] = mapped_column(Date, nullable=False)
    period_end: Mapped[Day] = mapped_column(Date, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    user = relationship("User", back_populates="summaries")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "period": self.period,
            "period_start": self.period_start.isoformat(),
            "period_end": self.period_end.isoformat(),
            "text": self.text,
            "model": self.model,
            "created_at": self.created_at.isoformat() + "Z",
        }


class CommunityEvent(db.Model):
    """Something that happened to many people at once (an election, a storm, a holiday), shown as a marker
    on community mood trends. scope "local" names a region and country, "country" a country, "global" neither."""
    __tablename__ = "community_event"
    __table_args__ = (CheckConstraint("scope IN ('local', 'country', 'global')", name="scope"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    scope: Mapped[str] = mapped_column(String(10), nullable=False)
    region: Mapped[str | None] = mapped_column(String(120))
    country_code: Mapped[str | None] = mapped_column(String(2))
    date: Mapped[Day] = mapped_column(Date, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    def to_dict(self) -> dict:
        return {"id": self.id, "scope": self.scope, "region": self.region, "country_code": self.country_code,
                "date": self.date.isoformat(), "title": self.title, "description": self.description}


def seed_starter_tags(user: User) -> None:
    for name, category in STARTER_TAGS:
        user.tags.append(Tag(name=name, category=category))
