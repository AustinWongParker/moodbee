# Supporter tier plan (2026-12-23)

A plan only. Nothing here is built yet, and payments are not switched on.

moodbee will make money in three ways and no others:

1. **Free**: everything you need to track your mood, forever.
2. **Supporter**: one paid tier, $3 a month or $24 a year ($20 a year for founding supporters).
3. **Donations**: a one-off "buy the bees a coffee" gift, with nothing unlocked.

No ads, no trackers, no selling data. Mood notes are close to health data. The FTC has fined apps that shared it
with advertisers (BetterHelp, GoodRx, Flo), and Washington's My Health My Data Act covers it. Mozilla's 2023 review
found that 19 of 32 popular mental health apps failed its privacy test ([Mozilla Foundation, 2023][mozilla]). Being
the app that stays private is part of what people would pay for.

## 1. What the research says

### What comparable apps charge for

| App | Free | Paid tier | Price (US) |
|---|---|---|---|
| Daylio | Logging, calendar, export to Drive or email | Year in Pixels, more stats, PDF export, passcode lock, unlimited moods and activities | $4.99/month, $35.99/year, also a one-off "Premium" purchase ([App Store][daylio], [ChoosingTherapy][daylio-review]) |
| Bearable | Unlimited custom tracking, CSV export | Correlation reports ("Impacts"), 30/60/90/365-day comparisons, extra notes, sleep insights | $6.99/month, $34.99/year, often $18.99/year ([Bearable pricing][bearable]) |
| Finch | The pet, goals, check-ins | More exercises, journal prompts, cosmetic shop items | about $39.99–69.99/year ([App Store][finch], [Bustle][finch-review]) |
| Reflectly | Mood tracking, basic prompts | Full prompt library, more insights | $9.99/month, $35.99–59.99/year ([Adapty paywall library][reflectly]) |
| How We Feel | Everything | None: a nonprofit, funded by donations, with a donate button in the app | Free ([App Store][hwf]) |

What this shows:

