# Security review before going online (2026-12-22)

moodbee keeps people's private mood notes, so this review assumed an attacker who reads the public GitHub repo,
can send any request to the site from many addresses, and has an account of their own.

The whole app was read: sign-in, sessions, CSRF, every API route, the pages and their JavaScript, the service
worker, the weather and AI-summary code, config, `render.yaml` and the git history. The main attacks were then tried
by hand against a running copy.

Every fix has a test in `tests/test_security_review.py` that failed before the fix.

## Summary

| # | Severity | Finding | Status |
|---|---|---|---|
| S1 | High | Sign-in codes could be guessed over time: limits reset with every re-sent code and every restart | Fixed |
| S2 | Medium | No site-wide cap on sign-in emails (cost and sender reputation) | Fixed |
| S3 | Medium | Parallel requests could buy several AI summaries for one user and go past the site cap | Fixed |
| S4 | Medium | Production would start with a weak or known-leaked `SECRET_KEY`, or without its database | Fixed |
| S5 | Medium | One account could make the server hammer Open-Meteo (weather and place search) | Fixed |
| S6 | Medium | Open redirect after sign-in through `?next=` | Fixed |
| S7 | Low | The phone-app header skipped CSRF checks on every route, not only sign-in | Fixed |
| S8 | Low | Email pattern accepted `<`, `>`, `;`, quotes and odd domains | Fixed |
| S9 | Low | Private pages could stay in the browser after signing out (Back button) | Fixed |
| S10 | Low | Account deletion left sign-in codes behind; the export left out sign-ins | Fixed |
| S11 | Low | A Resend error could write the recipient's email address into the logs | Fixed |

## Findings and fixes

### S1. Guessing sign-in codes over time (High)

**What an attacker could do.** Each code allowed 5 wrong tries, but asking for a new code started again at 5. The
per-email limits (10 codes a day, 10 tries per 10 minutes) were kept only in memory. On Render's free plan the
server sleeps after 15 quiet minutes, and every restart or deploy wipes memory. Spread across many IP addresses, an
attacker could try about 1,400 codes a day against one email. That gives roughly a 40% chance of getting into a
chosen account within a year, and more with restarts.

**Fix.** A new table, `sign_in_event`, stores one row per code sent and per wrong code. Each row is keyed by an HMAC
of the email: no plain email, no IP. Rows are deleted after 24 hours. These limits are now in the database and
survive restarts:
- at most 10 codes sent to one address in 24 hours;
- at most 15 wrong codes for one address in 24 hours, across all its codes. After that even the right code is
  refused until the next day. A correct sign-in clears the count.

At most about 15 guesses a day out of a million codes means about a 0.5% chance in a year. The memory limits per IP
and per email still apply on top.

Tests: `test_wrong_codes_are_capped_per_email_across_resent_codes`, `test_codes_sent_per_email_per_day_survive_restarts`,
`test_right_code_clears_wrong_tries`, `test_throttle_rows_hold_no_email_or_ip`.

### S2. Mass sign-in emails (Medium)

**What an attacker could do.** Send codes to thousands of random addresses by rotating IPs. Each one costs money,
the free Resend plan stops at 100 a day, and bounces and spam reports damage moodbee.org's sender reputation.

**Fix.** A site-wide cap on sign-in emails per 24 hours, stored in the database. It is set with
`SIGNIN_EMAIL_DAILY_CAP` and defaults to 100, Resend's free daily limit. When the cap is reached, visitors see "very
busy, try again later" and the server logs a warning. Test: `test_site_wide_daily_email_cap`.

### S3. AI summaries bought twice (Medium)

**What an attacker could do.** `render.yaml` runs gunicorn with 4 threads. The checks "one summary per user per
day" and "site cap" ran before the call to Claude, and the summary was saved only after it. Requests sent at the
same moment all passed the checks, so one user could get, and you would pay for, several summaries at once and go
past the daily site cap.

