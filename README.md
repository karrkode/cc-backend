# Chi Culture Crew API

FastAPI + PostgreSQL backend for chiculturecrew.com: events, venues, accounts, event
submissions with admin review, event discovery, culture crews, each user's plans and "I've been"
list with optional photos (checked by Amazon Rekognition, then approved by people), and issue reports.

The site itself (a static page) is a separate repo, **cc-site**
(github.com/karrkode/cultures-crew-app). The two only meet at this API: the page calls
`api.chiculturecrew.com` from the browser. Each repo deploys on its own.

This code started in cc-site's `backend/` folder and was moved here with its history
(`git subtree split`); see the merge commit that brought it in.

## How work flows

Work is planned in Jira (project **CC** at chiculturecrew.atlassian.net), and GitHub for Jira
links code to issues by their key:

- **Branch:** `CC-123-short-description`
- **Commits:** start with the key, e.g. `CC-123: Add publish_at to events`
- **Pull request** into `main`. CI runs the tests on SQLite and Postgres, checks the Terraform
  formatting and validity, and checks the server scripts parse.
- **Merge.** CI builds the arm64 image, pushes it to ECR tagged with the commit, deploys it to
  the server through SSM, and checks `https://api.chiculturecrew.com/health`. The deploy appears
  on the Jira issue under *Deployments*.

The deploy job assumes an AWS role through OIDC; there are no AWS keys in GitHub. Only the
`production` environment may assume it, and only `main` may use that environment.
Infrastructure (`infra/`) is planned and applied by hand; see `infra/README.md`.

## Run it locally

Needs Docker Desktop.

```
docker compose up --build -d                                  # Postgres + API, migrations run on start
docker compose run --rm api python -m scripts.seed            # load seed/events.json (safe to re-run)
```

- API: http://localhost:8000
- Interactive docs (try every endpoint): http://localhost:8000/docs (local only: `/docs`, `/redoc` and `/openapi.json` are off when `ENV=prod`)

To run the whole site locally, clone cc-site next to this repo (`../cc-site`) and add the
`web` profile; the page is then on http://localhost:4173:

```
docker compose --profile web up --build -d
FRONTEND_DIR=/path/to/cc-site/public docker compose --profile web up -d   # cc-site somewhere else
```

The page finds the API by itself (`localhost:8000` when opened from localhost,
`api.<its own domain>` anywhere else), so nothing needs configuring.

### Test accounts

The local stack comes with two accounts ready to use, so both sides of a feature can be tried
(for example, submit an event as the user, then review it as the admin):

| Sign in as | Password | Role | Name | Use it for |
|---|---|---|---|---|
| `admin@example.com` | `local-admin-only` | admin | Local Admin | the review queue, publishing now or later, admin-only details, the plan dolphins |
| `user@example.com` | `local-user-only` | user | Local User | everything a regular visitor can do: submit (pending review), "I've been", profile |

- **Always there:** `scripts/dev_users.py` runs every time the API container starts. It creates
  each account, or puts back its password, role and confirmed email if they were changed (making
  the test user an admin to try something is undone on the next start), so they survive
  database wipes.
- **Local only:** the logins are in `docker-compose.yml` (`DEV_ADMIN_*`, `DEV_USER_*`), which
  production never uses, and the script refuses to run unless `ENV=local`.
- **Both count as confirmed,** since local email is never really sent.
- Any other account you register locally is ordinary data: it lasts until the database is wiped.

**Ready-made culture crews (CC-74).** The same script makes three crews and seven more members.
The members sign in with the test user's password (`local-user-only`). The admin is in all three and owns
one, so both an owner's and a member's view can be tried. The test user is in none, so joining from an
invite link can be tried too.

| Crew | Owner | Members |
|---|---|---|
| Thursday Theater | Local Admin | Maya Chen, Jordan Reyes, Priya Patel, Marcus Bell |
| The Visual Gaze | Priya Patel | Local Admin, Lena Fischer, Rosa Alvarez |
| Laughin Times | Sam Okafor | Local Admin, Jordan Reyes, Marcus Bell, Rosa Alvarez |

