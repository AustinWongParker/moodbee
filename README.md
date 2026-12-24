# moodbee 🐝

A gentle mood tracker. Three times a day (morning, afternoon, night) pick one of five faces, add a note and a few
quick tags. A calendar shows your moods, and Insights relate them to your tags, your local weather and, only if you
turn it on, an AI summary of your notes.

Website: [www.moodbee.org](https://www.moodbee.org)

![moodbee](web/img/Moodbee_Logo_2-02.png)

The logo, the bee and the mood faces were designed by [Adrian Ortiz](https://www.linkedin.com/in/adrian-ortiz-a00a75235/).

## Running it (Windows)

Needs [Python 3.12](https://www.python.org/downloads/).

- `uat.bat`: runs the UAT (test) copy on http://localhost:5101. The first run sets everything up.
  On UAT the sign-in page has "Skip sign-in (UAT only)" for testing; the live site never offers it.
- Sign in with any email. Locally no real email is sent: the code is in `data/dev-mail.log` and in the server window.
- Tests: `.venv\Scripts\python -m pip install -r requirements-dev.txt`, then `.venv\Scripts\python -m pytest`.

## How it's built

- `app/`: Flask server. JSON API under `/api` (each file in `app/api/` is picked up automatically), passwordless
  sign-in, database models (`app/models.py`) and migrations (`app/migrations/`).
- `web/`: plain HTML, CSS and JavaScript, no build step. `web/pages/<name>.html` is served at `/<name>`, with its own
  `css/pages/<name>.css` and `js/pages/<name>.js`. Shared pieces: `css/base.css`, `js/api.js`, `js/layout.js`.
- `tests/`: pytest. No network, email service or keys needed.
- Settings come from environment variables or the private `data/.env` (see `app/config.py`). Never commit `data/`.
- Hosting: Render (`render.yaml`), Postgres in production, SQLite locally.
