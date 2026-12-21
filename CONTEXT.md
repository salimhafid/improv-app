# CONTEXT.md — complete as-built reference for Improv

Read this first in any new session. It captures how the product is built, how
it operates, and every non-obvious lesson learned. Companion files:
[TODO.md](TODO.md) (open items), [UCBapp.md](UCBapp.md) (generic playbook for
future apps), [ios/README.md](ios/README.md) (app architecture),
[ios/AppStore/metadata.md](ios/AppStore/metadata.md) (listing copy),
[PRIVACY.md](PRIVACY.md) (the App Store privacy policy).

## 2026-12-21: audit of the app and feeds (app 1.9.3, build 37)

A review of security, speed and function. Current behaviour, where it differs
from older sections below:

- **Run order** (`update.yml`): `watcher.py --send-pending` settles the last
  run's alerts → `--ucb --all --park` finds new classes and parks their
  alerts in the state → `publish_static.py` → ONE commit → wait for Pages
  (`tools/wait_for_feed.py`, 5 min cap) → `--send-pending`. An alert goes out
  after its class is in the live feed, and only if the state was committed.
  Record names are a hash of the school and its classes, so sending one again
  gets CloudKit's per-record `CONFLICT` ("record to insert already exists",
  checked in development) and no second push. Only the two send steps see the
  CloudKit key. Ids that leave a listing stay known for 60 days (`gone`).
- **Cadence**: shows 24 h, classes 12 h, both with 6 h of grace (capped at
  half the interval), so GitHub's variable delay can't skip a day. A source
  with nothing published is tried on every run unless it is `may_be_empty`.
- **`docs/shows-v2.json`** (`shows_v2.py`): each production's text once, its
  performances pointing at it; about 158 KB gzipped against 514 KB. The app
  reads it from 1.9.3 and falls back to `shows.json`, which older versions
  and the pipeline's own carry-over still need.
- **Source registry options** (`sources/__init__.py`): `detail_version`
  (raise it to reread every cached detail page once), `detail_overrides`,
  `detail_workers`, `may_be_empty`.
- **Sites that had moved**: UCB's show pages use `<main id="content">` (the
  scraper looked for `#main`, so 93 of 127 shows had no description); Magnet
  artwork is the page header's image, not `og:image`; BCC shows are on
  Crowdwork; WGIS pages are reread when a class's start changes.
- **Dependencies**: CI installs `requirements.lock` (exact versions with
  hashes; the refresh command is at its top), and actions are pinned to
  commits. `requirements.txt` keeps ranges for the local Python 3.9.
- **App**: an unchanged feed is neither decoded nor applied again; talent is
  fetched at most daily; the UCB web view is created on first use; hearted
  shows follow a changed showtime; signing out of UCB keeps iCloud from
  restoring the wallet on that device; the "Just posted" card and its polling
  are gone; listing links from alerts open only on the schools' own hosts.