The members' logins are `maya@`, `jordan@`, `priya@`, `sam@`, `lena@`, `marcus@` and `rosa@example.com`.
A missing crew is made again, and anyone listed who left is put back, on the next start; members you add
yourself are left alone. Sam has also invited the test user to Laughin Times by email (CC-59), so signing in
as the test user shows the invite notice; it comes back on each start until the test user joins.

**Photos and approvers locally (CC-76, CC-91).** "I've been" photos are stored in a folder inside the API
container (`/tmp/culture-crew-photos`; a rebuild empties it), and nothing is sent to Amazon Rekognition, so
no photo is ever refused or blurred locally. The local admin can approve photos (admins always can) on
Review → Photo approvals; to try the approver offer, use Review → Members and sign in as the member. You
can't approve your own photo, so add one as the test user or a crew member and approve it as the admin. In
production photos go to the private S3 bucket `chiculturecrew-went-photos` (`infra/aws/photos.tf`) and are
checked first (`PHOTO_BACKEND`, `PHOTO_CHECKER`, `PHOTO_BUCKET`, `PHOTO_REGION` and `PHOTO_DIR` override
this; production needs none of them set).
CC-197: the server decodes every photo and saves it again as a JPEG (longest side 1600 px, at most 12 megapixels
in), turned upright and with no location, camera details or colour profile; Rekognition sees and the store keeps only
that copy. A member's photo count is taken under a per-member lock, and a check is recorded (`photo_checks`) before
Rekognition is called, so parallel uploads can't pass 10 a day. A Rekognition outage doesn't count; a refused,
failed or stored check does. Photos stored before CC-197 keep their metadata.

**Email locally.** Signing up, changing your email, "Forgot password?" and inviting to a crew by email send emails,
some with single-use links. The local stack never really sends them: each one is written to the API log,
link included. To open one, copy its link from:

```
docker compose logs api | grep -A12 "Email to"
```

In production the API sends through Amazon SES (`EMAIL_BACKEND=ses`; the SES setup is in
`infra/aws/ses.tf`). With no `EMAIL_BACKEND` set, production skips emails rather than logging
their links. People must confirm their address before submitting events, reading from a link, sharing a take,
sending a photo, reporting an issue or seeing crew invites by email (`REQUIRE_VERIFIED_EMAIL`): on in production by default, off locally. Admins are never held up.

To make your own account an admin instead, register through `/docs` (POST /auth/register), then:

```
docker compose run --rm api python -m scripts.make_admin you@example.com
```

## The old Google Sheet (retired)

Until October 2026 the events started life in a Google Sheet, and a nightly job copied it into the
database. That sync was retired in CC-72, after one final run on Oct 20, 2026. The sheet stays
up as a read-only archive; the site never reads it.

- Every event is now managed on the site: Submit, Review, Found events (event discovery) and
  the edit form. Edits to the old sheet events stick.
- Old sheet events keep the sheet's id in `source_id`, so share links from the old site still work.
- `seed/events.json` is a saved copy of the sheet. `scripts/seed.py` (with `app/seeding.py`) loads it
  into an empty local database; production never runs it.
- The `sheet_syncs` table keeps the sync's run history; nothing writes to it.

## Tests

```
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest                         # in-memory SQLite, nothing else needed
TEST_DATABASE_URL=postgresql+psycopg://culture:culture@localhost:5432/culture_test .venv/bin/pytest
```

The Postgres run also checks that the Alembic migrations produce exactly the schema
in `app/models.py`. (Create the test database once with
`docker compose exec db psql -U culture -c "create database culture_test"`.)

### Changing a dependency (CC-194)