**Fix.** Under a lock, the day's slot is reserved (an empty `ai_summary` row) before Claude is called. A failed
call gives the slot back. Empty reserved rows are never shown or exported.
Tests: `test_parallel_summary_requests_call_claude_once`, `test_failed_summary_frees_the_reservation`.

### S4. Unsafe production config (Medium)

**What an attacker could do.** Production refused to start with no `SECRET_KEY`, but accepted any value, including
the two keys published in the old 2023-24 repo. With a known key an attacker can forge CSRF tokens. If they ever got
a copy of the database, they could also work out sign-in codes from their stored hashes. Separately, if
`DATABASE_URL` was missing, production quietly used a SQLite file on Render's disk, which is wiped on every deploy.

**Fix.** The two leaked keys are refused in every environment. Production needs a key of at least 32 characters
(Render's `generateValue` makes a long one) and refuses to start without `DATABASE_URL`.
Tests: `test_production_refuses_leaked_or_weak_secret_key`, `test_leaked_key_refused_everywhere`,
`test_production_refuses_to_run_without_a_database_url`, `test_production_starts_with_safe_config`.

### S5. Hammering Open-Meteo (Medium)

**What an attacker could do.** Change area (`PATCH /api/me`, which clears cached weather), then open Insights
(`GET /api/insights?days=365`), over and over without any limit. Each round can make up to 2 weather calls for a
whole year. Open-Meteo would block the server's IP, and weather would stop working for every user.

**Fix.** Limits per signed-in user: Insights 30 a minute and 500 a day, weather reset 10 an hour, area changes 30
an hour, and place search 30 a minute and 300 a day (on top of the per-IP limit). The outgoing calls were already
safe: fixed Open-Meteo hosts, parameters encoded by `requests`, timeouts, and coordinates rounded to about 1 km. So
the proxy cannot be used to reach other servers (SSRF).
Tests: `test_weather_reset_is_rate_limited`, `test_insights_are_rate_limited_per_user`,
`test_location_changes_are_rate_limited`.

### S6. Open redirect after sign-in (Medium)

**What an attacker could do.** The sign-in page sends you to `?next=` afterwards and checked it with a pattern.
Browsers remove tabs and newlines from addresses, so `/signin?next=/%09/evil.example` passed the check and then went
to `//evil.example`, another site. An attacker could send a real moodbee sign-in link that lands on a lookalike page
asking for the code again.

**Fix.** `web/js/pages/signin.js` now lets the browser parse the address and follows it only if it stays on this
site. Checked by hand in the browser (see below). Test: `test_signin_next_is_checked_by_origin_not_by_pattern` (a
check of the source: the test suite has no JavaScript runner).

### S7. Phone-app header skipped CSRF everywhere (Low)

**What an attacker could do.** Any request with an `X-Moodbee-Client` header skipped the CSRF check but still used
the browser's cookie. Today a cross-site page can't add that header, because browsers refuse without CORS, which is
off. But once CORS is turned on for the store apps, a mistake there could have opened every route.

**Fix.** The header now skips CSRF only on `/api/auth/start` and `/api/auth/verify`, the two routes the app uses
before it has a token. Requests with an `Authorization` header still skip CSRF, but `app/auth.py` then never looks
at cookies, so a browser can't be made to send anything that counts.
Tests: `test_app_header_does_not_skip_csrf_for_cookie_sessions`, `test_bearer_requests_never_use_the_cookie`.

### S8. Lax email pattern (Low)

**What an attacker could do.** The old pattern blocked line breaks, so no email header injection was possible.
But it let through addresses like `<a@b.com>`, `a;b@x.com` or `a@-x.com`, and how Resend reads those is up to
Resend.

**Fix.** Only plain addresses are accepted now: letters, digits and `. _ % + ' -` before the `@`, and a normal
domain after it. Tests: `test_odd_email_addresses_rejected`, `test_normal_email_addresses_accepted`.

### S9. Private pages kept after signing out (Low)

**What an attacker could do.** On a shared computer, after someone signs out, pressing Back could show a page from
the browser's back/forward cache, with their notes still on it.

**Fix.** Every HTML page is now sent with `Cache-Control: no-store`, like the API already was. Browsers then don't
keep those pages, so Back loads them again and the server asks for sign-in. Also added
`Cross-Origin-Resource-Policy: same-origin`. Test: `test_app_pages_are_not_stored`.

### S10. Account deletion and export (Low)

**What was wrong.** Deleting an account removed everything linked to the user, but not a pending sign-in code for
their email (it would have expired within 10 minutes). The export left out the list of signed-in browsers and
phones, and the last sign-in time.

**Fix.** Deleting an account also removes that email's codes and sign-in limit rows. The export now has `sessions`
(kind, browser or device label, dates; never the token) and `last_login_at`.
Tests: `test_delete_account_also_removes_pending_codes`, `test_export_lists_sign_ins`, plus the existing
`test_delete_account_removes_everything`.

### S11. Email addresses in logs (Low)

**What was wrong.** When Resend refused an email, the server logged Resend's reply, which can repeat the
recipient's address. **Fix.** Now only the status code is logged. Test: `test_resend_errors_do_not_log_the_address`.

## What was checked and already held

- **Sign-in codes**: 6 digits from `secrets` (a cryptographically secure source), stored only as an HMAC with the
  secret key, valid for 10 minutes, single use, one live code per email, 5 tries per code.
- **No account enumeration**: the same answer whether or not an account exists, and an email is sent either way.
  Whether an account is new is shown only after a correct code.
- **Sessions**: a random 32-byte token, stored only as a SHA-256 hash. The cookie is `HttpOnly`, `Secure` outside
  local dev, and `SameSite=Lax`. A new token is issued at every sign-in, so an old session can't be planted
  (session fixation). Signing out deletes the token, and "sign out everywhere" deletes all of them, phone tokens
  included (test added). Phone tokens can't be used as cookies or the other way round.
- **CSRF**: every POST, PUT, PATCH or DELETE under `/api` needs a signed double-submit token and JSON, and is refused
  if `Origin` is another site. Werkzeug has no method override, and no GET route changes data.
- **Authorisation**: every query is limited to the signed-in user (entries, tags, insights, weather, summaries,
  export, delete). Another user's ids give 404 in the URL and 400 in the body (`tag_ids`). Test added.
- **Injection and XSS**: all database access goes through SQLAlchemy with bound parameters. Every note, tag name and
  place name is put on the page with `textContent`. The few `innerHTML` uses contain only fixed text. The CSP
  allows scripts and styles only from moodbee itself (`'self'`, no inline), plus `frame-ancestors 'none'`,
  `object-src 'none'` and `base-uri 'none'`.
- **Prompt injection**: notes go to Claude as JSON data inside `<diary>` tags, with `<` and `>` escaped, and the
  model is told never to follow instructions found there. The worst a note can do is change that same person's own
  summary, which is shown as plain text.
- **Request size**: at most 1 MB (413 above that). Notes are at most 2,000 characters, with at most 20 tags per
  entry and 200 tags per user.
- **Private files**: `/css`, `/js` and `/img` are served through `send_from_directory`, which blocks `..` paths, and
  page names must match `[a-z0-9-]`. `data/`, `.env`, `.git` and the Python files can't be reached, whether the path
  uses plain, encoded (`%2f`, `%2e`) or backslash forms (tests added, and tried by hand).
- **Errors**: debug mode is off, and server errors answer "Something went wrong" without a stack trace (test added).
- **Headers**: CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, a
  Permissions-Policy that allows only location (for "use my location"), `Cross-Origin-Opener-Policy`, HSTS for one
  year in production, and `no-store` on the API and pages.
- **Service worker**: it caches only the app shell (offline page, CSS, JS, images). It never touches `/api/`, pages
  or other sites.
- **Privacy**: no IP is stored in the database (the in-memory limiter sees IPs, and they vanish on restart).
  Locations are rounded to about 1 km. The AI summary sends no email or ids. Sign-in codes appear only in local or
  UAT `dev-mail.log`, never in production logs.
- **Dependencies**: all pinned exactly. `pip-audit -r requirements.txt` found no known vulnerabilities (2026-12-22).
- **Secrets in the rebuild**: no keys, `.env` or database in any commit since the rebuild started. `data/` and
  `.env` are in `.gitignore`.

## Accepted risks (not fixed, and why)

- **Per-IP limits live in memory.** They reset on restart and work only because there is one server process. The
  limits that matter most (S1, S2, S3) are now in the database. Before running more than one process, move the
  limiter to Redis.
- **Which IP Render reports: checked live on 2026-12-22 and fixed.** Render keeps the X-Forwarded-For header a visitor
  sends, so a faked value changed which per-IP limit applied. The app now takes the visitor's address from
  Cloudflare's `CF-Connecting-IP` (Render sits behind Cloudflare, which overwrites that header), falling back to
  X-Forwarded-For. Confirmed live on 2026-12-22: X-Forwarded-For arrives as [visitor, Cloudflare edge, Render's
  internal balancer], so the old rule picked a rotating internal address; CF-Connecting-IP holds the real visitor and a
  faked X-Forwarded-For no longer changes it. If Render ever stops using Cloudflare, revisit this.
- **Someone can lock you out of signing in for a day.** By asking for codes to your address and entering 15 wrong
  ones, an attacker can stop new sign-ins for that address for 24 hours. Browsers and phones already signed in keep
  working. This is the price of S1, and much better than letting codes be guessed.
- **No CAPTCHA at sign-up.** An account exists only after someone proves they can read the email. Bots are held back
  by the per-IP, per-email and site-wide email limits.
- **Old git history.** The public history still has the two old keys (now refused by the code) and two old
  test-only SQLite files from 2023: two test mood rows, no users or emails. Rewriting public history would break
  every copy of the repo and isn't allowed on the permanent branches, so it's left as it is. Never reuse anything
  from it.
- **CSRF tokens aren't tied to the session.** That would matter only if someone controlled a moodbee.org subdomain
  (they could plant a cookie). There are no other subdomains, so don't point any at outside services.
- **Codes in the email subject.** Phones show the code in lock-screen previews. This is common for sign-in codes
  and makes signing in easy.
- **`render.yaml` pins Python 3.12.2**, an old patch release. It's not a direct risk for this app, but move to the
  newest 3.12.x that Render offers when convenient.

## Before real users: checklist for you

1. **Paid database first.** Render deletes free databases after 30 days. Move `moodbee-db` to a paid plan before
   anyone relies on it, and turn on its backups.
2. **Secrets only in Render.** Set `RESEND_API_KEY`, `MAIL_FROM` (an address at moodbee.org, a domain verified in
   Resend) and, if you want AI summaries, `ANTHROPIC_API_KEY` in the Render dashboard. Type them there yourself, and
   never into the repo, a chat or a file. Leave `SECRET_KEY` to Render's generated value.
3. **Spending limits.** In the Anthropic console, set a monthly spend limit for the key. In Resend, check your
   plan's daily limit. If you change plans, set `SIGNIN_EMAIL_DAILY_CAP` and `AI_SUMMARY_DAILY_CAP` to match.
4. **Email domain.** Verify moodbee.org in Resend and add the SPF, DKIM and DMARC DNS records it lists (in
   Squarespace DNS), so codes don't land in spam.
5. **Check the client IP after the first deploy.** Ask Claude to confirm that per-IP limits see each visitor's real
   address on Render (see "Accepted risks"). Switch to Cloudflare's `CF-Connecting-IP` if not.
6. **HTTPS only.** Make sure both moodbee.org and www.moodbee.org show the padlock. Only then consider adding the
   site to the HSTS preload list (hard to undo).
7. **Try it on the real site.** Sign in, sign out, "sign out everywhere", export, and delete a test account.
8. **Keep the repo clean.** Never commit `data/`, `.env`, a database or screenshots with real notes. When you change
   `requirements.txt`, run `pip-audit -r requirements.txt` again.
