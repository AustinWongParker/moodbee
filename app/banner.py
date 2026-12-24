"""The thin environment bar at the top of every page outside production.

Computed once at startup (app/__init__.py stores it in config["BANNER"]), never per request, and never fetches.
- uat: "UAT · 7 commits ahead of live", counting commits on this copy that the live site (`origin/main`, or the
  local `main` when there is no remote copy) doesn't have. Without git (a hosted deploy with no .git) it shows the
  deployed commit from Render's RENDER_GIT_COMMIT if set, else just "UAT".
- dev: "Local" (a developer's own copy: the preview server and worktrees).
Production never gets a banner (see `banner_text`).
"""
import html
import os
import subprocess

from .config import ROOT

MARKER = "<!-- moodbee:banner -->"
LIVE_REFS = ("origin/main", "main")  # the live site's branch: the remote copy first, then the local one


def _git_count(ref: str) -> int | None:
    try:
        out = subprocess.run(
            ["git", "rev-list", "--count", f"{ref}..HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    text = out.stdout.strip()
    return int(text) if out.returncode == 0 and text.isdigit() else None


def commits_ahead_of_live() -> int | None:
    for ref in LIVE_REFS:
        count = _git_count(ref)
        if count is not None:
            return count
    return None


def uat_text() -> str:
    try:
        ahead = commits_ahead_of_live()
    except Exception:  # never let the banner stop the server from starting
        ahead = None
    if ahead is not None:
        return f"UAT · {ahead} commit{'' if ahead == 1 else 's'} ahead of live"
    commit = os.environ.get("RENDER_GIT_COMMIT", "").strip()
    return f"UAT · version {commit[:7]}" if commit else "UAT"


def banner_text(env: str) -> str | None:
    if env == "uat":
        return uat_text()
    if env == "dev":
        return "Local"
    return None  # production, and anything unexpected


def banner_html(text: str | None) -> str:
    if not text:
        return ""
    return f'<div class="env-banner" role="note">{html.escape(text)}</div>'