- **Who can post an alert** (closed 2026-12-21, development and production):
  the default role `_icloud` no longer has Create on `ClassAlert`, so app
  users can't write alert records. The custom role `alert-writer` (Create,
  Read, Write on `ClassAlert`) is assigned to the user the server key writes
  as (on that user's `Users` record in CloudKit Console, per environment).
  Without that role the key gets `ACCESS_DENIED` and all alerts stop, so a
  key created by a different account needs the role on its own user.
  `_world` keeps Read: the app reads a tapped alert's record with it.

## 2026-12-21: the GitHub repository was disabled; this is the redeployment

**Read this before anything below: much of the rest of this file describes
the old deployment and is history.**

- `github.com/salimhafid/improv` was disabled by GitHub staff on 2026-12-21
  at 11:18 UTC "due to a violation of GitHub's terms of service" (no
  specifics given; no notice found by email). Every installed app through
  1.9.1 read its feeds from that repository's raw URLs, which went 404, and
  the class-alert watcher ran there, so alerts stopped.
- The likely causes were the deployment itself: a job that looped and
  re-dispatched itself around the clock (the "class-alert watcher chain"
  and its three kicker crons), up to ~720 state commits a day on an orphan
  branch, and the repository's raw URLs used as a production backend.
- **This repository (`salimhafid/improv-app`) replaces it, at the owner's
  instruction, with a deployment that is ordinary use:**
  - One scheduled workflow, `.github/workflows/update.yml`, twice a day
    (04:17 and 16:17 UTC). It checks for new classes (`watcher.py --ucb
    --all`, state in `state/class-watch.json` on `main`), builds the feeds
    into `docs/`, and makes one commit. Nothing loops, nothing dispatches
    another run, there is no state branch.
  - `docs/` is served by **GitHub Pages** at `https://salimhafid.com/improv-app/`
    (the account's GitHub Pages domain). The app reads `FeedHost.base` in
    `ios/UCBShows/Services/FeedService.swift` — an address on the owner's
    domain, so the files can move hosts without another stranded release.
    The privacy policy is `docs/privacy.md` → `/improv-app/privacy/`.
  - **A bot challenge is final.** `common._request` uses one client profile
    and raises `Challenged` at once on a challenge page, 202, 401, 403 or
    429; it no longer rotates fingerprints to get through. That source keeps
    its last good data until the next run. Expect UCB gaps when ucbcomedy.com
    challenges the runner.
  - Class alerts are checked twice a day, not every two minutes. The first
    run with no state file baselines silently. The alert step is skipped
    until the CloudKit secrets (`CLOUDKIT_KEY_ID`, `CLOUDKIT_KEY_ID_PROD`,
    `CLOUDKIT_PRIVATE_KEY`) exist in this repository; the old ones were
    Actions secrets of the disabled repository and cannot be read back.
  - App **1.9.2 (36)** points at the new address and says "Checked twice a
    day". The uncached GitHub-API read added in 1.8.3 is gone.
- Do **not** reintroduce: a self-dispatching or long-sleeping job, extra
  crons to keep one alive, high-frequency state commits, or retries that
  change the client to get past a block.
- Still open: `sources/annoyance.py` reads ThunderTix's `/reports/calendar`,
  a path their robots.txt disallows. The history of the old repository
  (1,625 commits) exists only in the local clone it was pushed from.

## What this is

**Improv** — a free, native iOS app aggregating live-comedy shows, classes,
and UCB talent across New York, Los Angeles, and Chicago (plus UCB's online
classes). From 1.8 one feature is paid: class alerts, a one-time $9.99
in-app purchase (free for anyone who installed before 1.8).
Zero-cost backend: GitHub Actions scrapes on a cron and commits
static JSON to this repo; the app reads it from GitHub's raw CDN. No server
of ours, no analytics. The only "backend" beyond the repo is Apple's: a
CloudKit public database that the class-alert watcher writes to, iCloud
key-value storage that mirrors the user's own settings, and APNs.

- Repo: **github.com/salimhafid/improv** (public) — this directory.
- App Store: bundle `com.salimhafid.UCBShows`, display name **Improv**,
  team `8FKP6A38FJ`. v1.1 approved and live July 2026; the 1.2, 1.3 and
  1.4 trains closed on approval (2026-08-08, 2026-08-27, and by 2026-09-07
  when App Store Connect showed 1.4 "Ready for Distribution"). Live version
  **1.5 (25)** was verified READY_FOR_DISTRIBUTION on 2026-09-08.
  **1.6 (26)** carried the core class categories and alert defaults update.
  Its signed archive and upload
  succeeded on 2026-09-08 at 21:42 UTC; App Store Connect reports build 26
  VALID (build ID `da247794-2bbd-4ca6-92f5-c3fbf7dd4574`).
  Version **1.6 (26)** was submitted on 2026-09-08 at 21:48:26 UTC and both
  the version and review submission were verified **WAITING_FOR_REVIEW**.
  Release is automatic after approval (`AFTER_APPROVAL`). Version ID:
  `a0beecd9-9a84-4748-a4c6-32e38dfcc2e0`; submission ID:
  `ed477148-5b78-43d4-a963-ada1ab0d0a95`. Release and reviewer notes are in
  `ios/AppStore/whatsnew-1.6.txt` and `ios/AppStore/review-notes-1.6.txt`.
  On 2026-09-17, version **1.6** was verified **READY_FOR_DISTRIBUTION**.
  **1.7 (27)** — notification-delivery diagnostics plus the 2026-10-09
  class-alert fixes (one push per class, taps open the class, foreground
  class-feed refresh) — was uploaded 2026-10-09 and submitted 2026-10-10
  (see TODO.md). As of November 22, **1.8 (30)** is live and the $9.99
  Class Alerts purchase is approved. The signed **1.8.1 (31)** archive
  contains the feed refresh and class alert subscription fixes. See TODO.md
  for its App Store submission status.
- Accounts: none of ours. The app offers an **optional UCB student sign-in**
  (ucbcomedy.com, inside a web view) for reserving free student tickets — see
  "UCB session engine" below and PRIVACY.md.

## System shape

```
Hourly dispatch from the running class watcher, backed by the scrape.yml cron
  → publish_static.py  (LOCAL_STORE_DIR=docs — the checkout IS the state)
      scraper.py    → docs/shows.json    (11 sources; 2,182 shows in the 2026-09-05 feed,
                                          541 of them a frozen Second City carry — see watchlist)
      classes.py    → docs/classes.json  (11 sources incl. ucb_online; 402 classes)
      talent.py     → docs/talent.json   (UCB directory; 1,735 people, 1,585 bios)
  → commits changed feeds (bot commits also keep the cron alive past GitHub's
    60-day-inactivity auto-disable)
  Also dispatched with classes_only=true by the class watcher right after a
  detection (publish_static.py --classes-only → docs/classes.json only).

Class-alert watcher (.github/workflows/class-watch.yml + 3 kicker crons)
  → watcher.py scans UCB every ~2 min (other schools daily), writes one CloudKit
    `ClassAlert` record per new class; devices receive them as pushes via their
    CKQuerySubscriptions (one per school). After a detection it dispatches the
    classes-only feed publish above. State on the orphan branch
    `class-watch-state`. (Section below.)

tests.yml: push to main (ignoring docs/**) → Python unit tests only.
           The Swift harness (./run_tests.sh) runs locally only.

App fetch URLs (default URLSession cache policy → ETag/304 revalidation):
  https://raw.githubusercontent.com/salimhafid/improv/main/docs/shows.json
  …/classes.json  …/talent.json
  …/app-config.json  (TestFlight switch for the Class Alerts purchase;
                      fetched by non-App-Store builds only)
```

The running watcher requests a full publish on startup and hourly thereafter.
GitHub has delayed hourly cron runs by 6–12 hours, so the cron serves as a
backup. The two triggers share the same per-source timestamps. After writing
feeds, the publishing workflow checks that each expected UCB source succeeded
within the past two hours. A failed check marks the run for attention while
preserving the saved listings.

Key pipeline behaviors (aggregation.py shared loop + scraper.py / classes.py /
talent.py):
- **Per-source cadence**: `_SCRAPE_INTERVALS` — UCB New York and Los Angeles hourly, every other
  show source 24h (`scraper.py`); UCB and WGIS class availability refreshes hourly and other class sources daily (`classes.py`),
  except that a source at which the class watcher has detected new classes
  since its last scrape is forced due (see "Feed refresh after a detection");
  each talent group monthly since 2026-12-21 (`talent.py`). All with a 30-minute early-tick
  grace. Sources not due carry last-good data from the previous payload;
  failures carry stale data (flagged `stale: true`) instead of wiping a
  source. Both show and class aggregators run on `aggregation.run_sources()`
  — one loop, not two copies; talent.py mirrors the contract with its own
  per-group loop.
- **A failed source is due on every run**: `carry()` keeps the previous
  `scraped_at`, and once that is `null` (Second City today) the source is
  retried every tick — hourly, now. Second City is a ~91-page crawl, so a
  broken adapter costs ~91 requests/hour until fixed.
- **Empty-scrape guard**: a due fetch that returns 0 items while carry-over
  exists is treated like a failure (stale carry, scraped_at unchanged) — a
  200-OK page parsing to nothing is indistinguishable from a markup change.
  Adapters that KNOW empty is impossible raise instead (ucb page 1,
  annoyance calendar, playground ICS, second_city index/class payload,
  brooklyn_cc link/collection mismatch, any failed magnet month). Crowdwork
  `data: []` does not raise (the aggregator guard covers it).
- **Carried rows are filtered one at a time** (`_filter_carried`): a corrupt
  row drops itself (logged) instead of aborting the whole source's carry.
- **Venue-local today**: upcoming filtering uses `common.local_today(city)`
  everywhere (aggregators AND adapters) — the runner's UTC date is already
  "tomorrow" from 5pm PT, which used to wipe same-night shows from the
  evening builds. `CITY_TZ["Online"]` is America/New_York (UCB schedules
  online classes in Eastern time).
- **Crowdwork shows expand per-performance**: the shared adapter emits one
  item per future date in each show's `dates[]` (90-day cap, slug suffixed
  `/<YYYYMMDDHHMM>`, occurrences deduped on wall-clock time), not just
  `next_date` — a weekly show is ~13 items. Classes take the first future
  date of `[next_date] + dates[]`. Crowdwork `tags` are mostly
  visibility/marketing flags; only a genre allow-list (`_GENRE_TAGS`) becomes
  `comedy_types`, while the class `level` still reads the raw first tag
  (that is where iO/Annoyance levels live).
- **Enrichment failure ≠ emptiness**: detail()/bio() return None on fetch
  failure (and UCB `detail()` returns None when the page has no `#main`), and
  only successful fetches set `detail_done`/`bio_done`, so a Cloudflare burst
  is retried next run instead of cached as empty forever. Detail fetches
  dedupe by URL (Magnet's per-occurrence items share pages).
- **Detail enrichment budget** (UCB + Magnet): 400 detail-page fetches/run
  (`_DETAIL_BUDGET`, 8 workers) AND an 8-minute wall-clock deadline
  (`_DETAIL_DEADLINE`, measured from the start of `aggregate()`): past it no
  new fetch starts and the rest stay unflagged for next run. Cached per URL
  via `detail_done`. Carries (description, cast, image, cast_members) and
  fills an empty listing `excerpt` from the description (240 chars, cut at a
  word). `REFRESH_DETAILS=1` forces every show source due and re-fetches
  details (shows only; via `run_sources(force=True)`, so a source that fails
  on that run keeps its last-good `scraped_at`).
- **Talent roster** uses one daily stamp for each of the four groups. If a
  group fails, its last successful rows and timestamp carry forward. A wholly
  failed sweep backs off for six hours and keeps the source errors visible.
  The roster includes profile bios. For a missing bio, the profile-page fallback
  has a 150-request budget and a five-minute deadline.
- **Never publish empty**: `publish_static.py` exits nonzero if no show source
  is *healthy* (`ok` AND `count > 0` — a legitimately empty `wgis_ny` cannot
  vouch for an empty feed), or if any feed could not be written (including an
  unset `LOCAL_STORE_DIR`). An empty classes or talent payload keeps the
  previous file rather than failing the run. `--classes-only` aggregates and
  writes only classes.json (shows and talent and their cadences untouched);
  only a failed classes write makes it exit nonzero.
- **Tests**: `./run_tests.sh` = offline Python suite (tests/, synthetic
  fixtures, no network; `REFRESH_DETAILS` unset) + Swift logic harness
  (tests/ios/LogicTests.swift, compiled straight against the Foundation-only
  app sources — no Xcode test target). Run it before committing. CI runs
  only the Python half. Python locally is 3.9 (`.venv`), CI is 3.12 —
  `requirements.txt` states the ≥ 3.9 floor.
- Workflow probe mode (`workflow_dispatch` input `probe`): from-scratch
  scrape into a throwaway dir, no commit — tests runner connectivity. A
  "successful" scheduled run can be 100% cadence carry-over; read per-source
  log lines ("scraped N" vs "not due"/"carried"), not exit codes.
- **HTTP**: everything goes through `common._request` (curl_cffi):
  impersonation rotates `chrome → chrome120 → safari` across the 3 attempts;
  404/410 stop after one attempt (403 does NOT — Cloudflare 403s a rejected
  fingerprint, which is what the rotation exists for); a 202 is treated as a
  challenge; the first bad body per (host, status) is logged once at WARNING
  (`ucb.common`) so the Actions log captures what ucbcomedy.com actually
  serves.

## 2026-11-28 fix pass (1.8.3, build 33)

- **Notification taps crashed through iOS 18.** `NotificationRouter` used the
  `async` forms of `willPresent` / `didReceive`. The Swift runtime then calls
  UIKit's completion handler from a background thread, and UIKit asserts
  ("Call must be made on main thread"). Both are now the completion-handler
  forms and always answer on the main thread (`NotificationRouter.onMain`);
  the payload is reduced to a `Route` before the hop. Covered by
  `tests/ios/NotificationRouterTests.swift`. **Not reproduced on iOS 18**:
  Xcode 27.2 offers no iOS 18 simulator runtime, so this was checked on an
  iPhone 13 mini simulator running iOS 27.0 only. Confirm on an iOS 18 phone.
- **A new class reaches the app without the CDN's 5-minute wait.** The feed
  commit lands about 20 s after a detection (measured 2026-11-28: detected
  06:23:02Z, committed 06:23:20Z), but raw.githubusercontent.com serves each
  file for `max-age=300` and ignores cache busters. `FeedService` now has an
  `uncachedFeed` address for classes — GitHub's contents API with
  `Accept: application/vnd.github.raw`, which reads the branch itself — used
  by alert taps, by a push received while the app is open (now, +30 s,
  +90 s), and by the foreground/5-minute class refresh once a list is on
  screen. It revalidates by ETag (a 304 costs nothing against the API's
  60-requests-per-hour-per-IP limit) and falls back to the CDN on any failure.
  `ClassesStore.apply` ignores a payload older than the one shown, so a
  stale CDN answer can't take the new class away again. A tap in the first
  ~20 s still opens the class's listing page (the feed has not been committed
  yet); the list catches up behind it.
- **WGIS** classes refresh hourly in the feed like UCB (`_CLASS_INTERVALS`;
  the daily cadence left "sold out" up to a day stale), and the watcher scans
  WGIS far more often than every 20 hours (`_FAST_SCAN_HOURS`; every
  iteration since later that day). The
  class pages no longer have section headings, so every WGIS `level` is the
  placeholder "Classes"; the watcher leaves it out of the push body
  (`_GENERIC_LEVELS`). Courses already underway are listed with their past
  start date and so drop out of the feed, which lists upcoming classes only.
  `/onlineclasses` (9 workshops today) is still unscoped.
- **UCB** group headings that carry a course name ("Advanced Study Improv:
  Improv to Sketch") now take the group's subject (`_group_categories`); two
  live sections had been alerting as `other` only.
- **Classes tab scrolling**: tapping a school or subject header scrolls that
  header to the top (`keepInView`), so what it opened is on screen. Opening a
  school closes the one above it, which used to leave the tapped school far
  off the top. `UITEST_CLASSES_STEPS` replays header taps in the simulator.
- **UCB sign-in**: "Remember me" is now applied to every UCB login form, not
  only `/my-account` and `/checkout` (a class page, a show page, the header
  panel, `wp-login.php`), and a login form with no checkbox gets a hidden
  `rememberme=forever`. Without it WordPress sets a session cookie, which is
  gone the next time the app is terminated. Remembered logins still end when
  UCB's cookie does (WordPress's default is 14 days). Not exercised with a
  real UCB account.

## Instructor alerts and WGIS cadence (2026-11-28, app 1.9 build 34 — not uploaded)

- **Instructor alerts.** The Class Alerts sheet has an Instructors list
  (`ClassAlertPreferences.instructors`, wire key `instructors`, up to 20
  names, synced with the rest of `classAlertPrefs`). A watched name alerts
  on a newly posted class at ANY school, whatever else is switched on.
- **No new CloudKit field or query shape.** The production record schema is
  fixed, so the watcher appends instructor entries to the record's existing
  `categories` list, after the subject categories (`category` is still the
  first): `watcher.instructor_tokens` emits `instructor:<key>` for each
  teacher's full name and every run of whole words in it ("instructor:will
  hines", "instructor:will", "instructor:hines"), splitting "A and B" /
  "A, B" / "A & B" and skipping placeholders (Teacher TBD, Staff…).
  `watcher.name_key` and the app's `ClassAlertPreferences.instructorKey`
  must spell a name identically (lower case, accents removed, anything but
  a-z/0-9 a single space); both test suites assert the same pairs.
- **One subscription per school, still.** `subscriptionPlan` adds the
  watched names' tokens to each school's v3 list (`school == X AND ANY
  categories IN picks ∪ names`), so a class matching a pick and a name
  pushes once. A school that is switched off gets a v3 subscription for
  the names alone; a school-wide `alert/<school>/all` subscription is left
  as it is. With names set there is a subscription at every school (11).
  Older app versions ignore the extra `categories` entries.
- **Limits.** A name matches whole words only ("Hin" does not find Hines).
  UCB often posts a section as "Teacher TBD" and names the teacher later:
  that is not a new class, so nothing alerts. A summary record (more than 5
  new classes at once) carries its classes' teachers (first 150 entries),
  so a watcher hears the summary, whose body may not name their teacher.
  A device still on an older version that edits alert settings re-saves
  the synced prefs without the names. Not yet observed on a device:
  production accepting the larger v3 lists, and a name alert arriving.
- **WGIS is scanned on every watcher iteration**, like UCB
  (`_FAST_SCAN_HOURS` = 0 for `wgis_ny` / `wgis_la`: 2 requests per ~2
  minutes), and refreshed hourly in the feed, like UCB.

## Sources (id · method · the quirks that matter)

| id | Theater | Method & quirks |
|---|---|---|
| ucb_ny / ucb_la | UCB NY / LA | WP Grid Builder listing (`ucbcomedy.com/shows/<city>`) + detail pages. **Paginated**: `?_page=N` is server-rendered; the walk stops when a page adds nothing new (out-of-range pages re-serve page 1), capped at `_MAX_PAGES = 8` — deliberately NOT a page-size heuristic (88 cards/page today), so a smaller grid can't silently truncate. Reading only page 1 once dropped 54% of LA (134 LA shows in the current feed). Images: strip WP `-WxH` suffix for full-size; detail `og:image` fills gaps. **Structured cast** from detail-page `/people/<slug>/` anchors inside `#main` (nav has team links — never scan outside #main; no `#main` → `detail()` returns None and the page is retried); text "Featuring:" heuristic (one name per line, or a comma list of short names on the label line; stop at `—`/ticket words; "Podcast:" does not match) is fallback only. Text caps (400 cast / 2000 description) cut at a word with "…". Classes come from UCB's public `/training-center/course/` registration page. The watcher and three class feeds share its section links, city, teaching categories, frequency, dates and availability. The adapter checks the published total against the number of rows. The individual section page supplies the description. Supported campuses are New York, Los Angeles and Online. |
| brooklyn_cc | Brooklyn Comedy Collective | Squarespace Events collection via `?format=json`. Squarespace categories are **rooms** (Eris Mainstage / Deep Space / Pig Pen…) → `venue`/`venues`, `comedy_types=[]`. "No show…" closure notices skipped. Classes: instructor after ` w/`; a date in the product title ("(Saturday, September 12th, 2026)") becomes `start` so drop-ins age out; multi-week "(Aug-Oct '26)" titles stay undated. |
| magnet | Magnet Theater | Month-calendar tables (`MONTHS_AHEAD = 3`) + detail pages; **calendar has zero images — og:image from detail is the only artwork**. `detail()` reads `[itemprop="description"]` first, falling back to `#content` cut at the address line / ticket table. Card years are inferred (same-year unless > 240 days stale or > 125 days ahead); href-less cards skipped. Classes: the all-classes-in-session index PLUS per-discipline `/class/<slug>/` pages (nav-discovered, capped at `_MAX_DISCIPLINE_PAGES = 20`, same `div.class-holder` markup, deduped by WP id) — upcoming/enrolling sections only appear on the discipline pages. |
| wgis_ny / wgis_la | WGIS | Crowdwork slug `wgis` split by the event's `timezone` name (UTC offset as fallback). **wgis_ny = 0 shows is correct**: all Crowdwork items are Pacific — WGIS NY runs classes only (HTML `/nycclasses`, `/laclasses`; `/onlineclasses` deliberately unscoped). Class dates carry no year: month + day required (else undated); "Currently Running"/"in session" sections publish undated; a date > 45 days behind rolls to next year unless that lands > 270 days out (then undated — an in-session course); an explicit year is taken as written. `is_full` recognises full / sold-out / waitlist. |
| annoyance | The Annoyance | **ThunderTix calendar-feed endpoint**: `GET theannoyance.thundertix.com/reports/calendar?start=<epoch>&end=<epoch>` → JSON, one call serves the **180-day horizon** (353 perfs in the current feed). Per-production meta (desc/img/free) from event-page JSON-LD, `_WORKERS=3` — **ThunderTix 429s aggressively** (partial meta self-heals on the next daily run). A calendar failure/empty RAISES (aggregator carries last-good) — the old ~1-week JSON-LD fallback was removed 2026-08-08: replacing 180 carried days with 1 fresh week was strictly worse. Default venue "Annoyance Theatre". Classes via Crowdwork slug `annoyancetrial`. |
| io_chicago | iO Theater | Crowdwork slug `iotheater` for shows AND classes. |
| second_city | The Second City | Crawl `/shows/chicago` index (~90 pages, 6 workers); each show page's `__NEXT_DATA__` has a **base64 `patronticketData`** blob with the full run (ISO UTC → America/Chicago). **Toronto guard**: an instance is skipped only when `custom.Event_City__c` is present AND not "Chicago" — PatronTicket stopped sending the field in August 2026 and the old `== "Chicago"` test rejected every showtime (the source was frozen from 2026-08-12 until this fix; see watchlist). Stage from the page's own show record `showAttributes.venue[].name` (city suffix stripped), slug heuristic (mainstage/e.t.c./skybox) as fallback; description from the blob's `description`/`detail`, else `showAttributes.description` — never the first `description` in tree order (that's the parking paragraph). Rating/policy `showTags` (Rated R, 21+, drink minimum, Guest Performance) are not `comedy_types`. The show-finder's `?dates=` filter is **client-side only** — never use it for enumeration. **180-day horizon**. **Classes**: `/_next/data/<buildId>/find-a-class/chicago.json` (buildId from the find-a-class page's `__NEXT_DATA__`) → class nodes, each with an Activenet section-rows JSON string (dates, weekly pattern, open seats) + hero (desc/image/price) — one item per open future section (53 in the current feed), 2 requests total. |
| logan_square | Logan Square Improv | Shared Crowdwork adapter, slug `lsi`, shows AND classes (their /events/ page is a Crowdwork widget on the same API). The old hand-rolled 28-day-window pagination was removed 2026-08-08 after verifying the bare endpoint returns a strict superset. |
| playground | The Playground Theater | Site is **Canva**; show-calendar embeds a public **Google Calendar** — adapter reads the ICS (`calendar id c_eb31…@group.calendar.google.com`, hardcoded in sources/playground.py), **62-day horizon**. RRULE expansion (dateutil) + EXDATE / RECURRENCE-ID overrides / CANCELLED; date-only and Z-form `UNTIL` both handled (a regex used to double a Z-form UNTIL and drop the series); `TZID=` honoured; `VALARM` blocks ignored; `DTEND` → `end`. One-off all-day entries ("Happy Labor Day") are skipped as calendar notes; recurring all-day series and their overrides are kept. All shows free. No images (app's GeneratedCover handles). If they regenerate the calendar id, the source fails loudly and carries. |

**Talent** uses the site's public WordPress REST collection
`/wp-json/wp/v2/dt_team`. The NY, LA, Teachers and DCM categories use term
IDs 31, 21, 22 and 270 respectively. Each group is paged in stable post-ID
order. The number of unique profiles must match the API total before the new
roster can replace the previous one. If the collection is unavailable, the
public directory supplies the same groups through its location filters,
alphabetical sort and Load more control. Each selected filter, offset and
unique profile total is checked. Profiles shared by several groups keep
one entry and one set of current details.

## Class-alert watcher (watcher.py + .github/workflows/class-watch*.yml)

Pushes "new class posted" notifications with no server of ours: a GitHub
Actions job scans the class sources, and new classes become records in the
app's **CloudKit public database**; each iCloud user's `CKQuerySubscription`s
turn those into APNs pushes on their registered devices.

- **The chain** (`class-watch.yml`, `workflow_dispatch` only, `mode=chain`
  by default): GitHub delays *scheduled* runs by hours on a quiet repo but a
  running job keeps its clock, so one job loops "scan, commit state, wait
  until 120 s since iteration start" for `CHAIN_BUDGET_MIN=330` minutes
  (job `timeout-minutes: 355`) and
  then, `if: always()`, dispatches its own successor (3 attempts). Each
  iteration runs `python watcher.py --ucb` first, delivering and persisting
  UCB alerts before `python watcher.py --all-if-stale 20`: the UCB registration catalog
  is checked every iteration. Each other school has its own 20-hour interval
  (WGIS: every iteration).
  Failed schools keep their known IDs and retry after an hour. Concurrency group
  `class-watch-chain` for the chain; one-shot modes (including diagnostics) get
  a per-run group so they are not cancelled by the chain's self-dispatch.
  Two minutes is a target, not a guarantee: daily scans, source outages and
  runner handoffs can extend a gap; overrunning iterations log a warning.
- **Kickers** (`class-watch-kick-{1,2,3}.yml`, crons `4,24,44` / `11,31,51`
  / `17,37,57` past the hour): restart-only. `gh run list` — if no chain run
  is in progress/queued, `gh workflow run class-watch.yml -f mode=chain`;
  otherwise exit. Three staggered odd-minute crons because :00 is the worst
  slot in GitHub's scheduler lottery.
- **State**: `class-watch.json` at the root of the orphan branch
  `class-watch-state` (checked out into `state-branch/`, `WATCH_STATE` points
  at it; the bare default `state/class-watch.json` is for local runs).
  `{ "<school>": {"ids": [...], "updated": iso, "new_at": iso}, "_pending_alerts": [...] }`.
  `new_at` records a detection or campus move that requires fresh feed data.
  For an unchanged school the previous stamp is preserved. Migrated UCB
  sections keep their Arlo ID through `sources/ucb_section_ids.json`. Newly
  posted sections use both course slug and native section number, including
  leading zeros. A move between campuses schedules a refresh of both and
  preserves the section's known status. Failed non-UCB attempts are recorded
  under `_failed_other_scans` until that school succeeds.
  Committed after every iteration by `class-watch-bot` (rebase-on-top on a
  rejected push) — up to ~720 commits/day on that branch. If the state checkout
  fails, the job baselines from scratch ONLY when `git ls-remote` positively
  reports no such branch (exit 2); any other failure aborts, because an empty
  state would silently baseline every school and then overwrite the real one.
- **Scan → diff**: `scan_ucb()` reads the same catalog as the class feed and
  groups sections by their listed city. Noncore classes carry their catalog
  categories and workshop/intensive tags. When UCB omits subject tags, its
  course-group heading can supply the subject. For newly detected noncore
  sections with missing subjects, the watcher also reads explicit category
  labels from their individual section pages. It checks up to four in
  parallel per iteration and retains the catalog group if that lookup fails.
  `scan_others()` reads each
  due non-UCB `CLASS_SOURCES` adapter (a
  raising adapter is skipped, state untouched). `diff_and_alert`: a school
  with no prior state is **baselined silently**; a scan that comes back
  **empty for a school that had classes is treated as a failed scan** (prior
  ids kept, nothing alerted, `updated` not bumped) so the next good scan
  doesn't alert on every class; a corrupt state entry is re-baselined. Each
  new class becomes **one record** (`count` 1) carrying every category it has
  (UCB/BCC; `["other"]` when untagged) or `["all"]` (other schools), so a
  device's one subscription per school fires once for it. Until 2026-10-09
  new classes were bundled per (school, category set). A school with more than
  `MAX_INDIVIDUAL_ALERTS` = 5 new classes in one scan gets one summary record
  instead (a new-term drop or an adapter re-id must not become dozens of
  pushes): the union of their categories, `count` N, title "N new classes at
  <School>", body the first three class names (one line each) + "and N more". UCB Improv 101/201/301/401 and
  Sketch 101/201/301, plus BCC Improv 1–4 and Sketch 1–2, carry only
  `improv_core` or `sketch_core`. Core classes must never retain overlapping
  Featured/Intensive/etc. tags: that would leak core alerts into noncore picks.
  BCC noncore categories are `improv`, `sketch`, and `other`. Matching uses
  source-scoped course prefixes (including ONLINE and BCC seasonal labels),
  never prerequisites or descriptions; numbered drop-ins stay with their
  course. `compose()` builds `pushTitle` ("New class at UCB New York") and a
  `pushBody` of up to three lines, in the order the owner set on
  2026-10-09: the class name, the instructor, the category; a missing one
  is left out. **Every line is cut with "…" so it never wraps** — `_fit_line`
  measures it against SF Pro 15 pt glyph widths (CoreText-measured, ASCII
  table in watcher.py; iOS renders ~5% narrower) with a 250 pt budget, the
  narrowest body line seen on a 360 pt iPhone mini. iOS itself keeps the
  title to one line. A collapsed banner shows two body lines (name and
  instructor); the Lock Screen and Notification Center show all three.
  Larger Dynamic Type sizes can still wrap. Category: for UCB, the
  course-group heading (the feed's `level`) plus
  "workshop"/"intensive" when the name doesn't say so, else the first
  subject category's label (never Workshops, Intensives or Other); elsewhere
  the adapter's `level`, except WGIS LA's "Currently Running" status;
  dropped when it repeats the class name. Instructor: the listing's instructor, as in the feed.
- **CloudKit record**: `POST https://api.apple-cloudkit.com/database/1/
  iCloud.com.salimhafid.UCBShows/<env>/public/records/modify`, record type
  `ClassAlert`, fields `school`, `category`, `categories` (STRING_LIST),
  `count`, `pushTitle`, `pushBody`, `classIDs` — the production schema is
  fixed, so new information rides in these fields rather than new ones.
  `category` is the first of
  `categories` (kept for first-generation `category ==` subscribers).
  `classIDs` holds class-feed ids (the `id` a class has in
  docs/classes.json, which the app reads as `ClassItem.rawID`): UCB
  `<school>/<EventID>` (`ucb_ny/43407`), every other school the adapter's own
  source-prefixed id (`magnet/12061`). A per-class record has exactly one; a
  summary record comma-joins whole ids up to 900 chars. Records from before
  2026-10-09 carry bare UCB EventIDs (`43407`), comma-joined for a bundle.
  Written to BOTH
  environments by default (`CLOUDKIT_ENVS=development,production`) so dev
  and App Store builds both hear it. Signed per Apple's server-to-server
  spec: ECDSA P-256 over `"<ISO date>:<base64 sha256(body)>:<subpath>"`
  (`cryptography`, now in requirements.txt).
- **Secrets** (repo Actions secrets, set 2026-08-15): `CLOUDKIT_KEY_ID`
  (development key), `CLOUDKIT_KEY_ID_PROD`, `CLOUDKIT_PRIVATE_KEY` (PEM).
  Keys come from CloudKit Console → server-to-server keys; rotate by
  uploading a new public key there and replacing the secrets. Missing
  credentials leave affected alerts pending and make the run fail; they
  never imply a successful delivery. A production-only key can serve
  production independently of the development key.
- **Retry and acknowledgement rules**: `send_alerts` runs BEFORE
  `save_state`. Every requested record name needs exactly one successful
  acknowledgement; a 200 response with missing, duplicate, unrelated, or
  failed record acknowledgements leaves the affected alerts pending.
  Pending alerts carry the environments still owed and only retry there.
  Temporarily removing an environment from `CLOUDKIT_ENVS` preserves its
  pending obligations. Missing credentials and malformed keys also preserve
  alerts. Accepted writes log the record name, school, and categories.
  All unacknowledged alerts stay in `_pending_alerts`; a backlog over 50
  warns instead of discarding older alerts. Writes use batches of at most
  200 operations per environment, so a larger backlog can drain and one
  failed batch does not block later batches. A failed UCB scan keeps its
  school state while still allowing pending deliveries to retry. Pending
  deliveries or a failed scan make `main()` exit nonzero; the chain warns
  and still commits state. Delivery remains **at least once**: uncertain
  responses or state-push failures can produce duplicate records/pushes.
- **Feed refresh after a detection**: the push goes out within ~2 minutes,
  while UCB availability normally publishes on the hourly tick and other
  class sources run daily. With `WATCH_NEW_CLASSES_FILE`
  set (the workflow sets it), `watcher.py` appends each school with newly
  detected classes after `save_state` — whether or not CloudKit accepted the
  alerts; never in `--dry-run`; pending-alert retries don't count. Only once
  `commit_state` has pushed that state does the workflow's
  `dispatch_feeds` request publication and clear the marker. If an hourly
  full publish is due it serves both requests. A failed dispatch leaves the
  request due for the next iteration.
  scrape.yml copies `class-watch.json` off the state branch into
  `WATCH_STATE_FILE` (unreadable, missing or corrupt → a warning and normal
  cadence), and `classes.aggregate_classes` forces due (interval 0, not
  `force=True`, which would refetch everything) every class source whose
  `new_at` is later than its previous `scraped_at`, or that has none.
  Watcher school ids are the class source ids. The decision rides on those
  durable stamps, not on the dispatch: scrape.yml's `scrape` concurrency
  group holds one pending run, so a cron tick can replace the watcher's
  pending dispatch (or the reverse), and whichever run starts forces the
  same sources; a failed fetch leaves `scraped_at` behind `new_at`, so the
  next run tries again; a landed scrape moves `scraped_at` past `new_at` and
  the source returns to its daily cadence. scrape.yml checks out `github.ref`
  (the branch tip at job start) rather than the event SHA, so a run that
  queued behind another can't rebuild classes.json from the older payload.
- **Preview**: `python watcher.py --ucb --dry-run` scans and prints proposed
  alerts without CloudKit writes or state changes, including no baseline
  write and no consumption of pending alerts. Supply `WATCH_STATE` to preview
  against a copy of the real state; an unknown school baselines silently.
  `--dry-run` cannot be combined with the writing `--test` mode.
- `--test` writes and deletes a probe record in **development only**;
  `--test-prod` opts production in. `mode=test` in the workflow therefore
  tests development only.
- **Risk to know about**: a job that sleeps in a loop ~24 h/day and
  re-dispatches itself is a serverless cron running on Actions; GitHub's
  Actions usage policy lists that kind of use as prohibited. Whether it
  would ever be enforced against this repo is unknowable from here — if the
  workflow is ever disabled by GitHub, alerts stop and this is why.

### Duplicate class pushes, alerted classes missing from Classes — 2026-10-09

The user reported four problems: several notifications for one new class;
an alerted class absent from the Classes tab; a tap that only switched to the
Classes tab; and no instructor or class type in the notification.

**The duplicates came from the subscriptions, not the watcher.** Across the
~13,600 `class-watch-state` snapshots since 2026-09-20 no class was detected
twice, and the watcher logs show exactly one accepted record per class per
environment: UCB NY `43395` (detected `2026-10-08T20:16:40Z`, run
`37798806562`) with `categories=standup+featured_programs+workshops`, and
`43407` (`2026-10-09T14:10:05Z`, run `37933509854`) with
`writing_programs+featured_programs`. The app, however, registered one
`alert/v2/<school>/<category>` subscription per pick, the owner had all 13
default UCB NY categories on, and CloudKit pushes once per matching
subscription: `43395` arrived three times, `43407` twice.

**The class feed lagged the push by up to a day.** Class sources publish on
a 24-hour cadence via scrape.yml's hourly cron, which GitHub starved to four
feed commits on 2026-10-09 (02:18, 09:16, 16:20, 21:02Z). `43407` entered the
watcher state at `14:10Z`, yet every one of those commits still had `ucb_ny`
`scraped_at` `2026-10-08T22:12:22Z` and no `ucb_ny/43407`. The app also
refetched the class feed only at launch or on pull-to-refresh.

Fixes (1.7 (27) plus the watcher and workflows): one `ANY categories IN`
subscription per categorized school (see "Class alerts (app side)"); one
record per new class with the flood cap of 5; `classIDs` as feed ids and
taps that open the class; class name, instructor and category in `pushBody`; the
`new_at` stamp and the chain's classes-only publish ("Feed refresh after a
detection"); a foreground class-feed refresh in the app.

`ANY categories IN` is a new query shape (iOS's CloudKit sends it as
`listContainsAny`, checked locally). [Probe run 38000890535](https://github.com/salimhafid/improv/actions/runs/38000890535)
at `22:45Z` had development accept `ucb-v3` with the full title/body
configuration and clean it up, while production rejected creation with the
same `BAD_REQUEST: attempting to create a subscription in a production
container` as on 2026-09-08. In both environments its read-only
`LIST_CONTAINS_ANY` query for `[standup, writing_programs]` returned 6 real
UCB NY records, none without one of those categories. After the development
schema was deployed to production in CloudKit Console,
[probe run 38002232662](https://github.com/salimhafid/improv/actions/runs/38002232662)
accepted, verified and removed `ucb-v3` in production at `23:00:54Z`.

Rollout: the chain keeps the code it started with and dispatches its
successor on `main`, so watcher and workflow changes take effect up to ~5.5 h
after they merge. 1.6 devices keep their v2 subscriptions (a per-class record
still pushes once per matching pick there) and ignore `classIDs`. Not yet
observed: a single banner per new class on the phone from 1.7, a tap landing
on the class, and a classes-only publish on `main` after a natural detection.

### Elf Lyons detection timing and untagged sessions — 2026-09-20

The user reports the September 30 Elf Lyons intensive (Arlo event `42589`,
template `353`) was posted Thursday morning, September 17, and its alert was
late/missed. The state branch has 147 distinct UCB NY scans that Thursday,
with a maximum gap of 10m23s and no pending alert backlog. Event `42589`
first entered the NY results at `2026-09-17T22:04:03.178Z` (6:04 p.m. EDT);
production CloudKit accepted the alert at `22:04:04Z` in run `35268501345`.
It was absent from NY at `21:54:01.383Z`. The October 14 session `42708`
was a different addition, Friday at `22:30:49.853Z`.

This rules out an hours-long watcher outage or pending CloudKit retry on
Thursday. Historical snapshots contain matched IDs, not raw catalog entries,
so they cannot distinguish an upstream publication delay from a class present
without the required `LOC_*` tag. Current source inspection found a real
example: Online Sketch 101 `41946` has `Location.Name=Online` and no tags,
and the old adapter/watch both excluded it. UCB's website can render sessions
using their public venue. Both paths now request/expand `Location` and share
conservative venue routing when no location tag exists. Explicit unsupported
city tags remain excluded; titles never guess a location. Logs record venue
fallbacks, unassigned sessions, and newly detected IDs/titles/start dates.

The watcher target was reduced from 10 minutes to 2 minutes, and UCB alerts
are sent before slower non-UCB scans. Arlo's current `private,max-age=1800`
response policy is not a local cache in our stateless HTTP client; a live
cache-buster comparison returned the same data. No speculative cache-buster
was added. Exact cause of the historical Elf Lyons delay, and physical-device
delivery time after CloudKit acceptance, remain unverified. The separate app
class feed still followed its daily publication cadence (until 2026-10-09;
see above).

### Class pushes present in Notification Center but no banner — 2026-09-17

The user reports this with Improv backgrounded or the phone locked. Receipt
in Notification Center confirms a notification reached iOS; it does not prove
an interrupting banner was shown. Subscriptions already request visible
title/body plus default sound, and `NotificationRouter.willPresent` returns
`[.banner, .list, .sound]` for foreground delivery. There is no passive/silent
configuration in the current class-alert path. The device's exact suppressing
setting and successful physical-device banner display remain unverified.

Previously the app read only `authorizationStatus`, which could look healthy
even with banners disabled or Scheduled Summary enabled. The unreleased
`NotificationDeliveryStatus` model and Class Alerts delivery section now show
denied/provisional permission, disabled banners/Lock Screen, and Scheduled
Summary separately, with a direct notification-settings link. Settings refresh
when opening the sheet, granting permission and foregrounding the app. These
are device-local diagnostics, not synced preferences or guarantees of display.
Focus and temporary notification muting can still silence permitted banners.
Validation: 254 Python tests, the full Swift logic harness (including 26 new
delivery-settings assertions), and the Xcode 27 iOS simulator build passed.

For the installed app, check **Settings → Notifications → Improv → Banners,
Lock Screen, Immediate Delivery**, and allow Improv through any active Focus.
The app cannot change these iOS choices. Validate an actual background banner
on the phone after checking them; server writes and simulator builds do not
establish that result.

### Production UCB subscription failure — 2026-09-08

The failure reproduced at **subscription creation**, after record delivery
and query checks had succeeded. [Diagnostic run 34274103807](https://github.com/salimhafid/improv/actions/runs/34274103807)
found UCB NY class IDs `42353` and `42333` in both CloudKit environments and
successfully queried `school == ucb_ny AND categories CONTAINS improv`.
[Subscription probe 34274450133](https://github.com/salimhafid/improv/actions/runs/34274450133)
then created and removed the same query shape in development, but production
rejected creation with `BAD_REQUEST: attempting to create a subscription in
a production container`.

**A working query index does not prove that production accepts the subscription
type.** CloudKit's schema includes subscription types as well as record types
and security roles ([Apple's schema definition](https://developer.apple.com/library/archive/documentation/DataManagement/Conceptual/CloudKitQuickStart/Glossary/Glossary.html)).
Creating the development subscription establishes its template; promote that
template with the development schema to production. Checking or deploying
field indexes alone is not sufficient evidence that this step happened.
CloudKit Console subsequently reported **Changes Deployed**. At
`2026-09-08T20:27:24Z`, [probe run 34274880391](https://github.com/salimhafid/improv/actions/runs/34274880391)
accepted and removed the UCB query shape in **both development and
production**. This early probe did not validate the returned notification title;
it therefore did not establish that the native app's full subscription worked.
The user confirmed receipt of **Improv notification test** on their phone on
2026-09-08. [Owner-only production test 34275363613](https://github.com/salimhafid/improv/actions/runs/34275363613)
created the matching alert at `20:32:32Z`. That run's failure was its original
record-cleanup request, not alert creation; the subscription was removed, and
[cleanup run 34275715138](https://github.com/salimhafid/improv/actions/runs/34275715138)
removed the diagnostic record after the cleanup fix. Production push delivery
to the physical device is verified.

This temporary test subscription is separate from the user's saved choices.
[Diagnostic run 34276008696](https://github.com/salimhafid/improv/actions/runs/34276008696)
at `20:38:56Z` still found zero production subscriptions for the server key's
owner. The user was asked to open Class Alerts and confirm the enabled UCB
schools/categories so the app can reconcile them. The watcher is running and
its first scan after the fix completed at `20:33:40Z` with no pending alerts.

After the user enabled alerts, production Console logs showed repeated native
iPhone `SubscriptionCreate` requests failing with `BAD_REQUEST` at
`20:41:37–20:41:56Z`. The native and server requests used the same account.
The expanded [probe run 34276819038](https://github.com/salimhafid/improv/actions/runs/34276819038)
identified a second missing template: **school-only** subscriptions, used for
non-UCB schools, still failed in production while legacy scalar-category and
current list-category UCB subscriptions succeeded. The school-only template
was then deployed. [Full probe 34276958719](https://github.com/salimhafid/improv/actions/runs/34276958719)
accepted and cleaned up **all three query shapes in both environments** at
`20:48:58Z`. Native registration still failed afterward, and the account still
had zero production subscriptions at `20:59:45Z`.

The phone's detailed error identified the remaining missing schema field:
`cannot create or modify field 'notif_title_loc_arg_0' ... in production schema`
for `alert/v2/ucb_ny/improv`. The REST helpers had sent the Swift SDK names
`titleLocalizationKey` / `titleLocalizationArgs`; existing native subscriptions
returned the wire names `titleLocalizedKey` / `titleLocalizedArguments`. Earlier
probes checked only the subscription ID, so silently omitted title settings
could pass. The corrected helpers use the observed wire names and require the
server's returned title, body, arguments, and sound to match the app before
reporting success or creating a test alert. The corrected
[probe 34278521222](https://github.com/salimhafid/improv/actions/runs/34278521222)
reproduced the phone's exact missing-field error for production school-only
and UCB v2 subscriptions, while all three development shapes retained the
complete title/body configuration. After deploying those learned fields,
[probe 34278590602](https://github.com/salimhafid/improv/actions/runs/34278590602)
verified all three shapes' full notification settings and cleanup in both
environments at `21:05:55Z`. No new iOS build is required. The app retries on
foreground.
[Final owner-only test 34278650572](https://github.com/salimhafid/improv/actions/runs/34278650572)
validated the full title/body subscription and wrote its matching record at
`21:06:38Z`; both temporary objects were removed successfully at `21:07:24Z`.
Receipt of this second test is awaiting user confirmation.
[Read-only check 34278843920](https://github.com/salimhafid/improv/actions/runs/34278843920)
still found zero production subscriptions at `21:08:24Z`; the user has not yet
confirmed a foreground retry after the title-field deployment at that point.
After the user reopened the app,
[check 34280552493](https://github.com/salimhafid/improv/actions/runs/34280552493)
at `21:26:08Z` found **14 persisted production app subscriptions: 13 UCB v2
category subscriptions and one school-only subscription**, all configured for
visible alerts on record creation. Their returned notification keys include
the native title and body localization fields. These are real `alert/`
subscriptions; temporary diagnostics use a different prefix and cannot inflate
the counts. Native registration has recovered after the title-field deployment.
The read-only diagnostic deliberately omits individual school/category choices
and notification values, so this aggregate result does not establish the exact
chosen preference set. The earlier physical-device test independently confirmed
push receipt; receipt of a naturally detected new class has not been observed
during this verification.
Always probe every shipped query shape (four since 1.7) with the full
notification configuration in development before promoting schema. The
corrected code passes 242 Python tests and the Swift logic harness.

The workflow exposes separate checks using the existing Actions secrets:

| Mode | Action | What success establishes |
|---|---|---|
| `diagnose` | Read-only school/category record queries and a best-effort subscription count for the server key's owner. No records, subscriptions, or state are written. | Server authentication and query support; counts do not describe every app user. |
| `probe-subscription` | Creates and deletes uniquely named temporary subscriptions for each shipped query shape: school-only, school plus scalar category (`ucb-legacy`), school plus one-category list membership (`ucb-v2`, `LIST_CONTAINS`, app ≤ 1.6), and school plus any of the picks (`ucb-v3`, `LIST_CONTAINS_ANY` with a `STRING_LIST`, app 1.7+). All use `school == __improv_diagnostic__`. Validates the returned notification title, body, arguments, and sound. Then runs one read-only `LIST_CONTAINS_ANY` query per environment against real UCB NY alert records and fails if any returned record shares none of the queried categories. Creates no class records and sends no pushes. Development may learn the templates. | All supported app versions' query shapes and notification settings can be registered in each environment, cleanup succeeds, and the server evaluates contains-any as "shares any". |
| `probe-subscription-matrix` | Runs the same temporary, impossible-school probes with both filter orders and all-zone/default-zone scopes. Creates no class records. | Diagnoses server sensitivity to query representation; does not prove which representation a native client sends. |
| `test-push-owner` | Sends one real production push using a temporary subscription and matching `ClassAlert` for a UUID-specific diagnostic school. Existing school-specific subscriptions cannot match it. Both temporary objects are cleaned up. The CLI requires `--send`; selecting this workflow mode invokes it explicitly. | CloudKit accepted the test and cleanup completed. Only the server key owner's registered app devices are targeted; the person must confirm receipt. |
| `cleanup-owner-test` | Removes only the diagnostic UUID record named by the `diagnostic_record` workflow input, using `forceDelete`. Rejects normal alert names and creates nothing. | A leftover diagnostic record is removed or already absent; no new push is sent. |

Dispatch against a ref containing these modes (use `main` after merge):

```bash
ALERTS_REF=main
gh workflow run class-watch.yml --ref "$ALERTS_REF" -f mode=diagnose
gh workflow run class-watch.yml --ref "$ALERTS_REF" -f mode=probe-subscription
```

Recovery sequence: inspect both runs; in CloudKit Console select
`iCloud.com.salimhafid.UCBShows`, review the development-to-production schema
deployment including the learned subscription template, and deploy it. Rerun
`probe-subscription` and require production acceptance plus cleanup. A cleanup
failure prints the exact temporary subscription ID to remove; do not delete
the user's `alert/` subscriptions. If production still rejects the same shape,
preserve the error and investigate the container instead of declaring recovery.

Finally foreground the signed App Store/TestFlight app, open Class Alerts,
confirm the intended school/categories and absence of a subscription error,
and verify receipt on that device. The app reconciles on foreground; schema
promotion alone does not register a user's previously failed subscriptions.
The first two modes do not test APNs receipt or replay historical `ClassAlert`
records; the subscriptions fire on record creation. For an explicitly requested
test to the server key owner, use `mode=test-push-owner` (or
`python tools/test_class_alert_push.py --send` with the proper credentials).
It creates no real-school alert, changes no preferences or watcher state, and
reports its generated cleanup IDs. A successful run still needs human receipt
confirmation and does not prove another user's subscriptions are configured.
Avoid inserting a normal UCB class record merely to test delivery, because it
matches real subscribers.

## iOS app — what's beyond ios/README.md

- **Feed contract**: defensive decoding everywhere (`try?` per scalar, lossy
  arrays for `venues`/`comedy_types`/`cast_members`; an empty
  `source`/`org`/`city` takes the same fallback as a missing one);
  `cast_members` [{name, slug}] enables exact talent matching (slug first,
  normalized name fallback — `nameKey` folds diacritics and ø/ł/ß/æ/œ).
  Saved I'm-Going shows persist as full encoded Show objects. Shows whose
  start is before `min(start of today in the venue zone, now − 6 h)` are
  pruned from the feed display (undated shows kept). `DateUtils.parse`
  accepts only the feed's naive 10/16/19-char forms.
- **Cities**: `City` is `newYork | chicago | losAngeles | online`. **Online**
  is a pseudo-city for `ucb_online` (`hasShows: false`, so never a sidebar
  section; Eastern time): the catalog has 12 entries for 11 theaters, and
  `classScope` adds `ucb_online` whenever `ucb_ny` or `ucb_la` is selected,
  so the Classes tab shows a "UCB Online" folder (last, after the selected
  city's schools). `ClassCurriculum` splits UCB Improv 101–401 and Sketch
  101–301, and BCC Improv 1–4 and Sketch 1–2, into exclusive **Improv Core**
  and **Sketch Core** browsing groups, each sorted by course level then date.
  `SourceCatalog.isUCB(id)` is the one "is this UCB" helper (talent
  directory, class alerts, student reserve).
- **City timezones**: every show parses/day-buckets/labels in its own city's
  zone (City.timeZone). Never anchor to one city.
- **Tabs**: Shows (0) · **Tickets** (1 — Student ID and reserved tickets on
  top, the hearted "I'm Going" list below) · Classes (2).
- **Talent UX**: cast chips on UCB detail pages (coral = matched → bio; gray
  = unmatched → directory pre-searched); bio shows city tag (LA wins, else
  New York — DCM/teachers read as New York), scraped bio, and slug-matched
  Upcoming Shows; directory filters All/New York/Los Angeles (LA membership
  wins; NY = everyone whose city label is New York). `TalentStore.phase`
  (`loading/loaded/offline/failed`) drives a Try Again / offline banner.
  On a class's detail page (only there — list rows stay plain), each
  instructor name (`ClassItem.instructorNames`: split on ",", "&", "and",
  keeping "Jr."/"Sr.") opens the same bio when `TalentStore.instructor(named:)`
  matches — the exact name, else a unique teachers-roster variant (first
  names where one starts the other, 3+ letters; the other words in order:
  Raymond/Ray Cordova, Leslie Meisel [Ellis], Tristan [Lee] Griffin) — for
  any school's class, since many teachers also perform at UCB;
  otherwise `ClassItem.instructorSearchURL` opens a Google search for
  "<name> + <org>" (the "+" kept literal) in the in-app Safari sheet.
  "Teacher TBD"/"TBA"/"Staff" stay plain. The Classes stack is a
  `NavigationPath` registering ClassItem, TalentRoute and Show destinations.
- **Calendar**: first Add-to-Calendar asks Apple vs Google, remembered in
  `@AppStorage("calendarProvider")`. Apple = write-only EventKit; Google =
  calendar.google.com/render TEMPLATE URL (routes to the Google app; title,
  venue, excerpt and show URL leave the device in that URL), venue-local
  times pinned with `ctz`, `+&=` percent-encoded.
- **Share**: UIActivityItemSource + custom LPLinkMetadata (title — date @
  time · theater · stage + poster). Rich preview applies when shared from
  the app; pasted-raw links fall back to the theater page's own OG
  (hosted OG interstitials were considered and deliberately skipped).
- **Reminders**: 1 hour before showtime (`ReminderPlan.lead`), rescheduled
  on every launch (migrates lead-time changes) and re-armed when permission
  is granted by any feature. Identifiers: `<show.id>` for hearts,
  `ticket/<ticket.id>` for tickets. **One reminder per show**: `TicketStore`
  publishes coverage and the heart's reminder stands down (the ticket's tap
  opens the QR). Ids that vanish from `going.json` (iCloud reload) have
  their pending notifications cancelled. Tapping a heart reminder deep-links
  to the show in the Tickets tab (`AppState.openShowID`); a ticket reminder
  opens that ticket (`openTicketID`); a class alert opens its class
  (`classAlertTarget` — see "Class-alert taps").
- **Onboarding**: none. A fresh install opens on UCB New York; theaters are
  picked in the sidebar and the city is always inferred from that selection.
- **Filters**: persisted as JSON under `filters` (lenient decoder, unknown
  values fall back to defaults); `reconcileFilters` drops a venue/type no
  longer offered in scope, clears the venue when fewer than two venues are
  offered (the picker hides), and does nothing while the scope has zero shows
  (a temporarily empty carry must not wipe persisted filters).
- **Caches**: feed caches in Application Support (`<feed>.cache.json`, no
  TTL — freshness comes from the network refresh; pull-to-refresh uses
  `.reloadRevalidatingCacheData`); an undecodable file is moved aside as
  `<name>.bak-<unix seconds>.json`. `URLCache.shared` = 32 MB / 256 MB for
  posters (`PosterPipeline` downsamples with ImageIO, `NSCache`s the thumbs,
  and coalesces identical in-flight URLs).
- **iCloud KVS sync** (`CloudSync`, `NSUbiquitousKeyValueStore`, entitlement
  `ubiquity-kvstore-identifier`): defaults keys `selectedTheaters`,
  `filters`, `classAlertPrefs`, `calendarProvider` and files `going.json`,
  `tickets.json` (as `file/<name>`). `bootstrap()` runs before any store is
  built and adopts the cloud copy only where nothing local exists; local
  changes push (last writer wins, never deletes cloud state; defaults pushes
  are held until the initial sync lands or a 5 s fallback); external changes
  are written to disk and `fileDidChange` reloads GoingStore/TicketStore
  live; class-alert prefs apply live (the store observes `UserDefaults`);
  theater selection and filters apply on next launch. `AccountChange` /
  `QuotaViolationChange` reasons are logged and not adopted. Device-local
  only: `classAlertSyncPending`, `classAlertsRevokeOnLock`,
  `classAlertsGrandfathered` (the last two belong to the Class Alerts
  purchase gate, and must stay off iCloud).
- **Class alerts (app side)**: Foundation-only `ClassAlertPreferences` stores
  `{master, schools, ucb: [school: Set<category>], version}` under
  `classAlertPrefs` (the Swift property is `categorySelections`, with the
  existing `ucb` wire key retained for compatibility; lenient
  decoder; a blob without `version` decodes as 0 and is migrated once; a
  fresh preferences value is already v2). Newly enabling UCB or BCC in
  **Class Alerts** seeds every category except `improv_core` and `sketch_core`.
  Sidebar theater selection does not enable alerts. Existing UCB category
  picks and deliberate empty sets are preserved; an enabled legacy BCC
  school-wide flag migrates to noncore category defaults. A restored BCC flag
  from an older iCloud client is normalized again even at v2. Desired
  subscriptions (1.7+): `alert/<school>/all` (`school == %@`) for other
  schools, and exactly ONE `alert/v3/<school>/<digest>` per UCB/BCC school
  with a non-empty pick set (`school == %@ AND ANY categories IN %@` over the
  sorted picks; iOS sends it as the server's `listContainsAny`; no picks →
  no subscription). The digest is FNV-1a 64-bit, 16 hex chars, over the
  sorted picks joined by ",": the same on every device and launch, and new
  whenever the picks change, which is what lets the ID-keyed reconcile
  replace the old predicate. Through 1.6 the plan was one
  `alert/v2/<school>/<category>` (`categories CONTAINS %@`) per pick, and
  CloudKit pushes once per matching subscription, so a class in three picked
  categories pushed three times (see the 2026-10-09 incident). Each is a
  `CKQuerySubscription(recordType: "ClassAlert",
  firesOnRecordCreation)` with `titleLocalizationKey CA_TITLE` /
  `alertLocalizationKey CA_BODY` bound to `pushTitle`/`pushBody`
  (`Localizable.strings` at the bundle root holds the `"%@"` passthroughs —
  the first real `en.lproj` localisation must migrate it); no desiredKeys,
  collapse id or content-available. Reconcile
  (`syncSubscriptions`) is coalesced, loops until prefs stop moving, saves
  missing subscriptions first and deletes stale `alert/` IDs (retired v2 and
  first-generation ones included) only once every save succeeded — a
  production rejection of a new query shape keeps the old set (duplicate
  pushes at worst, never silence) and the reconcile retries —
  surfaces per-item CloudKit failures as `syncIssue`, and a persisted dirty
  flag (`classAlertSyncPending`) makes `armOnLaunch` retry a reconcile that
  failed offline — including the delete-everything reconcile after the
  master switch goes Off. `armOnLaunch` (launch + every foreground) never
  prompts; `armIfNeeded` (sheet open) does. `PushRegistrationDelegate`
  surfaces APNs registration failures. Entitlements: `aps-environment`,
  iCloud container `iCloud.com.salimhafid.UCBShows`, CloudKit, KVS.
  Subscriptions belong to the iCloud account, and every version deletes
  `alert/` IDs it doesn't plan: a 1.6 and a 1.7 device on one account swap
  the v2 and v3 sets on each foreground until both run 1.7. From 1.8 the
  purchase gate decides whether this plan applies at all — see "Class Alerts
  in-app purchase (1.8)".
- **Class-alert taps** (`NotificationRouter`, `ClassAlertTarget`,
  `ClassesView.followAlert`): the push carries only the record and
  subscription ids (notification info is fixed, the record schema too), so a
  tap first lands provisionally on the school the subscription id names
  (`alert/v3|v2/<school>/…`, `alert/<school>/all`) while it fetches the
  `ClassAlert` record from the public database (10 s request/resource
  timeout; any failure → the school's folder). One `classIDs` entry → that
  class, matched against `ClassItem.rawID` (a bare legacy id is retried as
  `<school>/<id>`), pushed onto the Classes stack with its folder and subject
  group expanded when the theater selection shows that school (the selection
  is never changed). Several ids (a flood summary) or none → the school's
  folder. A class not in the feed yet gets one forced refresh; then, if the
  record's `creationDate` is within 30 minutes, a dismissible "Just posted:
  <first body line>" card and a forced refresh every 30 s for up to 10
  minutes (an older alert's class has usually started and left the feed, so
  it lands on the school's folder instead) —
  the raw CDN serves its cached copy for its 5-minute max-age and ignores
  query-string busters, so polling is the only way to see it land. A newer
  tap supersedes an older one; leaving the tab and coming back resumes the
  same 10-minute budget.
- **Foreground class-feed refresh**: `ClassesStore.refreshIfStale` (every
  foreground) refetches the class feed when the last successful fetch is
  more than 5 minutes old or never happened, skips while a fetch is in
  flight, and uses the protocol cache policy (usually a 304). Before 1.7 the
  launch fetch was the only automatic one, so a long-running app never showed
  a newly alerted class.
- **UCB registration links**: both the feed and alert use the exact native
  `/course/<slug>/<section>/` link from the public listing. UCB migrated
  from Arlo in November 2026. The old template resolver now opens a course
  overview. A missing or invalid section link fails the scan so the feed
  retains its last good catalog and the watcher can retry.
- **1.6 verification (2026-09-08)**: 254 Python tests and the full Swift logic
  harness passed, including 51 alert-preference assertions. Simulator and
  signed device archive builds succeeded; the simulator showed separate
  UCB NY core groups (39 improv / 10 sketch) and BCC groups (13 / 3).
  All 149 UCB session URLs were verified published on the raw CDN. CI
  `34281987112` passed. CloudKit probe `34282010355` retained full title/body
  settings for all existing query shapes in both environments; no new query
  shape or schema promotion was needed. Watcher chain `34282087188` runs
  `92908d4`; its first scan saved at 21:42:52 UTC (NY 67 / LA 66 / Online 16,
  pending/deferred 0). Device receipt was previously confirmed; this release
  does not claim a newly detected natural class push was observed.
- **UCB session engine** (`UCBSession`): UCB has no API and sits behind
  Cloudflare Turnstile + JA3 binding, so ONE permanent off-screen `WKWebView`
  over a named `WKWebsiteDataStore` (fixed UUID) reads the student wallet.
  The sign-in sheet and UCB website links use separate views backed by this
  same on-device store. UCB's “Remember me” checkbox defaults to selected and
  honors the user's choice. UCB controls when the session expires.
  The app recognizes visible private account controls on trusted UCB pages.
  Before clearing the wallet for a website logout it checks for a login form
  on two fresh, successful account page loads. Ops are serialized behind an
  async lock, bounded by a 20 s navigation gate, stand down while the login
  sheet owns the web view, and re-check cancellation after acquiring the
  lock. API: `refresh() → RefreshOutcome (signedIn(snapshot) | signedOut |
  unknown)`, `claimAvailability(showURL:)`, `reserve(showURL:) → ActionResult`
  (POST `admin-ajax.php` `ucb_student_claim`), `release(order:nonce:) →
  ActionResult`, `signOut()` (wipes the data store). `unknown` never wipes
  the cached wallet.
- **Account + tickets**: `UCBAccountStore` holds `phase`, `name`, `eligible`,
  `freeRemaining`, `isConfirmed` (a real signed-in read landed — the wallet
  gates "N free shows left" on it) and a Keychain marker (service
  `com.salimhafid.UCBShows.ucb`, account `session-valid`,
  `AfterFirstUnlockThisDeviceOnly`, never iCloud Keychain) so launch starts
  in `.checking` and cached tickets render immediately.
  If the marker is missing, the app checks for a UCB login cookie and verifies
  the session with UCB. A confirmed account read delivers its wallet update
  in the same main-actor turn. Explicit sign-out clears the shared store. `TicketStore`: `reserved: [Ticket]` +
  `studentID` in `tickets.json` (mirrored to iCloud; an empty remote copy
  is refused and the local wallet re-pushed). Carry-forward by order id keeps
  `showID/start/posterURL`, and keeps the old QR/title/venue when a partial
  page read comes back blank. Show ↔ ticket join from the tapped show
  (`pendingJoins`) or a unique title + venue-local-night match
  (`ReminderPlan.uniqueBooking`), backfilled when the feed lands. Foreground
  sync throttled to one per 5 minutes (`syncIfStale`). `reserve(show:)` also
  adopts an `alreadyClaimed` answer (reserved on the website) into the
  wallet. `release(_:) → ActionResult`: on a successful POST it re-syncs; if
  two reads fail it drops the ticket locally (a spent nonce must not linger).
  `Ticket.isReleasable(now:)` = nonce present and > 1 h before start (false
  when undated); `isPast` = 3 h after start; `Ticket.cleanVenue` /
  `Show.cleanVenueName` share one anchored, case-insensitive regex for the
  `NY – 14th St. ` / `LA - ` prefixes. `StudentReserveButton` sits between
  the heart and Get Tickets on UCB shows ("Reserve · Free").
- **Apple Wallet** (`WalletPass`, `AddToWalletButton`): a `.pkpass` is built
  and CMS-signed **on device** (`swift-certificates`, `@_spi(CMS) import
  X509`) for the Student ID (storeCard, `locations` = both UCB venues) or a
  reserved ticket (eventTicket, its venue, `relevantDate`). The QR payload is
  decoded from our rasterized SVG with Vision (CIDetector fallback). Signing
  identity = `PassSigning/pass_cert.pem` + `pass_key.pem` (git-ignored;
  `wwdr_g4.pem` committed); no certificate in the bundle → the button hides.
  **The signing key ships inside the binary** (and the synchronized root
  group copies everything under `ios/UCBShows/`, PassSigning/README.md
  included): an extractor could sign cosmetic passes under this pass type
  id — no payment/identity risk, rotate the certificate if that ever
  matters. `Venue` maps per SOURCE (14th Street, Franklin); an LA **Annex**
  ticket's pass geo-surfaces at Franklin because no verified Annex
  coordinates exist in the repo (don't invent them). Wallet is absent on
  iPad; the button also hides when the ticket has no QR. The app itself uses
  no location services.
- **QR rendering** (`QRRender`): UCB's inline SVG is rasterized once through
  an off-screen `WKWebView` snapshot (430 pt side) into an `NSCache` keyed by
  the SVG (16 entries / 96 MB), concurrent requests coalesced; the ticket
  screen shows the QR at maximum brightness while visible.
- **DEBUG UITEST launch-env hooks** (Support/UITestSupport.swift,
  Support/DebugFixtures.swift, detail view): `UITEST_TAB` (0 Shows /
  1 Tickets / 2 Classes), `UITEST_PUSH_SOURCE=<source id>`,
  `UITEST_TALENT=directory|person|<name>`, `UITEST_SCROLL_CAST=1`,
  `UITEST_CALENDAR_DIALOG=1`, `UITEST_SHARE=1`, `UITEST_SIDEBAR=1` (no-op on
  regular width — there is no drawer on iPad), **`UITEST_FAKE_TICKETS=1`**
  (or launch argument `-UITestFakeTickets`: seeds a signed-in account, a
  sample Student ID and a reserved ticket in memory, never persisted; a
  built pass is also dumped to Documents as `debug_pass.pkpass`),
  **`UITEST_RESTORING=1`** (holds the account in the launch-restore phase to
  capture the "Updating…" wallet state; combine with the fake tickets to put
  a cached wallet behind it).
- **Dependencies**: one SPM package, `apple/swift-certificates`
  (`upToNextMajor 1.0.0`; `Package.resolved` pins 1.19.4 with swift-asn1
  1.7.1 and swift-crypto 4.5.1). A clean clone resolves it on first build.
  `SWIFT_VERSION = 5.0`; the first Swift 6 strict-concurrency blockers are
  `DateUtils`' static `ISO8601DateFormatter`s, the harness's `var failures`,
  and the `Task.detached` captures in `WalletPass`/`PosterPipeline`.

## Class Alerts in-app purchase (1.8)

From 1.8 (build 28) class alerts are a **$9.99 non-consumable** in-app
purchase: product id `com.salimhafid.UCBShows.classalerts`, name "Class
Alerts", not family-shareable. StoreKit 2 only (`Product`, `Transaction`,
`AppTransaction`, `AppStore.sync`); StoreKit's own signature verification
is the only receipt check — no server of ours is involved. Everything else in
the app stays free. Status 2026-10-11: code only; the IAP, the agreement
check and the TestFlight tests are open in TODO.md.

- **Code**: `ClassAlertsAccessPolicy.swift` (Foundation-only, in the logic
  harness: the decision table, grandfathering, the remote-config decoder) and
  `ClassAlertsAccess.swift` (`@MainActor @Observable`: StoreKit reads,
  purchase, restore). `UCBShowsApp` builds one, injects it, sets
  `classAlerts.access` and `onStateChange → classAlerts.accessChanged()`,
  calls `start()` at launch (starts the `Transaction.updates` listener once)
  and `refresh()` on every foreground. Inputs, re-read on each of those and on
  every transaction update: the IAP in `Transaction.currentEntitlements`
  (verified and not revoked; answers offline from StoreKit's cache);
  `AppTransaction.shared` for the StoreKit environment and
  `originalAppVersion` (never `AppTransaction.refresh()`, which can prompt
  for a sign-in); and, outside production only, the TestFlight switch below.
- **States**: `unknown`, `locked`, `unlocked(purchased | grandfathered |
  testFlightFree)`. `decide`: a purchase wins; a sandbox/Xcode build with the
  switch on is `testFlightFree`; grandfathered unlocks; `locked` needs a
  definite "not purchased" plus a definite "not grandfathered" (or a test
  environment, which can't grandfather); anything less certain is `unknown`.
- **Unknown touches nothing.** Locking can delete subscriptions, so a guess
  (an offline first launch, StoreKit unavailable) must never silence a paying
  or grandfathered user. While unknown, `ClassAlertsStore.desired` is nil: the
  reconcile neither creates nor deletes and leaves `classAlertSyncPending`
  as it was, and `accessChanged` queues the owed reconcile once an answer
  lands. The bell
  badge and switches keep reading the saved prefs meanwhile.
- **Locked**: badge 0, switches read Off and are disabled (the store also
  refuses any switch-on), and a paywall leads the Class Alerts sheet — "Unlock for
  <localized price>", Restore Purchase, "One-time purchase. No subscription."
  The paywall **never edits prefs** — they sync through iCloud to the user's
  other devices — it only stops them taking effect. A purchase or restore
  tapped in the sheet switches the master on (asking notification permission)
  or arms prefs that already say On; an unlock that arrives by itself never
  flips a switch. Ask to Buy (`.pending`) and purchases on another device
  arrive through `Transaction.updates`. Restore = `AppStore.sync()`, which may
  ask for the Apple ID password, so only the button calls it.
- **Refunds lock and delete.** A refunded (revoked) entitlement drops out of
  `currentEntitlements` → locked → the reconcile deletes every `alert/`
  subscription — but only if this install subscribed under an unlock that can
  end (`classAlertsRevokeOnLock`: set when a purchased or testFlightFree
  reconcile runs, cleared once the delete lands, device-local). A locked
  install that never subscribed that way leaves them alone: subscriptions
  belong to the iCloud account, and TestFlight shares production CloudKit
  with the App Store build, so a locked TestFlight install that deleted them
  would silence the same account's paid or grandfathered phone. The delete is
  account-wide; another unlocked device re-creates its own on its next
  foreground.
- **Grandfathering**: anyone whose original download is a build before 28
  keeps alerts free (`ClassAlertsAccessPolicy.firstPaywalledBuild`).
  `AppTransaction.originalAppVersion` is the CFBundleVersion of the Apple ID's
  first download, so a reinstall keeps it; builds are plain integers, and a
  non-integer is not grandfathered. **Production only**: Apple documents that
  `originalAppVersion` is always "1.0" in the sandbox, so TestFlight and Xcode
  builds are never grandfathered (the switch below is how testers get it free).
  A production proof is cached in `UserDefaults` `classAlertsGrandfathered`
  so an offline launch starts unlocked. It is device-local and must NOT join
  `CloudSync.defaultsKeys` (another device may use another App Store
  account); never cached false; removed when StoreKit definitively says no
  (a TestFlight build installed over a grandfathered App Store install keeps
  the container). Grandfathering never sets the revoke flag.

**TestFlight switch** — `docs/app-config.json` on `main`, served at
`https://raw.githubusercontent.com/salimhafid/improv/main/docs/app-config.json`:

```json
{"class_alerts": {"testflight_free": false}}
```

`true` unlocks Class Alerts without purchase in builds whose StoreKit
environment is not production: **TestFlight** (`.sandbox`), **Xcode** runs
(`.xcode`), and **DEBUG** builds whose `AppTransaction` can't be read. App
Store builds ignore it and never fetch it. To flip it, edit the value on
`main` and push (`git pull --rebase` first — the scrape bot commits hourly);
no build is needed. Keep the exact key and a JSON `true`/`false` (the Swift
harness checks the committed file; CI doesn't, and pushes to `docs/**` skip
tests.yml). Testers see the change on their next launch or
foreground, up to 5 minutes later (the raw CDN's max-age). It fails closed: a
missing key, a wrong type or an unparseable file reads `false` (an
unparseable copy also drops the cached one); an unreachable CDN falls back to
the last good copy (`app-config.cache.json` in Application Support), else
`false`. Turning it off locks testers who haven't bought, and each install
that subscribed under it deletes its account's `alert/` subscriptions once.
While it is
on, the paywall is hidden, so test purchase/restore with it off.

> **App Review runs in the sandbox, like TestFlight.** With `testflight_free`
> true, a reviewer's install gets Class Alerts unlocked, never sees the
> paywall and can't find the IAP to test — grounds for rejecting the version
> and its IAP. **Keep it `false` from submission until the review decision,
> whenever any build is in review.**

**Xcode runs**: `ios/UCBShows.storekit` (deliberately outside
`ios/UCBShows/`, whose synchronized group would bundle it) defines the
product locally — $9.99, non-consumable, not family-shareable — and the shared
scheme's Run action references it, so ⌘R uses local StoreKit (environment
`.xcode`; no App Store Connect product or agreement needed). Delete or refund
test purchases in Xcode ▸ Debug ▸ StoreKit ▸ Manage Transactions to exercise
the lock. The remote switch applies to Xcode runs too: it must be `false` to
see the paywall. Xcode runs are never grandfathered.

**App Store Connect**: `tools/asc_iap.py`, with the same Admin API key
environment as `tools/asc_pass_cert.py` (`ASC_ISSUER_ID`, `ASC_KEY_ID`,
`ASC_KEY_PATH`):

```bash
.venv/bin/python tools/asc_iap.py status                                     # read-only
.venv/bin/python tools/asc_iap.py create --screenshot paywall.png --dry-run  # GETs only, prints the writes
.venv/bin/python tools/asc_iap.py create --screenshot paywall.png
```

`create` is idempotent: it finds the IAP by product id (or creates it) and
fills in only what is missing or different — the en-US localization ("Class
Alerts" / "Alerts when schools post new classes"), the USD 9.99 price (other
territories follow Apple's equalization), availability in every territory plus
new ones, the App Review note, and the App Review screenshot (a shot of the
paywall; a FAILED or interrupted upload is replaced). Apple doesn't allow
turning Family Sharing off once on; the tool warns if it is. It does **not**
submit: **an app's first IAP must go to review together with an app version**
— add Class Alerts under In-App Purchases on the 1.8 version page before
Submit for Review (`tools/asc_release.py submit` submits the version only).
Selling it also needs the **Paid Applications Agreement** active in App Store
Connect ▸ Business (tax and banking complete); without it the product doesn't
load even in TestFlight, and the paywall shows "Unavailable — Try Again".

Tests: `tests/ios/ClassAlertsAccessTests.swift` (harness: grandfathering,
the `decide` rules, the config decoder, its fail-closed fetch → last-good →
off resolution, and the committed `docs/app-config.json` spelling the key
the app reads) and `tests/test_asc_iap.py` (offline, a fake ASC API).
Not yet observed: a sandbox purchase, restore or refund on a device, and
grandfathering in production.

## Build & release runbook

```bash
cd ios
# bump build number (grep for current value first):
sed -i '' 's/CURRENT_PROJECT_VERSION = <N>;/CURRENT_PROJECT_VERSION = <N+1>;/g' UCBShows.xcodeproj/project.pbxproj
xcodebuild -project UCBShows.xcodeproj -scheme UCBShows \
  -destination 'generic/platform=iOS' -archivePath <path>/Improv.xcarchive \
  archive -allowProvisioningUpdates
xcodebuild -exportArchive -archivePath <path>/Improv.xcarchive \
  -exportPath <path>/Upload -exportOptionsPlist ExportOptions.plist \
  -allowProvisioningUpdates      # destination=upload → straight to ASC
```

- ExportOptions.plist (recreate if missing): method `app-store-connect`,
  teamID `8FKP6A38FJ`, signingStyle automatic, uploadSymbols true,
  destination `upload` (or `export` for a local .ipa — nothing local is
  produced by default), `manageAppVersionAndBuildNumber` false (the build
  number is bumped by hand; Xcode must not rewrite it at upload).
- **Version rule**: a train closes once approved — 1.2, 1.3 and 1.4 are
  closed (builds 19 and 20 were uploaded into 1.3 and are stranded); 1.5
  and 1.6 are also approved; 1.7 (27) was submitted 2026-10-10; new uploads
  use MARKETING_VERSION 1.8 (build 28 onward). The upload fails at
  the very END of a ~15 min export with "Invalid Pre-Release Train", so
  check the train before archiving, not after. Both settings appear twice in
  the pbxproj (Debug+Release) — sed with /g.
- `ITSAppUsesNonExemptEncryption = NO` is baked in — no compliance prompt.
- **From 1.8, before every submission**: `docs/app-config.json` must say
  `"testflight_free": false` (App Review runs in the sandbox — see "Class
  Alerts in-app purchase (1.8)"), and 1.8 itself must carry the Class Alerts
  IAP on its version page.
- `CODE_SIGN_ENTITLEMENTS = UCBShows/UCBShows.entitlements` (aps-environment
  `development` in the file; iCloud container + CloudKit; KVS). The watcher
  writes alerts to both CloudKit environments, so development and App Store
  builds both receive them.
- Wallet passes need `PassSigning/pass_cert.pem` + `pass_key.pem` in the
  tree at build time (git-ignored) — see ios/UCBShows/PassSigning/README.md.
  **Provisioned 2026-09-07 on this Mac**: the key was generated locally and
  the certificate (Pass Type ID cert `W9X9BAT6PU` for
  `pass.com.salimhafid.UCBShows.studentid`, expires **2027-10-07**) was issued
  through the App Store Connect API with an Admin API key
  (`~/.appstoreconnect/private_keys/AuthKey_<key id>.p8`, issuer
  `<issuer id>`) using `tools/asc_pass_cert.py`.
  Build 1.5 (25) is the first build that carries the PEMs. To renew: run the
  same script with a fresh CSR before the expiry; a certificate created from
  someone else's CSR is useless here (its key is not on this Mac — the
  keyless August certificate `9Q4BX69A2Y` still sits in the account and can
  be revoked).
- **"Failed to Use Accounts"** on upload = Xcode's ASC session expired →
  user signs in via Xcode ▸ Settings ▸ Accounts, then retry (no rebuild).
- App record creation is web-only, but everything the version page does —
  create the version, What's New, promotional text, App Review notes, build
  selection, Submit for Review — works through the ASC API with an Admin or
  App Manager key: `tools/asc_release.py` (see its docstring; a new version
  inherits the previous localization, screenshots and review contact, but
  not What's New / promo text). App Privacy answers and the age rating are
  still edited on the web. The live listing's Support and Marketing URL is
  `https://mabbles.org/improv/` (a landing page — the GitHub URL in
  metadata.md was never applied); the Privacy Policy URL is
  `https://github.com/salimhafid/improv/blob/main/PRIVACY.md`.
  Listing copy lives in ios/AppStore/metadata.md; screenshots in
  ios/screenshots/appstore{,-65,-ipad}/ (6.9" 1320×2868 native; 6.5"
  1284×2778 derived via sips resize+crop; iPad 13" 2064×2752). They predate
  the Tickets tab and the Classes redesign.
- `ios/project.yml` (XcodeGen) is the regeneration escape hatch; it mirrors
  the pbxproj's settings, the entitlements path, and the swift-certificates
  package — keep it in step when either changes.

## Simulator verification recipe

```bash
xcrun simctl boot <udid>            # list: xcrun simctl list devices available
# no onboarding to skip; seed the selection directly if you need a non-default one
xcrun simctl spawn <udid> defaults write com.salimhafid.UCBShows selectedTheaters -array "ucb_ny"
xcrun simctl status_bar <udid> override --time "9:41" --batteryState charged --batteryLevel 100
SIMCTL_CHILD_UITEST_PUSH_SOURCE=ucb_ny xcrun simctl launch <udid> com.salimhafid.UCBShows
SIMCTL_CHILD_UITEST_TAB=1 SIMCTL_CHILD_UITEST_FAKE_TICKETS=1 xcrun simctl launch <udid> com.salimhafid.UCBShows  # wallet without a UCB login
xcrun simctl io <udid> screenshot out.png
```

Gotchas learned the hard way:
- `simctl spawn defaults write` writes DEVICE-level prefs that **survive app
  uninstall** — `defaults delete <bundle>` to truly reset (e.g. to get back to
  the out-of-the-box UCB New York selection).
- Wait ~30s after boot or a system notification banner photobombs shots.
- After pushing feed changes, raw CDN needs ~30–60s; verification runs
  should uninstall+reinstall the app to drop stale caches.
- xcodebuild by-name simulator destinations fail if CoreSimulator version
  mismatches Xcode (fix: reboot/open Xcode once); `generic/platform=iOS
  Simulator` always compiles.
- iCloud KVS and CloudKit pushes need a signed-in iCloud account on the
  simulator; without one the app runs fine and `syncIssue` reads "Sign in to
  iCloud…".

## Watchlist — known live outages

- **Second City shows frozen 2026-08-12 → fixed on this branch.** PatronTicket
  stopped sending `custom.Event_City__c`; the `== "Chicago"` Toronto guard
  rejected every instance, `second_city` raised "parsed no showtimes from any
  show page" on every run, and the feed carried a frozen 541-show set
  (`stale: true, scraped_at: null`). The adapter now skips an instance only
  when the field is present and names another city, and reads the stage from
  `showAttributes.venue[].name`. **To confirm after merge**: the next
  scheduled run's log shows `second_city: scraped N`, and
  `sources[second_city].scraped_at` in `docs/shows.json` is no longer null.
- The November 22 talent publish carried the August 31 roster. UCB had
  replaced the directory markup and the DCM grid previously used here.
  On November 23 UTC the hosted publisher refreshed all four groups and
  produced 1,787 unique profiles. The public directory was also verified
  independently from a hosted runner. Partial failures now produce a
  workflow warning with the last successful scrape time.

## Access & conventions

- **GitHub push**: user's fine-grained PAT, supplied in-conversation (not
  stored on disk; scratchpad copies get wiped — re-ask the user if needed).
  Remote `origin` = plain https; push with the token inline. Commits MUST
  use author email `1709833+salimhafid@users.noreply.github.com` (email
  privacy is on; real-email commits are rejected).
- The scrape bot commits every hour or so → **always `git pull --rebase`
  before pushing; on docs/*.json conflicts take the newer feed (usually
  `git checkout --theirs` during rebase of your local commit)**. The
  class-watch bot commits only to `class-watch-state`, never to main.
- **History**: `main` was force-pushed on **2026-08-08** (dropped ≈113 bot
  commits from 07-22 → 08-08) and on **2026-09-04** (every commit rewritten
  for a vendor-name scrub; `deploy.sh` purged). Author/committer dates
  survived, but **no commit hash quoted before 2026-09-04** (run logs, older
  notes, ASC build notes) resolves in today's history — use dates and
  messages, not hashes, when digging.
- Xcode holds the Apple ID session; simulators available include iPhone 17
  Pro Max (6.9" shots) and iPad Pro 13-inch (M5).
- Scraping stack: python3 via `.venv/bin/python` (3.9; CI is 3.12),
  curl_cffi with TLS impersonation rotating `chrome / chrome120 / safari`
  across retries (several sites block plain clients). `cryptography` is a
  requirement (watcher signing).
- Actions secrets: `CLOUDKIT_KEY_ID`, `CLOUDKIT_KEY_ID_PROD`,
  `CLOUDKIT_PRIVATE_KEY` (watcher). Nothing else is secret; feeds are public.
- **No AI co-author trailers on commits** (user decision 2026-07-22; no
  commit in today's history carries one — Salim is the sole human
  contributor).

## Money

$0/month for everything (public-repo Actions + raw CDN). The only recurring
cost anywhere is Apple's $99/yr developer program, which also covers
CloudKit, APNs, iCloud KVS and the Wallet pass type id. From 1.8 the one
income is the $9.99 Class Alerts purchase, paid out by Apple net of its
commission under the Paid Applications Agreement.