`requirements.txt` and `requirements-dev.txt` are generated, with a hash for every package, and the image and CI
install them with `--require-hashes`. To change one: edit `requirements.in` (or `requirements-dev.in`), then lock
inside the pinned base image so the result matches the image: `docker run --rm -v "$PWD":/w -w /w python:3.14-slim@<digest from the Dockerfile> sh -c 'pip install pip-tools==7.6.2 && pip-compile --generate-hashes --allow-unsafe --strip-extras -o requirements.txt requirements.in && pip-compile --generate-hashes --allow-unsafe --strip-extras -o requirements-dev.txt requirements-dev.in'`.
Commit the `.in` and `.txt` files together.

### Database users (CC-200)

The local API connects as `culture_app` (rows only) and migrations run as the owner `culture`, in the same
`docker-entrypoint.sh` step (`scripts/migrate.py`). Both passwords in `docker-compose.yml` are local throwaway
values. Scripts that change the schema must be migrations, because the API's role can't do it.

## Changing the schema

Edit `app/models.py`, then with the database running:

```
.venv/bin/alembic revision --autogenerate -m "what changed"
```

Read the generated file in `alembic/versions/` before committing it. The container
applies new migrations when it starts.

## Endpoints

| | Endpoint | Who |
|---|---|---|
| Auth | `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/logout-everywhere`; `GET`/`PATCH /auth/me` (includes `can_approve`, `approver_offered`) | anyone / signed in |
| Events | `GET /events` (filters: `q`, `area`, `region`, `hood`, `category` (CC-125: one of the five; an opera is under Music and Theater), `from`, `to`, `max_price` (uses a venue's standard cost when the event has no price), `include_past`, `sort`, `limit`, `offset`), `GET /events/{id}` (with `takes`, members' shared journal entries, CC-112, and `show_run`, CC-301: every show of its Show Run as `[{date, time, end_time}]`, past ones too, `time` "" when not posted; lists leave it out; `schedule.dates` holds the upcoming shows, up to 500, and `schedule.dates_from` says where they came from: `event` (an exact Show Run a person saved: the event is on those dates only), `found` (sourcing's, behaving as before: its weekly pattern fills the gaps) or `""`; legacy `run_dates`: the timed shows of an exact Show Run, kept for the old site), `GET /events/{id}/calendar.ics?date=&time=` (CC-170: that day as a calendar file; CC-264: `time` is the show you chose, else the day's first), `/events/facets`, `/events/lookup` | anyone |
| | `POST /events` (always pending for users, or rejected when an auto-reject rule matches; admins choose `publish`: `now`, `later` with `publish_at`, or `review`; optional `weekly` show days and `weeks` of the month) | signed in |
| | `POST /events/from-link` (CC-124: `{url}` → a draft for the Suggest form, saves nothing: the page's event data first, Claude only when it has none and within the discovery budget, reading the one event with a 12 s limit and no retry (CC-214); public http(s) hosts only; 4 a minute and 30 a day per member; 422 with a message when it can't be read) | signed in |
| | `PATCH /events/{id}` (CC-301: `show_run`, up to 500 `{date, time, end_time}`, replaces the whole Show Run; not empty, it sets `begin_date`/`end_date` to the first and last show, `open_run` false, `weekly`/`weeks` `{}`; `[]` removes it; a new past day is a 422, a day it already had is fine; max 6 shows a day, an untimed show alone on its day; not together with the legacy `run_dates`, which writes the same shows, timed only), `DELETE /events/{id}` (deletes its photos too) | admin |
| Review | `GET /admin/events?status=pending`, `GET /admin/events/scheduled`, `GET /admin/events/other-types` (CC-125: types outside the three), `GET /admin/events/removed` (CC-133: withdrawn when Comedy and Educational went; bring one back with `PATCH /events/{id}` and a category), `POST /admin/events/{id}/approve` (publishes now), `/reject`; auto-reject rules: `GET`/`POST /admin/submission-rules`, `DELETE /admin/submission-rules/{id}`, and what they caught: `GET /admin/events?status=rejected&caught=true` | admin |
| Venue suggestions | CC-209: `POST /venue-suggestions` (`{url, venue_name?, note?}`: a venue's calendar link; public http(s) hosts only, checked like any outgoing fetch and never fetched here; 5 a day per member; 409 when a source already reads it or a suggestion for it waits), `GET /venue-suggestions/mine` | signed in, confirmed email to send |
| | `GET /admin/venue-suggestions?status_=pending\|accepted\|declined\|all` (pending ones come ranked by `same_site`, the distinct members who suggested that site: CC-210), `POST /admin/venue-suggestions/{id}/accept` (`{name?, kind?, venue_id?}`: adds a discovery source that reads the link, due at the next run) and `/decline` (`{reason?}`, which the member sees). Members are never credited publicly | admin |
| Discovery | `/admin/discovery/sources` (CC-221: each source also gives its grid numbers: `label`, `state`, `size`, `events_year`, `found`, `approved`, `website`; CC-133: `DELETE /admin/discovery/sources/{id}` deletes one, keeping what it found), `/items` (`show=needs` for events missing a date or show days), `/items/{id}/approve`, `/reject`, `/accept`, `/dismiss`, `/rules`, `/budget` | admin |
| Venues | `GET /venues` (only accepted, unhidden venues; admins also get pending and hidden ones, CC-188, CC-219), `POST /venues` (the street, city and ZIP are required, CC-218), `POST /venues/from-event` (a new venue while editing an event, no address); `GET /venues/manage`, `PATCH /venues/{id}` (hours, show times, standard cost, website, address), merge, delete, `POST /venues/{id}/hide` and `/unhide` (CC-219); `GET /venues/website-suggestions`, `POST /venues/{id}/website` (confirm), `POST /venues/{id}/website/dismiss` (CC-213); `GET /venues/address-suggestions`, `POST /venues/{id}/address` (confirm), `POST /venues/{id}/address/dismiss` (CC-218); `GET /admin/out-of-town` (CC-217: the venues, event ids and active sources left to clean up; the Venues page deletes with `DELETE /events/{id}` and `DELETE /venues/{id}`) | anyone / admin |
| Me | `GET /me/attended`, `PUT`/`DELETE /me/attended/{event_id}`, `PUT`/`DELETE /me/attended/{event_id}/photo` (the body is the photo; 409 if the mark changed while it was saved), `PUT /me/attended/{event_id}/journal`, `PUT /me/attended/{event_id}/share` (CC-112: `{shared, anonymous}`), `/me/plans`, CC-248: `GET`/`POST /me/own-events`, `PUT`/`DELETE /me/own-events/{id}`, `PUT`/`DELETE /me/own-events/{id}/photo` (your own journal events, private; the photo has no approver), `GET`/`POST /me/categories`, `PUT`/`DELETE /me/categories/{id}` (your own categories; deleting one leaves its events uncategorised), `GET /me/submissions`, `/me/issues`, `POST /me/approver` (answer the approver offer) | signed in |
| Crews | `/crews` (your crews with their shared plans and who's been), invites by link and by email, join, leave, members | signed in |
| Date polls (CC-297) | `GET /crews/polls?event_id=&waiting=`, `GET /crews/poll-interest?event_id=` (per crew: members who shared interest, and whether that is more than half, which a poll needs), `GET /crews/poll-ready` (events a majority of your crews shared with no poll yet: the site opens one, `POST .../polls`, once; a crew gets one poll for an event), `GET/POST /crews/{id}/polls`, `PUT .../polls/{id}/answer`, `POST .../lock`, `POST .../cancel`: a crew picks a showtime for a performance. Crew members only (anyone else gets 404); first names, never emails; one open poll per crew per event; 20 polls a day per member. The server checks that options are possible (in the window and the event's dates, upcoming), not that each is a real showtime. **Exhibitions (CC-298, Visual Art with no listed dates):** `poll-ready` says `kind: "hours"`; a member starts the poll with `POST .../polls {kind: "hours", days: [1 to 5 dates]}` (today to 29 days ahead, while it runs, venue not Closed; each day keeps the venue's hours then, 10 AM to 5 PM when unknown); members answer with `PUT .../answer {blocks: [{option_id, start: "13:30"}]}` (half-hours inside that day's hours); best is a range of 1 hour or more with the members free for all of it (`best[].time`/`end`); the leader locks a range with `POST .../lock {option_id, start, end}` | signed in |
| Photos | `GET /photos/{id}?exp&sig` (a link signed for 15 minutes) | anyone with the link |
| Approvals | `GET /approvals?show=waiting\|approved\|rejected`, `POST /approvals/{id}` (approve, or reject with a reason) | approvers and admins |
| Takes | `PUT /admin/takes/{event_id}/{user_id}` (CC-112: `{hidden}` hides a take or unhides it; the journal entry stays) | admin |
| Site health | `GET /admin/health?hours=1\|24\|168\|720` (CC-244: requests, call times, server errors, database checks and non-200s by status, from `app/health.py`) | admin |
| Members | `GET /admin/members`, `POST`/`DELETE /admin/members/{id}/approver` (offer, withdraw or remove) | admin |
| Issues | `POST /issues`; `GET`/`PATCH /admin/issues`; `GET`/`POST /admin/issues/{id}/jira` (CC-241: draft and make its Jira ticket; CC-288: the member's words go in a quote block the server adds), `GET /admin/jira-status?ids=`; `GET /admin/issue-stats?kind=` (CC-245: the Issues dashboard) | signed in / admin |
| Stats | `GET /admin/stats` (includes photo checks and their cost this month), `/admin/stats/events`, `/admin/stats/traffic` (with the join page's visits and sign-ups by source, CC-121); `POST /traffic` | admin / anyone |
| Pages (CC-108) | `GET /e/{id}-{title}` (plain HTML event page, with Event JSON-LD, preview tags and public takes), `/sitemap.xml`, `/robots.txt`. On chiculturecrew.com CloudFront sends these paths here and caches them | anyone |
| Roundups (CC-109) | `GET /chicago/` (the list) and `/chicago/{slug}`: plain HTML pages of live events by rule (this weekend, free and $25 and under, closing in two weeks, by kind, by side of town), served like the event pages. Admins edit each intro with `GET /admin/roundups` and `PUT /admin/roundups/{slug}` | anyone; intros: admins |
| Console (CC-240) | `GET /console/weekly?week=YYYY-MM-DD` (a finished Monday–Sunday week in Chicago time, default the last one: `site_visits` (visitors added up over the days), `new_members`, `event_saves` (plans still in place), `crew_invites` (links made plus invite emails sent), `crew_invite_accepts` (people who joined a crew other than by starting it), `crew_suggestions` (plans shared with a crew; `null` for weeks before shares were dated, migration 0058). Counts only; `null` means not measurable, `0` means none. Only the `X-Console-Key` header opens it: the key is in Parameter Store as `/culture-crew/console-key` (read like the other keys, see `infra/README.md` for setting and replacing it), compared in constant time, never a sign-in; 10 calls a minute per address; a wrong or missing key gets a bare 401 (or 429 over the limit) with no detail, and only after the key is accepted can a bad `week` get a 400 with a short reason; an unset key refuses everyone) | the console's key |
| Ops | `GET /health` (API and database) | anyone |

## How sign-in works

- Passwords are hashed with bcrypt; the plain password is never stored or logged.
- Signing in returns a 15-minute **access token** (JWT) in the response body. The page
  keeps it in memory and sends it as `Authorization: Bearer <token>`.
- It also sets a 30-day **refresh token** in an `HttpOnly`, `SameSite=Lax` cookie
  scoped to `/auth`, so page scripts can't read it. Only its SHA-256 hash is stored.
- `POST /auth/refresh` swaps the cookie for a new access token **and a new refresh
  token** (rotation). A swapped token still works for 30 seconds, so two tabs refreshing
  at the same moment both succeed. If it shows up again after that, it was probably
  copied, so every session for that account is ended.
- Signing out deletes the session's refresh token (and its already-swapped ones).
- The page keeps the access token in a JavaScript variable only, never in localStorage,
  and sends refreshes one at a time.
- A user's role is read from the database on each request, so removing an admin takes
  effect immediately rather than when their token expires.
- Login and register are limited to 10 tries a minute per IP. The counter is in memory,
  which is right for one server; several servers would need a shared store such as Redis.
- CC-191: an account (counted by the email typed, whether or not it exists) gets 10 failed sign-ins in 15
  minutes, then a 429 until the window passes or the password is reset.
- CC-191: a new password (sign-up, reset, change) must not be one of the 10,000 most common
  (`app/data/common-passwords.txt`, see `app/passwords.py`). Passwords already set keep working. A password
  over 72 bytes when signing in or confirming your password is simply incorrect. Changing the password cancels
  unused reset links.
- Request bodies over 1 MB are refused (`app/bodylimit.py`), except a photo upload, which has its own 3 MB limit. Caddy
  stops anything over 4 MB first.
- `POST /traffic` always answers 204, but counts at most 60 pings a minute and 10 new visitors a day per address.

## Layout

```
app/main.py          app, CORS, /health
app/config.py        settings from environment variables
app/models.py        tables (SQLAlchemy)
app/schemas.py       request/response shapes (Pydantic)
app/security.py      bcrypt, JWTs, refresh tokens
app/deps.py          database session, current user, admin and approver checks
app/routers/         auth, events, venues, me, admin, traffic, discovery (sources; found events to review, CC-71), crews (CC-74),
                     issues (CC-84), photos (signed links, CC-76), approvals (approvers and the photo queue, CC-91),
                     console (Growth Console), journal, polls (CC-297), seo, venue_suggestions (CC-209)
app/crewplans.py     plans shared with crews, and who's been (CC-75, CC-93)
app/photos.py        "I've been" photos: re-saved as JPEG (CC-197), Rekognition checks, private storage, signed links, the hourly sweep (CC-76)
app/event_images.py  event photos: normalised to WebP, stored in the event-images bucket, served at /event-images/* (CC-250)
app/health.py        the API's own health numbers for the admin Site health page: request timings and database checks, no CloudWatch (CC-244)
app/seo.py           plain-HTML pages search engines can read: /e/<id>-<title> event pages, sitemap, robots.txt (CC-108)
app/roundups.py      roundup pages at /chicago/<slug> ("free things to do in Chicago"), a rule over live events plus an editable intro (CC-109)
app/pageheaders.py   the CSP and frame headers on the HTML pages the API renders itself (CC-287)
app/mail.py          the site's own emails (confirm, reset, notices, invites, recap), sent by SES or written to the log locally
app/emailcaps.py     every cap on how many emails one address gets or one account causes (CC-184)
app/visibility.py    what the public can see: approved events whose publish time has arrived
app/stats.py         the admin Stats page: sign-ups and member activity by week, members only, totals only (CC-67)
app/consolestats.py  one week of counts for the owner's Growth Console (CC-240)
app/traffic.py       cookie-free traffic counting: daily totals and hashed visitor days (CC-68)
app/picks.py         the owner's picks shown as dolphins on event cards (CC-66)
app/takes.py         takes: a Cultural Journal entry's three words and recommendation, shared on an event's page (CC-112, CC-172)
app/polls.py         crew date polls: options, ticks, the best three, locking one in (CC-297)
app/icsfile.py       "Add to calendar": an event as an .ics file (CC-170)
app/jira.py          a narrow Jira Cloud adapter: an admin turns a member's report into a ticket (CC-241)
app/ratelimit.py     in-memory limiter for login and register, and failed sign-ins per account (CC-191)
app/bodylimit.py     refuses request bodies over 1 MB before they're read (CC-190)
app/autoreject.py    rules that save a member's matching submission as rejected (CC-100)
app/websites.py      venue websites: checked, normalised and suggested, admin only (CC-213)
app/addresses.py     venue street addresses: three fields, public, set by an admin (CC-218)
app/areas.py         which filter area and which side of town a neighborhood belongs to (CC-73)
app/categories.py    the three event categories, and opera as a flag on a Music event (CC-125, CC-133)
app/clock.py         the one clock: Chicago's day, UTC timestamps; tests freeze it (CC-276)
app/csvsafe.py       CSV cells that a spreadsheet reads as data, never a formula (CC-199)
app/db.py            the SQLAlchemy base class and engine setup
app/fromlink.py      suggest an event by its link: read the page, send back a draft (CC-124)
app/venuelink.py     add a venue by its website: read the page, send back a draft (CC-222)
app/venuereview.py   a venue a member's submission adds stays hidden until an event there is approved (CC-188)
app/venuesuggestions.py  members suggest a venue's calendar link; admins accept or decline (CC-209)
app/housekeeping.py  the nightly clean-up of sign-in sessions and emailed links (CC-204)
app/keys.py          one secret per purpose: photo links, visitor hashing, sign-in (CC-204)
app/passwords.py     the common-password check on new passwords (CC-191)
alembic/             migrations
app/seeding.py       loads seed/events.json into a database (local development and tests)
scripts/seed.py      import seed/events.json
seed/events.json     the events from the old Google Sheet site
scripts/make_admin.py
scripts/dolphins.py  turn the plan dolphins on for an account (CC-61)
scripts/discover.py  check event sources that are due (CC-70; hourly on the server), then sweep away photos left behind (CC-76)
scripts/recap.py     the weekly discovery recap email (CC-77; Tuesdays 10 AM; --print to preview)
scripts/fill_venue_hours.py  fill venue hours and show times from what discovery found (CC-78)
scripts/event_images.py  the first event photos (CC-250): upload (make and store them, write the manifest), then apply
seed/event_images_cc250.json  that manifest: event ids, photo keys and where each came from
app/discovery/       event discovery: polite fetching, page text, readers (Art Institute API, Claude Haiku 5.5), rules, holding list and skip rules,
                     what a found event still needs (needs.py: a date, show days; CC-88)
                     CC-320: robots.txt on a separate picture server answering 4xx (not 429) means "no rules"; a 429, 5xx or timeout
                     means "not now"; a picture on the page's own server keeps the page rule (fetch.py, pictures.py)
                     CC-328: a Spektrix Link ticket page (Greenhouse, Lookingglass) is an empty page that JavaScript fills in, so its dates are read
                     from the app's public files instead, with no Claude call (spektrix.py): the page loads webcomponents.spektrix.com and
                     websites/<host, dots as underscores>/config.json on app.spektrix-link.com names the client; an EventAvailability?EventId= page
                     is that show's events/<EventId>.json (cancelled nights left out), any other page is eventsView.json, matched by the show's
                     title. Only app.spektrix-link.com is asked, through the polite fetch; system.spektrix.com is never fetched. A page with no
                     readable text is never sent to Claude ("Its page is blank without JavaScript"). An item already waiting with a dates note gets
                     one more look in the hourly run (check_spektrix, marked by discovered_items.spektrix_looked_at)
scripts/dev_users.py the local test accounts (ENV=local only)
scripts/show_run_report.py  read-only report on the Show Run migration (CC-301): what 0060 copies, and after it the events whose opening or closing differs from their first or last show
scripts/seed_show_run_qa.py  the local "Show Run QA" event, 37 shows, for trying the editor by hand (CC-301; ENV=local only)
tests/
```
