"""The thin environment bar at the top of every page outside production.

Computed once at startup from git. Production never gets a banner (see `banner_text`).
"""
import html
import subprocess

from .config import ROOT

MARKER = "<!-- moodbee:banner -->"


def commits_ahead_of_main() -> int | None:
    try:
        out = subprocess.run(
            ["git", "rev-list", "--count", "main..HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return int(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip().isdigit() else None


def banner_text(env: str) -> str | None:
    if env == "uat":
        ahead = commits_ahead_of_main()
        detail = f"{ahead} commit{'' if ahead == 1 else 's'} ahead of main" if ahead is not None else "version unknown"
        return f"UAT: test environment, {detail}"
    if env == "dev":
        return "Local"
    return None  # production, and anything unexpected


def banner_html(text: str | None) -> str:
    if not text:
        return ""
    return f'<div class="env-banner" role="note">{html.escape(text)}</div>'
