"""Settings, read only from the environment and the private `data/.env` file.

Variables:
    MOODBEE_ENV        dev | uat | production (default dev; on Render it must be production)
    MOODBEE_DATA_DIR   folder for .env, the local database and the dev mail log (default <repo>/data)
    SECRET_KEY         signs cookies and hashes codes. Generated into data/.env outside production.
    DATABASE_URL       Postgres on Render. Without it: SQLite at <data>/moodbee.db
    RESEND_API_KEY     sends sign-in emails. Without it (dev/uat): codes go to <data>/dev-mail.log
    MAIL_FROM          sender address, e.g. "Moodbee <hello@moodbee.org>" (required in production with a Resend key)
    TURNSTILE_SITE_KEY, TURNSTILE_SECRET_KEY
                       Cloudflare Turnstile "I'm human" check on the sign-in form. On only when both are set.
    ANTHROPIC_API_KEY  AI summaries (used later)
    DONATION_URL       optional https link for one-off gifts (a Stripe Payment Link). Unset: no gift link is shown.
    PORT               port to listen on
"""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
ENVIRONMENTS = ("dev", "uat", "production")


# Keys that were once committed to the public repo (2023-2024 version). Never valid, anywhere.
LEAKED_SECRET_KEYS = frozenset({
    "gdsfGFDH356264^$#^DsfgdfhdH#%@%^@",
    "yeah, not actually a secret",
})
MIN_SECRET_KEY_LENGTH = 32
# Host names the server answers to (any port). A leading dot also accepts every subdomain.
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
PRODUCTION_HOSTS = ("moodbee.org", "www.moodbee.org", ".onrender.com")


class ConfigError(RuntimeError):
    pass


def check_secret_key(key: str, env: str) -> str:
    if key in LEAKED_SECRET_KEYS:
        raise ConfigError("SECRET_KEY is a key that was published in the old repo. Set a new random one.")
    if env == "production" and len(key) < MIN_SECRET_KEY_LENGTH:
        raise ConfigError(f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} random characters in production.")
    return key


def data_dir() -> Path:
    return Path(os.environ.get("MOODBEE_DATA_DIR") or ROOT / "data")


def _ensure_secret_key(env: str, folder: Path) -> str:
    key = os.environ.get("SECRET_KEY", "").strip()
    if key:
        return key
    if env == "production":
        raise ConfigError("SECRET_KEY is not set. Production refuses to start without it.")
    # Local or UAT: make one once and keep it in data/.env so sign-ins survive restarts.
    folder.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(48)
    env_file = folder / ".env"
    prefix = ""
    if env_file.exists() and not env_file.read_text(encoding="utf-8").endswith("\n"):
        prefix = "\n"
    with env_file.open("a", encoding="utf-8") as f:
        f.write(f"{prefix}SECRET_KEY={key}\n")
    os.environ["SECRET_KEY"] = key
    return key


def database_url(folder: Path) -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return f"sqlite:///{(folder / 'moodbee.db').as_posix()}"
    # Render gives postgres://... ; SQLAlchemy 2 with psycopg 3 wants postgresql+psycopg://
    for old in ("postgres://", "postgresql://"):
        if url.startswith(old):
            return "postgresql+psycopg://" + url[len(old):]
    return url


def load(overrides: dict | None = None) -> dict:
    """Build the Flask config dict. `overrides` is used by tests."""
    overrides = overrides or {}
    folder = Path(overrides.get("DATA_DIR") or data_dir())
    load_dotenv(folder / ".env", override=False)

    env = (overrides.get("MOODBEE_ENV") or os.environ.get("MOODBEE_ENV") or "dev").strip().lower()
    if env not in ENVIRONMENTS:
        raise ConfigError(f"MOODBEE_ENV must be one of {', '.join(ENVIRONMENTS)}, not {env!r}")
    if os.environ.get("RENDER") and env != "production":
        # Render sets RENDER on its servers. Anything but production there would turn on test-only behaviour.
        raise ConfigError("This is a Render server: set MOODBEE_ENV=production.")

    secret = check_secret_key(overrides.get("SECRET_KEY") or _ensure_secret_key(env, folder), env)
    if env == "production" and not os.environ.get("DATABASE_URL", "").strip() and \
            "SQLALCHEMY_DATABASE_URI" not in overrides:
        # Render's disk is wiped on every deploy: a SQLite file there would quietly lose everyone's diary.
        raise ConfigError("DATABASE_URL is not set. Production refuses to start without its database.")
    resend_key = os.environ.get("RESEND_API_KEY", "").strip()
    mail_from = os.environ.get("MAIL_FROM", "").strip()
    if env == "production" and resend_key and not mail_from:
        # Resend's default test sender only delivers to the Resend account's owner.
        raise ConfigError("MAIL_FROM is not set. Set it to the moodbee sender, e.g. Moodbee <hello@moodbee.org>.")
    turnstile_site = os.environ.get("TURNSTILE_SITE_KEY", "").strip()
    turnstile_secret = os.environ.get("TURNSTILE_SECRET_KEY", "").strip()
    donation_url = overrides.get("DONATION_URL", os.environ.get("DONATION_URL", "")).strip()
    if donation_url and not donation_url.startswith("https://"):
        raise ConfigError("DONATION_URL must start with https://.")

    config = {
        "MOODBEE_ENV": env,
        "DATA_DIR": folder,
        "SECRET_KEY": secret,
        "SQLALCHEMY_DATABASE_URI": database_url(folder),
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
        "RESEND_API_KEY": resend_key,
        "MAIL_FROM": mail_from or "Moodbee <onboarding@resend.dev>",
        # resend | log (dev-mail.log + console) | memory (tests) | none (production without a key)
        "MAIL_BACKEND": "resend" if resend_key else ("log" if env != "production" else "none"),
        "ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY", "").strip(),
        "TURNSTILE_SITE_KEY": turnstile_site,
        "TURNSTILE_SECRET_KEY": turnstile_secret,
        "TURNSTILE_ON": bool(turnstile_site and turnstile_secret),
        "DONATION_URL": donation_url or None,
        # Checked by app/security.py on every request (Flask's TRUSTED_HOSTS can't match "[::1]" in Werkzeug 3.1).
        # Tests use the test client's default host, localhost.
        "ALLOWED_HOSTS": (PRODUCTION_HOSTS + (("localhost",) if overrides.get("TESTING") else ())
                          if env == "production" else LOCAL_HOSTS),
        # Cookies: Secure everywhere except local dev, which runs on plain http://localhost.
        "COOKIE_SECURE": env != "dev",
        "RATELIMIT_STORAGE_URI": "memory://",
        "RATELIMIT_HEADERS_ENABLED": True,
        "MAX_CONTENT_LENGTH": 1 * 1024 * 1024,
        "JSON_SORT_KEYS": False,
    }
    config.update(overrides)
    config["DONATION_URL"] = donation_url or None  # checked above, also when a test passes it
    if "TURNSTILE_ON" not in overrides:
        config["TURNSTILE_ON"] = bool(config["TURNSTILE_SITE_KEY"] and config["TURNSTILE_SECRET_KEY"])
    return config