- **People pay for understanding, not for logging.** Every app keeps logging free. The paid parts are deeper
  patterns (Bearable's correlations, Daylio's stats and Year in Pixels), reflections (Reflectly's prompts), and
  nice-to-haves (Finch's cosmetics).
- **Reviewers punish thin tiers.** Reflectly's premium is often described as "not much more than free"
  ([Adapty][reflectly]). A tier needs two or three things people actually want, not ten small locks.
- **Kindness to people who can't pay works.** Bearable's "Heroes" let paying users fund free Premium months for
  people who ask, with no eligibility test, 50–200 gifted subscriptions a month ([Bearable Heroes FAQ][heroes],
  [sponsored subscriptions][bearable-sponsored]).
- **A donation-only model can work** for a nonprofit with grants (How We Feel), but a solo app with AI costs needs
  something steadier. Donations are a bonus, not the plan.

### Monthly or yearly

RevenueCat's 2025 report (summaries, the report itself is gated): cheap yearly plans keep up to 36% of subscribers
after a year, against 6.7% for pricey monthly plans; health and fitness apps convert trials to paid at a median
39.9%; nearly 30% of yearly plans are cancelled in the first month
([RevenueCat][revenuecat], [launch post][revenuecat-launch]). Yearly is also much cheaper in card fees (see section 5).
So: offer both, show yearly first, keep monthly for people who want to try it.

### Asking without nagging or guilt

The FTC's dark-patterns report names the tricks to avoid: hidden auto-renewal, free trials that quietly become paid,
hard cancellation, and emotional pressure ("confirmshaming") ([FTC, Bringing Dark Patterns to Light][ftc-dark]). The
federal click-to-cancel rule was struck down in July 2025 and the FTC has restarted it, while still suing under
ROSCA; about 20 states have their own auto-renewal laws ([Jones Day, 2026][jonesday], [Nolo][nolo]). For a mood app
the bar should be higher than the law:

- Never ask during a check-in, right after a low mood (1 or 2), or in a notification.
- No streak guilt, countdown timers, fake discounts or "your bees will be sad".
- Ask only where the person has just reached a supporter perk, or once a year on their moodbee anniversary.
  "Not now" hides that prompt for 90 days.
- Cancelling takes two clicks from Settings and never asks why more than once (optional).
- Email a reminder before every yearly renewal.
- No free trial that turns into a charge. Instead, give a one-time free week of supporter perks that just ends.

## 2. What moodbee has today

Read from `main` and `UAT` on 2026-12-23:

- **Check-ins** (`app/api/entries.py`, `MoodEntry`): three a day, mood 1–5, note up to 2,000 characters, tags.
  On `UAT` a check-in can also be public (`is_public`) for What's buzzing.
- **Tags** (`app/api/tags.py`): unlimited, five categories, archive instead of delete.
- **Calendar** (`web/pages/calendar.html`): each day's moods, note on hover.
- **Insights** (`app/api/insights.py`): 30, 90 or 365 days; tag effects (days with vs. without), weather links
  (temperature correlation, conditions), weekday averages, note keywords.
- **AI summary** (`app/ai_summary.py`): opt-in, last 30 days only, one per user per day, a site-wide cap
  (`AI_SUMMARY_DAILY_CAP`, default 50). Each summary is a paid Claude API call, so this is moodbee's only running cost
  per user.
- **Account** (`app/api/account.py`): area for weather, time zone, JSON export of everything, delete account.
- **On `UAT` from other sessions**: community trends (`app/api/community.py`), What's buzzing map
  (`app/api/buzzing.py`), a dashboard (`app/api/dashboard.py`), a setting to turn animations off.
- **No** billing, no privacy policy or terms page (the About page has a "Your data" section), no email beyond
  sign-in codes.

## 3. The supporter tier

### Perks (recommended, in order of value)

| # | Perk | Builds on | Size | Why people would pay |
|---|---|---|---|---|
| P1 | **More AI reflections**: everyone who opts in keeps one a day covering the last 30 days, as today; supporters also choose the period (last 7, 30 or 90 days) and get an automatic weekly reflection waiting each Monday | `app/ai_summary.py`, `AiSummary.period`, Insights page | M | The most personal feature, and the one that costs money to run. Reflectly and Bearable charge for exactly this kind of insight. It also makes the price honest: supporters cover the AI bill |
| P2 | **Deeper patterns**: tag combinations ("coffee + slept badly"), mood by time of day per tag, this month vs. last month, a tag's effect on the next day | `build_insights` and `tag_effects` in `app/api/insights.py` | M | Bearable's paid "Impacts" tab is this. People who log daily want to know *why* |
| P3 | **Year in bees**: a one-page, shareable-only-if-you-choose year view (a grid of 365 small faces) and a year-end recap | Calendar page, Insights 365-day range | M | Daylio's Year in Pixels is its best-known paid feature. A natural yearly-renewal moment |
| P4 | **Printable report** for a doctor or therapist: chosen period, mood chart, top tags, optional notes, as a print-ready page (browser "Save as PDF") | Insights data, export route | M | Daylio and Bearable both sell this. The raw data export stays free, this is the nicely laid-out version |
| P5 | **Honey themes**: a few colour themes and a supporter bee in the header | `css/base.css` custom properties, `js/layout.js` | S | Finch shows that small, kind cosmetics sell. Cheap to build. New mood-face sets would need Adrian Ortiz's art and his OK |
| P6 | **Supporter thanks**: a small badge in Settings, an optional first name (or nickname) on the About page's thank-you list, early access to new features | Settings and About pages | S | Many people pay just to keep a small app alive. This says thank you without making them public |

Decided (2026-12-23): the free AI limit stays as it is, one summary a day of the last 30 days. Nothing is taken
away from free users. AI stays opt-in and the page keeps saying where notes go.

Rules for every perk:

- Perks are checked on the server, never only hidden in the page.
- A perk never changes what is public. Supporters get no bigger presence on What's buzzing or Community trends.
- When a supporter stops paying, nothing they made is deleted: past AI reflections, reports and themes they saved
  stay readable, only new ones stop.

### Never paywalled

All of these stay free forever, and the plan's code must not gate them:

- Check-ins: all three a day, every mood, notes, unlimited tags, editing past days.
- Calendar with notes.
- Insights as they are today: tag effects, weather links, weekday averages, keywords, for 30, 90 and 365 days.
- One AI reflection a day of the last 30 days for anyone who opts in, as today (so the feature is never "pay to try").
- Community trends and What's buzzing.
- Data export (JSON, and a CSV when it is added) and deleting the account.
- Installing the app on a phone, and using it on any number of devices.

### Pay what you can (later)

Following Bearable Heroes: a "Can't afford it? Ask for a free supporter month" link on the Supporter page, no
questions asked, granted automatically up to a monthly number paid for by supporters who tick "add a month for
someone else" or by donations. Size M. Phase 5.

## 4. Pricing

Decided (2026-12-23): the user approved these prices.

- **Supporter: $3 a month or $24 a year** (the year is two-thirds of 12 months). Below Daylio ($4.99/$35.99) and
  Bearable ($6.99/$34.99), because moodbee is smaller and the point is support, not profit.
- **Founding supporters**: anyone who joins in the first three months after payments go live pays $20 a year
  instead of $24, and keeps that price for as long as they stay subscribed. It is a separate Stripe price; Checkout
  offers it in place of the $24 yearly price until `FOUNDING_UNTIL` (a date in config, three months after launch).
  Someone who cancels and comes back later pays the price of the day.
- **No lifetime price at first.** Each AI reflection costs money every time, so a one-off payment for ongoing AI use
  doesn't add up. Revisit once real AI costs per supporter are known from `AiSummary` counts and the Anthropic usage
  page. If added, it could cover every perk except P1.
- **US dollars only**: payments launch in the US only (section 5), so one USD price per plan.
- **Check the numbers**: before launch, take the token use per summary from real calls and current Claude prices from
  Anthropic's pricing page, and make sure a supporter making the most AI reflections still costs less than $3 a month.
  If not, limit the 90-day period or switch summaries to a cheaper model. The free limit stays.

## 5. Payments provider

### Supporter tier: Stripe Checkout + Customer Portal

Recommended. Stripe-hosted Checkout for paying, the Stripe Customer Portal for changing card, switching
monthly/yearly and cancelling. moodbee never sees card details, and no Stripe script runs on moodbee's own pages
(we redirect to Stripe's page instead of embedding Stripe.js), so the "no third-party scripts" promise holds.

| Option | Fees | Who handles sales tax/VAT | Fees on $3/month | Fees on $24/year |
|---|---|---|---|---|
| Stripe + Managed Payments (Stripe is merchant of record) | card 2.9% + 30¢, Billing 0.7%, plus 3.5% | Stripe, worldwide | about $0.51 (17%) | about $2.00 (8%) |
| **Stripe alone, with Stripe Tax** (chosen) | card 2.9% + 30¢, Billing 0.7%, Tax 0.5% | moodbee registers and files; Stripe Tax calculates and collects | about $0.42 (14%) | about $1.28 (5%) |
| Lemon Squeezy (merchant of record, owned by Stripe) | about 5% + 50¢ | Lemon Squeezy | about $0.65 (22%) | about $1.70 (7%) |

Sources: [Stripe pricing][stripe-pricing], [Stripe Billing pricing][stripe-billing], [Stripe Tax pricing][stripe-tax],
[Stripe Managed Payments pricing][stripe-mp], [Managed Payments help][stripe-mp-help]; Lemon Squeezy's rate is from
reviews, not its own page, and it was bought by Stripe in 2024 ([TechCrunch][ls-tc], [Lemon Squeezy blog][ls-blog]).
International cards add 1.5% and currency conversion 1% on plain Stripe ([Stripe pricing][stripe-pricing]).

**Decided (2026-12-23): payments launch in the US only, with plain Stripe and Stripe Tax.** The free app stays open
to everyone, worldwide; only paying (the supporter tier and donations) is limited to US billing addresses.

Why: the EU, the UK and many other countries charge VAT on digital subscriptions sold to their residents from the
first sale by a foreign seller, and a solo developer can't register in all of them. Selling only to the US avoids
EU and UK VAT entirely, and plain Stripe is the cheapest option (about $0.42 on $3, $1.28 on $24).

US sales tax:

- **One-time check, before launch:** does the user's home state tax digital subscriptions of this kind (an online
  service, sometimes called SaaS or a "digital automated service")? States differ a lot. If it does, register there
  and add that one registration in Stripe Tax, so Stripe calculates and collects it at Checkout. If it doesn't,
  no registration is needed yet. Confirm with the state's revenue department or an accountant.
- **No other state at first.** A seller only owes another state's sales tax after passing that state's "economic
  nexus" threshold, in most states around $100,000 of sales a year, in some also a number of transactions. A $24
  subscription is far below that.
- **Turn on Stripe Tax threshold monitoring**, which tracks sales per state and warns when moodbee nears a
  threshold. Register in a state only when Stripe warns.
- Donations unlock nothing, so they are gifts rather than sales; ask the accountant to confirm they need no sales
  tax, and leave tax off the donation link unless told otherwise.

Limiting payments to the US:

- Checkout requires a billing address (`billing_address_collection: "required"`), and Stripe Tax needs it anyway.
- Stripe Checkout has no plain "billing country" filter, so moodbee enforces it twice: a Stripe Radar rule blocking
  cards and billing addresses outside the US (check at setup which rules the account's Radar plan allows), and a
  server check in the webhook: a completed Checkout whose billing country isn't `US` is cancelled and refunded at
  once, with a kind email saying the tier isn't available there yet.
- The same applies to the donation Payment Link.
- moodbee doesn't guess anyone's country from their IP. The Supporter page just says "Supporter is available in the
  US for now. Everything free works everywhere."

Expanding to other countries later is its own phase (section 7): most likely by switching to a merchant of record
(Stripe Managed Payments, or Lemon Squeezy or Paddle), which collects and files VAT for moodbee, or, for one or two
countries only, registering there through Stripe Tax.

The fees show why yearly should be the default choice on the page: the 30¢ per charge eats 10% of a $3 payment, but
about 1% of a $24 one.

### Donations

- **First (phase 0, no code): a Stripe Payment Link** for a one-off gift, amount chosen by the giver, from the same
  Stripe account, limited to US billing addresses like the tier (section 5). Card fees only (2.9% + 30¢).
  Ko-fi (0% Ko-fi fee on one-off tips, processor fees only, [Ko-fi help][kofi]) was the alternative, but it is a
  second account and can't be held to US-only the same way, so it is left out for now.
- **GitHub Sponsors** suits the public repo for developers: no GitHub fee from personal accounts, up to 6% from
  organisations ([GitHub docs][ghs]). Add a `FUNDING.yml` link, not a place for everyday users.
- Gifts to moodbee are **not** charitable donations and not tax-deductible; the page must say so.

Where donations show (all quiet links, never pop-ups):

- About page: a short "Keep moodbee buzzing" section next to the credits.
- Settings, "Support moodbee" section, below the supporter tier.
- The page footer, a small "Support" link.
- After the year-end "Year in bees" recap, once.
- Never on Today, after a low mood, or in a notification.

How donations differ from the tier: a donation is a thank-you that unlocks nothing and doesn't renew. The tier is a
subscription with perks. Someone who wants to give $50 once shouldn't have to subscribe, and someone who wants the
perks shouldn't have to "donate". Donations are not linked to accounts (no table, no perks), which keeps them simple.

### Store apps (later)

When the Capacitor apps ship: on Apple's US storefront apps may now link out to the web to pay; outside the US,
digital purchases inside the app must use Apple's in-app purchase ([MacRumors, May 2025][apple-links],
[TechCrunch][apple-tc]). Apple's Small Business Program takes 15% ([Apple][apple-sbp]). Plan: buying happens on the
website; the apps read supporter status from the shared account; outside the US the apps show no buy button or link
(supporter perks still work for people who joined on the web). Check Google Play's billing rules at the time too.
Store in-app purchase (for example through RevenueCat) is a later decision.

## 6. Code changes

Files marked **shared** need the leader's OK before a worker touches them (see CLAUDE.md).

### Data model (`app/models.py`, shared; one migration)

```python
class Subscription(db.Model):          # one row per user who has ever subscribed
    __tablename__ = "subscription"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = _user_fk()  # unique, cascades on delete like every per-user table
    provider: Mapped[str]              # "stripe" (later "apple", "google")
    customer_id: Mapped[str]           # Stripe customer, cus_...
    subscription_id: Mapped[str | None]# sub_..., unique
    price_id: Mapped[str | None]       # which price (monthly, yearly, founding)
    status: Mapped[str]                # Stripe's status: active, trialing, past_due, canceled, unpaid, ...
    current_period_end: Mapped[datetime | None]
    cancel_at_period_end: Mapped[bool]
    updated_at: Mapped[datetime]

class BillingEvent(db.Model):          # webhook events already handled, so a resent event is ignored
    __tablename__ = "billing_event"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)   # Stripe event id, evt_...
    received_at: Mapped[datetime]
```

Plus `User.gifted_supporter_until` (date, nullable) for free weeks and pay-what-you-can months, and
`User.supporter_prompt_hidden_until` for "Not now". `User.to_dict()` gets
`"supporter": {"active": bool, "plan": "month"|"year"|None, "renews_at": ..., "cancels_at": ...}`.

Nothing about mood, notes or tags is sent to Stripe. Stripe gets only the moodbee user id
(`client_reference_id`, metadata) and the email the person types at Checkout.

### Billing module (new `app/billing.py` and `app/api/billing.py`)

- `is_supporter(user) -> bool`: true if a subscription is `active` or `trialing` with `current_period_end` in the
  future, `past_due` for up to 7 days (grace while the card is retried), or `gifted_supporter_until` is today or later.
- `GET /api/billing/status`: supporter state and the prices to show.
- `POST /api/billing/checkout {plan}`: creates a Checkout Session (mode `subscription`, `client_reference_id` = user
  id, existing customer if any, `billing_address_collection: "required"`, automatic tax on, success and cancel URLs
  on moodbee) and returns its URL. `@login_required`,
  rate-limited.
- `POST /api/billing/portal`: creates a Customer Portal session and returns its URL.
- `POST /api/billing/webhook`: checks the `Stripe-Signature` header with `STRIPE_WEBHOOK_SECRET`, ignores event ids
  already in `billing_event`, and updates `subscription` on `checkout.session.completed`,
  `customer.subscription.created/updated/deleted`, `invoice.paid` and `invoice.payment_failed`. Returns 200 fast.
  It reads the subscription back from Stripe rather than trusting event order. If the Checkout's billing country
  isn't in `BILLING_COUNTRIES`, it cancels the subscription, refunds the charge and doesn't grant the perks.
- After Checkout, the success page also calls `GET /api/billing/status?session_id=...`, which fetches the session from
  Stripe, so the perk works at once even if the webhook is late (Render's free plan sleeps; Stripe retries webhooks
  for days, but the person is waiting now).
- Config in `app/config.py`: `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_PRICE_MONTH`, `STRIPE_PRICE_YEAR`,
  `STRIPE_PRICE_FOUNDING`, `FOUNDING_UNTIL`, `BILLING_COUNTRIES` (default `US`), `BILLING_ENABLED` (off by default). All from `data/.env`; test-mode keys on UAT, live keys
  only on production. The user types the keys.
- `app/security.py` (shared): the webhook route must skip the CSRF and JSON checks; its signature is its protection.
- `requirements.txt`: the `stripe` package. Tests use Stripe's signed test payloads built locally (no network), like
  `ANTHROPIC_CLIENT_FACTORY` for the AI tests: `app.config["STRIPE_CLIENT_FACTORY"]`.

### Feature gating

- One helper, `app/billing.py: requires_supporter(feature)` returning a 402-style JSON error
  `{"error": ..., "code": "supporter_only"}` so pages can show the gentle prompt instead of a failure.
- `app/ai_summary.py`: `status()` and `generate()` accept a period (7, 30 or 90 days) only from supporters
  (free users always get 30 days, one a day, as today; reason codes `daily_limit`/`site_cap` unchanged). A scheduled
  job writes supporters' Monday reflection, on top of their one a day. Supporters' summaries count against the site cap
  too, but the cap can be raised as income allows.
- `app/api/insights.py`: new P2 sections are only computed for supporters; the existing sections never check.
- Tests: one test per perk for both a free and a supporter account, plus a test that every "never paywalled" route
  works for a free account.

### Account deletion and export (`app/api/account.py`)

- Deleting the account cancels any Stripe subscription first (immediately, no refund prompt), then deletes the row.
  Stripe keeps its own payment records for tax law; the privacy policy says so.
- The export includes the `subscription` row (status, plan, dates), never Stripe secrets.

### Pages

- New `web/pages/supporter.html` (+ css, js): what the tier gives, both prices with yearly first, what stays free,
  "Cancel any time in two clicks", "Available in the US for now", the donation link, and later the pay-what-you-can link.
- Settings (`web/pages/settings.html`): a "Support moodbee" section: status, renewal date, "Manage or cancel"
  (portal), donation link.
- Insights: where a supporter perk would appear (new AI period choices, P2 cards), a single soft card: what it is,
  "Become a supporter", "Not now".
- About: "Keep moodbee buzzing" with the donation link and the supporters' thank-you list.
- Header (`js/layout.js`, shared): a small supporter bee for supporters only.
- Success and cancel return pages (or states of `supporter.html`).

### Privacy policy and terms

Both pages are needed before taking money, and Stripe Checkout links to them. Payments are US-only, but the free app
is open worldwide, so the privacy work doesn't shrink: GDPR (and the UK's version) can still apply to free users in
Europe, and Washington's My Health My Data Act and the FTC's Health Breach Notification Rule cover mood data whoever
pays. The consent wording for AI reflections and the privacy policy stay as planned.

- New `web/pages/privacy.html`: what moodbee stores, that payments go through Stripe (US only) and what Stripe gets (email, payment details, country, no mood data), that AI reflections send notes to
  Anthropic only when turned on, no ads, no trackers, how to export and delete, how long Stripe keeps records.
- New `web/pages/terms.html`: what the tier includes and that perks can change (with notice), price and renewal,
  how to cancel, that paying is open to US billing addresses only, refunds (suggest: any charge refunded on request
  within 14 days), that donations unlock nothing and are not tax-deductible, that moodbee is not
  medical care.
- About page "Your data" links to the privacy policy.
- Have a lawyer or a reputable template service check both before launch; this plan is not legal advice.

### Emails (`app/mail.py`)

Payment receipts come from Stripe. moodbee sends one email of its own: a reminder 7 days before a yearly renewal,
with the price and a link to cancel. Monthly renewals get none (Stripe's receipt is enough).

## 7. Rollout

Each phase goes to `UAT` first, with Stripe in test mode, then to production when the user approves.

| Phase | What | Who | Size |
|---|---|---|---|
| 0 | Donation link (Stripe Payment Link, US-only) on About and Settings. No code beyond the links | User opens the account; a small page change | S |
| 1 | Privacy policy and terms pages | Worker; user approves the wording | S |
| 2 | Data model, billing module, webhook, gating helper, tests, behind `BILLING_ENABLED` (off) | Worker; leader approves the `models.py` and `security.py` changes | M |
| 3 | Supporter page, Settings section, first perks: P1 (AI), P5 (themes), P6 (thanks). Stripe test mode on UAT, end to end | Worker(s) | M |
| 4 | Turn on live payments with founding prices. User enters live keys, sets prices, approves the release | User + leader | S |
| 5 | P2 (deeper patterns), P3 (year in bees, before the year end), P4 (printable report), yearly renewal email, pay what you can | Workers in parallel (different files) | M each |
| 6 | Store apps: hide buy buttons outside the US, read status from the account; decide on in-app purchase | With the Capacitor work | M |
| 7 | Payments outside the US: pick a merchant of record (Stripe Managed Payments, Lemon Squeezy or Paddle) or register in chosen countries with Stripe Tax; local-currency prices; widen `BILLING_COUNTRIES`; terms add the EU/UK 14-day right to cancel | User decides; worker | M |

Before phase 4: the home-state sales tax check (section 5), Stripe Tax threshold monitoring on, the US-only Radar
rule tested, Render's paid plan and database (free databases are deleted after 30 days), the security review
extended to the billing routes (webhook signature, no secrets in logs, rate limits on checkout), and the user's
approval of prices, terms and accounts.

## 8. Decisions for the user

1. ~~Free AI limit~~ Decided: free stays one a day of the last 30 days (section 3, P1).
2. ~~Price~~ Decided: $3 a month, $24 a year, $20 a year for founding supporters who join in the first three months (section 4).
3. ~~Provider~~ Decided: plain Stripe with Stripe Tax, payments US-only at launch (section 5).
4. ~~Donations~~ Decided with 3: a Stripe Payment Link, US-only.
5. Whether to offer pay-what-you-can supporter months (phase 5).

[mozilla]: https://www.mozillafoundation.org/en/blog/shady-mental-health-apps-inch-toward-privacy-and-security-improvements-but-many-still-siphon-personal-data/
[daylio]: https://apps.apple.com/us/app/daylio-journal-mood-tracker/id1194023242
[daylio-review]: https://www.choosingtherapy.com/daylio-app-review/
[bearable]: https://bearable.app/pricing
[heroes]: https://bearable.app/bearable-heroes/bearable-heroes-faq/
[bearable-sponsored]: https://bearable.app/support/account-subscription/sponsored-subscriptions/
[finch]: https://apps.apple.com/app/id1528595748
[finch-review]: https://www.bustle.com/wellness/finch-app-review-features-price
[reflectly]: https://adapty.io/paywall-library/reflectly/
[hwf]: https://apps.apple.com/us/app/-/id1562706384
[revenuecat]: https://www.revenuecat.com/state-of-subscription-apps-2025
[revenuecat-launch]: https://www.revenuecat.com/blog/company/the-state-of-subscription-apps-2025-launch/
[ftc-dark]: https://www.ftc.gov/system/files/ftc_gov/pdf/P214800%20Dark%20Patterns%20Report%209.14.2022%20-%20FINAL.pdf
[jonesday]: https://www.jonesday.com/en/insights/2026/05/ftc-revives-clicktocancel-rule-new-risks-for-subscription-businesses
[nolo]: https://www.nolo.com/legal-encyclopedia/what-is-the-ftc-click-to-cancel-rule.html
[stripe-pricing]: https://stripe.com/pricing
[stripe-billing]: https://stripe.com/billing/pricing
[stripe-tax]: https://support.stripe.com/questions/understanding-stripe-tax-pay-as-you-go-pricing
[stripe-mp]: https://stripe.com/managed-payments/pricing
[stripe-mp-help]: https://support.stripe.com/questions/managed-payments-pricing
[ls-tc]: https://techcrunch.com/2024/07/26/stripe-acquires-payment-processing-startup-lemon-squeezy/
[ls-blog]: https://lemonsqueezy.com/blog/stripe-acquires-lemon-squeezy
[kofi]: https://help.ko-fi.com/hc/en-us/articles/360002506494-Does-Ko-fi-take-a-fee
[ghs]: https://docs.github.com/en/sponsors/sponsoring-open-source-contributors/about-sponsorships-fees-and-taxes
[apple-links]: https://www.macrumors.com/2025/05/01/apple-updates-u-s-app-review-guidelines-epic/
[apple-tc]: https://techcrunch.com/2025/05/02/apple-changes-us-app-store-rules-to-let-apps-redirect-users-to-their-own-websites-for-payments
[apple-sbp]: https://developer.apple.com/app-store/small-business-program/
