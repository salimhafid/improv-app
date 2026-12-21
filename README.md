# Improv — live comedy shows, classes & talent

**Improv** is a free iOS app that aggregates upcoming live-comedy shows,
classes, and UCB talent across **New York, Los Angeles, and Chicago** —
eleven theaters (plus UCB's online classes), one feed, zero backend cost.
From 1.8, class alerts are a one-time $9.99 in-app purchase (free for anyone
who installed earlier); everything else stays free.

- App Store: **Improv** (bundle `com.salimhafid.UCBShows`)
- Feeds (this repo, served from GitHub's raw CDN):
  [shows.json](https://raw.githubusercontent.com/salimhafid/improv/main/docs/shows.json) ·
  [classes.json](https://raw.githubusercontent.com/salimhafid/improv/main/docs/classes.json) ·
  [talent.json](https://raw.githubusercontent.com/salimhafid/improv/main/docs/talent.json)

> **Deployment as of 2026-12-21:** one GitHub Actions run twice a day builds
> the feeds into `docs/`, which GitHub Pages serves at
> `https://salimhafid.com/improv-app/`. Class alerts are checked in the same
> run. The diagram below describes the earlier, more frequent setup; see
> CONTEXT.md, "the GitHub repository was disabled".

## How it works

```
Hourly feed publish from the running watcher, backed by a GitHub Actions cron
  → publish_static.py  (LOCAL_STORE_DIR=docs — the checkout IS the state)
      scraper.py   → docs/shows.json    (hourly UCB calendars, other venues daily)
      classes.py   → docs/classes.json  (hourly UCB availability, other schools daily)
      talent.py    → docs/talent.json   (four UCB WordPress talent rosters)
  → commits changed feeds

Class alerts: a second Actions workflow (watcher.py) scans UCB every ~2 minutes
(other schools daily) and writes one CloudKit record per new class; devices that
opted in receive them as push notifications (one subscription per school, so one
push per class). After a detection it dispatches a classes-only publish, so the
class reaches the feed within minutes. State lives on the `class-watch-state`
branch.

iOS app (ios/) fetches the raw-CDN JSON (URLSession's default cache policy →
ETag/304 revalidation). TestFlight/Xcode builds also read the hand-edited
docs/app-config.json (a switch that unlocks class alerts without the purchase
for testers; App Store builds ignore it).
```

There is no server: the scrapers run on Actions, and the repo's `docs/`
folder is both the previous-run state (per-source cadences and enrichment
caches carry across runs) and the published content. The only services
beyond the repo are Apple's — CloudKit for class alerts and iCloud
key-value storage that mirrors each user's own settings.

### Theaters

| City | Sources |
|---|---|
| New York | UCB, Brooklyn Comedy Collective, Magnet Theater, WGIS |
| Los Angeles | UCB, WGIS |
| Chicago | The Second City, iO Theater, The Annoyance, Logan Square Improv, The Playground Theater |
| Online | UCB Online (classes only) |

### Resilience model

Every source is fail-soft: a scrape failure — or a suspicious 200-OK page
that parses to zero items — keeps that source's last-good data (flagged
stale) instead of wiping it from the feed. Detail/bio enrichment is budgeted
per run (request count and wall-clock) and converges across runs; transient
fetch failures are retried rather than cached as empty. `publish_static.py`
refuses to overwrite a feed with emptiness when no source contributed items.
Upcoming-ness is judged in each venue's own timezone, so evening scrape runs
don't drop that night's remaining shows.

Several sites sit behind Cloudflare, so all fetching uses
[`curl_cffi`](https://github.com/lexiforest/curl_cffi) with browser TLS
impersonation (rotating fingerprints across retries). Adapter-specific
protocols (WP Grid Builder pagination, ThunderTix calendar feeds, Crowdwork
APIs, Next.js data routes, a Google Calendar ICS behind a Canva site) are
documented per source in [CONTEXT.md](CONTEXT.md).

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# run one adapter ad hoc
.venv/bin/python -c "from sources import magnet; print(len(magnet.fetch()))"

# full offline test suite (Python scrapers/aggregators + Swift app logic)
./run_tests.sh
```

CI (`.github/workflows/tests.yml`) runs the Python half on every push to
`main`; the Swift logic harness runs locally only.

The iOS app lives in `ios/` (SwiftUI; one Swift package dependency,
[`swift-certificates`](https://github.com/apple/swift-certificates), used to
sign Apple Wallet passes on device — Xcode resolves it on first build); open
`ios/UCBShows.xcodeproj`. Architecture notes: [ios/README.md](ios/README.md).
The complete as-built reference — every source's quirks, the class-alert
watcher, the build/release runbook, simulator recipes — is
[CONTEXT.md](CONTEXT.md); open items are in [TODO.md](TODO.md).

## Privacy

No accounts of ours, no analytics, no tracking. The app offers an optional
sign-in to a **UCB** account (on ucbcomedy.com, inside the app) for
reserving free student tickets; that session stays on the device. The Class
Alerts purchase is processed entirely by Apple; the app checks it on device
with StoreKit and sends nothing to us. See [PRIVACY.md](PRIVACY.md).
