# Moodbee

A bee-themed mood tracker: three times a day (morning, afternoon/evening, night) pick a face and add a note. A calendar
shows each day's moods (hover for the note), and Insights relate mood to tags (dog walk, food, sleep...), local weather
and, if the user turns it on, an AI summary of their notes. Website first, installable on phones, then App Store and
Play Store apps built from the same code. Web and phone share one account and one database through the same API.

Rebuilt in 2026 from the 2024 version: Flask + SQLAlchemy 2 + Alembic, plain HTML/CSS/JS in `web/` (no build step).
Feature code goes in its own files: a new `app/api/<feature>.py` with a Blueprint `bp` is registered automatically, and
`web/pages/<name>.html` is served at `/<name>` with `css/pages/<name>.css` and `js/pages/<name>.js`. Shared, so ask the
leader before changing: `app/models.py` (all tables), `app/auth.py`, `app/security.py`, `css/base.css`, `js/api.js`,
`js/layout.js`. API routes use `@login_required` and `current_user()` from `app/auth.py`; pages call the API with
`api` from `js/api.js` (it sends the CSRF token). Sign-in codes go to `data/dev-mail.log` when there is no Resend key.

| Folder | What's in it |
|---|---|
| `app/` | Flask server: JSON API under `/api`, sign-in, database models |
| `web/` | What the browser and phone app get: `pages/`, `css/`, `js/`, `img/` |
| `tests/` | Tests. They run with no network, no email service and no API keys |
| `scripts/` | One-off tools |
| `data/` | Private: `.env` keys and the local database. Never committed |

- Start: `uat.bat` (UAT, port 5101). Set `PORT` to change it. There is no local production copy: production is Render.
- UAT sign-in shortcut: on the sign-in page, "Skip sign-in (UAT only)" signs in as `tester@uat.test` (area Austin)
  or the typed email. `app/api/uat_signin.py` answers 404 in production, with `DATABASE_URL` set, or from another computer.
- Test: `.venv\Scripts\python -m pip install -r requirements-dev.txt` once, then `.venv\Scripts\python -m pytest`.
- Database change: edit `app/models.py`, then `.venv\Scripts\flask --app wsgi db migrate -m "what"`, check the new file
  in `app/migrations/versions/`. Servers apply migrations when they start.
- Preview: start `moodbee` from `.claude/launch.json`. Each session gets its own free port.

Decisions the user made (2026-12-22):
- Sign-in is passwordless: email, then a one-time code sent to that email. Anyone can sign up, with limits against bots.
- Insights: quick tags and weather charts for everyone; AI summary of notes is opt-in per user (Claude API). Notes leave
  the site only for users who turned it on, and the page says so.
- Phones: installable web app now (PWA), then Capacitor store apps from the same `web/` code.
- Hosting: Render free plan while testing. Render deletes free databases after 30 days, so move to paid before real
  users join. Domain moodbee.org is on Squarespace (DNS points to Render, like the portfolio).
- The GitHub repo stays public. Never commit keys, `.env`, databases or personal data. The old committed
  `SECRET_KEY` is burned: never reuse it.
- Logo and mood faces are Adrian Ortiz's artwork (credit him on the About page). Keep the bee theme.

## Environments

Every change goes to `UAT` first, then to production. Nothing skips UAT, fixes included.

| Branch | Purpose | Folder | Address |
|---|---|---|---|
| `UAT` | Testing: all changes and fixes land here first | `C:/Users/wongp/Projects/moodbee-uat` | http://localhost:5101 (`uat.bat`) |
| `main` | Production: what Render runs. Pushing `main` to GitHub deploys it | `C:/Users/wongp/Projects/moodbee` (release only, not run locally) | https://www.moodbee.org (Render) |

Only UAT is run and tested locally. Releases only ever fast-forward, so production runs the exact commit tested on UAT.

`data/` holds keys and private data. Never commit, print, delete or reformat it as part of a task.

## Team workflow

Sessions play one of two roles. To tell which, compare `git rev-parse --git-dir` with
`git rev-parse --git-common-dir`: the same means leader, different means worker.
The UAT folder is for running that branch, not for workers to work in.

### Leader (the session in the main folder)

The main folder stays on `main`. Work on `UAT` with `git -C <UAT folder>`.

1. Split the user's request into tasks and list the files each will touch.
2. Do small fixes yourself, directly on `UAT`, when no worker is using those files. Give workers the tasks big enough
   to be worth their own session.
3. Run workers in parallel only if their files don't overlap. Queue the rest until the earlier one is on `UAT`.
4. Start one session per task, each in its own worktree cut from `UAT` (`source_branch: "UAT"`). Never share a checkout.
   The brief names the goal, the files it may edit, and what done looks like. If sessions can't be started, use
   subagents with their own worktree, and have each run `git merge UAT` first.
5. When a worker reports, read its diff and check the result yourself. Then merge one branch at a time into `UAT` with
   `git merge --no-ff <branch>` and run the tests after each merge. Push `UAT` if there is a remote.
   The user has approved this for tasks they asked for. Ask first if the result differs from the request, or if it
   deletes a feature.
6. If a merge conflicts, run `git merge --abort` and have the worker update its branch from `UAT`.
   If tests fail after a merge, undo it with `git revert -m 1 <merge commit>`.
7. Tell the user what is on `UAT` to try, what to check, and what is still running.

### Releasing

The user and the leader test together on UAT (http://localhost:5101). Once the user approves, the release goes
straight to GitHub and Render deploys it. There is no local production step in between.

1. **Check UAT** when the user says it's ready: no half-finished work is on `UAT` (revert it first), the tests pass, and
   it runs without errors. Report the results. Fix problems on `UAT` and check again.
2. **UAT to production**, only when the user approves that release: in the main folder run `git merge --ff-only UAT`
   and `git push origin main`. Render deploys `main` on push (migrations run first, see `render.yaml`). Watch for the
   deploy to finish, then check https://www.moodbee.org: it loads, `/api/meta` says production, sign-in page works.
3. **If production breaks**, tell the user and offer to revert the release on `main`. After a revert, merge
   `main` back into `UAT` so the branches can fast-forward again.

Approval for one step or release does not cover the next one.

### Going online

Before the first public release, start a worker for a security review: keys out of the code, checked input, limits on
how often visitors can use paid or limited services, and private files unreachable. Costs, accounts, domains and the
release itself need the user's approval. The user types passwords, keys and card details themselves.

### Worker (a session in a worktree)

1. Edit only the files in your brief. If you need another file, tell the leader before touching it.
2. Never edit the main or UAT folders, or commit to or merge into those branches.
3. Keep changes small: no reformatting or cleanup outside the task.
4. When finished, commit, run `git merge UAT`, and resolve any conflict on your branch, keeping both sides' intent.
   Then run the tests and try the change.
5. Report the branch name, the files changed, the test results, and anything left undone.

Only the leader pushes, and only as described above. Nobody rewrites history on the two permanent branches or
force-deletes unmerged branches.
