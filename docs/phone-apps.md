# Phone apps (App Store and Play Store): plan

Status: plan only. Nothing here is built yet, and CORS is deliberately still off.

moodbee is already an installable web app (manifest, service worker, offline page, home-screen hint). The store apps
wrap the same `web/` folder with [Capacitor](https://capacitorjs.com): a native iOS/Android shell that shows our HTML,
CSS and JS in a web view. All data stays on the server, so the website and the apps always show the same moods.

## What changes for the app

| Topic | Website today | Store app |
|---|---|---|
| Where pages come from | Flask serves `web/pages/<name>.html` at `/<name>` | Bundled in the app, loaded from `capacitor://localhost` (iOS) or `https://localhost` (Android) |
| Where the API is | Same origin, `API_BASE = ""` in `js/api.js` | `API_BASE = "https://www.moodbee.org"` (cross-origin) |
| Sign-in | Email code, then an `HttpOnly` session cookie and a CSRF token | Same email code, sent with `X-Moodbee-Client: app`; the server returns a bearer token (already built and tested) |
| Keeping you signed in | Cookie | Bearer token in the phone's secure storage (iOS Keychain, Android Keystore), sent as `Authorization: Bearer …` |
| Service worker and install hint | On | Off: the app is already installed and its files are on the phone |

### Server: CORS and allowed origins (add when building the apps, not before)

1. Allow exactly these origins, and only on `/api/*`:
   - `capacitor://localhost` (iOS)
   - `https://localhost` (Android; Capacitor's default `androidScheme` is `https`)
   - and `http://localhost` only if we ever set `androidScheme: "http"` (we shouldn't).
2. Answer the browser's preflight (`OPTIONS`) with
   `Access-Control-Allow-Origin: <that origin>` (never `*`), `Vary: Origin`,
   `Access-Control-Allow-Methods: GET, POST, PUT, PATCH, DELETE`,
   `Access-Control-Allow-Headers: Authorization, Content-Type, X-Moodbee-Client`, and a `Access-Control-Max-Age`.
   No `Access-Control-Allow-Credentials`: the app uses bearer tokens, never cookies.
3. Update `check_request` in `app/security.py`: today it refuses any state-changing request whose `Origin` isn't
   our own site, which would block the app. Accept the two app origins **only** together with an `Authorization`
   or `X-Moodbee-Client` header, so cookies can never be used from them.
4. Tests: preflight from each app origin passes; any other origin gets no CORS headers; a cookie-only request
   from an app origin is still refused; `/api/` responses stay `no-store`.

(Alternative: Capacitor's native HTTP plugin skips CORS entirely. CORS is simpler to reason about and test, so the
plan uses it.)

### Front end: one `web/` folder, two targets

- `js/api.js`: when running in the app (`window.Capacitor?.isNativePlatform()`), use `API_BASE =
  "https://www.moodbee.org"`, read the token from secure storage and send `Authorization: Bearer`, and skip the
  CSRF header. On 401, delete the stored token and go to the sign-in page.
- `js/pages/signin.js`: in the app, send `X-Moodbee-Client: app` and store the returned token. Never put it in
  `localStorage` (readable by any script on the page): use a Keychain/Keystore plugin, for example
  `capacitor-secure-storage-plugin` (check it's maintained when we start).
- `js/pwa.js`: return early in the app (no service worker, no install hint).
- Links: the site uses clean URLs (`/today`); the bundle has files. A small build script (`scripts/build_app.py`)
  copies `web/` to `app-build/www/`, writes each page as `<name>/index.html` so `/today` keeps working, removes the
  banner marker, and adds a CSP `<meta>` with `connect-src https://www.moodbee.org`.
- Sign-in checks: the server redirect for signed-out visitors doesn't exist in the app; `js/layout.js` already
  redirects to `/signin` when the session check fails, which covers it.

## Accounts the user needs (the user signs up and pays; we never enter card details)

| Account | Cost | Notes |
|---|---|---|
| Apple Developer Program | US$99 a year | Needed for TestFlight and the App Store. Building for iOS needs a Mac with Xcode. |
| Google Play Console | US$25 once | New personal accounts must run a closed test with a group of testers (currently 12 for 14 days) before the first public release. |

Both stores need a privacy policy URL (an About/Privacy page on moodbee.org), a data-safety / privacy-label form
(email, mood notes, approximate location, optional AI summary via Anthropic), and in-app account deletion (already
in Settings). Apple may reject an app that is "just a website": native touches such as local reminder
notifications for the three daily check-ins help.

## Build steps (when we start)

1. Install Node.js LTS. In a new `phone/` folder: `npm init -y`, then
   `npm i @capacitor/core @capacitor/ios @capacitor/android` and `npm i -D @capacitor/cli @capacitor/assets`.
2. `npx cap init moodbee net.moodbee.app --web-dir ../app-build/www`.
3. `python scripts/build_app.py` (copies and adapts `web/`, see above).
4. `npx cap add ios` and `npx cap add android`.
5. Icons and splash screens: `npx capacitor-assets generate` from `web/img/icons/icon-512.png` (cream background
   `#fffaee`, Adrian's bee).
6. `npx cap sync`, then `npx cap open ios` (Xcode: set the team, run on a phone, archive to TestFlight) and
   `npx cap open android` (Android Studio: run, then build a signed App Bundle for the Play Console).
7. Every release: change `web/` as usual (through UAT), then repeat steps 3 and 6 and upload new builds.

Server work (CORS, the origin check) goes through UAT like any other change, before the first TestFlight build.
