# TODO.md — open items, watchlist, and likely next steps

## App 1.9.3 and the audit (2026-12-21)

- [x] 1.9.3 (37) archived and uploaded to App Store Connect 2026-12-21
      21:28 UTC, for TestFlight.
- [x] **1.9.3 (37) submitted for review** 2026-12-21 at 23:52:39 UTC, after
      1.9.2 (36) was approved: version
      `cf783df3-e35b-4822-9e87-ba5f3911b94c`, build
      `62d28e96-3010-40d4-986b-ded195b00273`, submission
      `504c5c3c-4046-43b4-8f6d-c21bcc20ead1`.
- [x] CloudKit: only the server key's user can create alerts (CONTEXT.md,
      audit). Tested by writing and deleting a record in both environments.
- [ ] On a device: a real ticket QR still scans, Add to Wallet still works,
      a real class alert arrives and opens its class.
- [ ] Turn on Dependabot alerts for the repository.

## Redeployment after the repository was disabled (2026-12-21)

See CONTEXT.md, "the GitHub repository was disabled".

- [x] **CloudKit key replaced 2026-12-21.** New server-to-server key
      "improv-app-updates" registered in CloudKit Console for development
      and production (one key pair; private key at
      `~/.cloudkit/improv_s2s_key.pem` on the owner's Mac and in this
      repository's Actions secrets). `watcher.py --test` wrote to
      development (its `__test__` record could not be deleted) and the
      read-only diagnostic read production. Run 50868175773 baselined all 11
      schools silently; alerts start with the next new class. The old key
      "class-watch" is still registered and can be removed in the Console.
- [x] **1.9.2 (36) submitted for review** 2026-12-21 at 18:09:35 UTC: version
      `7b770ef0-6dd6-4405-87d4-435862fda6eb`, build
      `347204b2-e2cf-45bc-afbd-a18d16f8e69d`, submission
      `314cd927-99cc-4d8b-b4bc-54385947e019` (WAITING_FOR_REVIEW, automatic
      release after approval). Not run in a simulator first: Xcode 27.3
      needed its first-launch components installed (admin password). The
      app's feed code was instead compiled for macOS and loaded all three
      feeds and app-config.json from the live address. Next app change must
      bump past 36.
- [x] Privacy policy URL set to `https://salimhafid.com/improv-app/privacy/`
      on the pending app info (the API accepts it there; the live app info
      keeps the old link until 1.9.2 is approved).
- [x] Workflows pushed 2026-12-21 after the `gh` login was given the
      `workflow` scope. First `update.yml` run (50867251334) succeeded:
      UCB shows and classes refreshed from the runner, one commit, Pages
      rebuilt. Scheduled for 04:17 and 16:17 UTC.
- [ ] **UCB from other networks.** The `chrome` client profile works from
      GitHub's runner but gets HTTP 520 from the owner's Mac, where only the
      `safari` and `firefox` profiles get 200; an honestly labelled request
      gets 403 everywhere tried. If the runner starts failing the same way,
      that source keeps its last good data. Asking UCB for access is the
      durable answer.
- [x] Talent refreshed on run 50868175773 (all four groups) once the
      back-off stamp left by a failed local run was cleared. Running
      `publish_static.py` from the owner's Mac fails UCB with HTTP 520 and
      writes that back-off into `docs/talent.json`: don't commit feeds built
      there.
- [x] Xcode's components were installed by the owner on 2026-12-21, and
      1.9.2 (36) was then run from a fresh install on an iPhone 13 mini
      simulator (iOS 27.0): Shows and Classes loaded from
      `https://salimhafid.com/improv-app/` with no saved data to fall back
      on. The talent directory screen was not opened there.
- [x] Talent roster refreshes monthly (`_ROSTER_INTERVAL`, owner's choice).
- [ ] Ask GitHub Support why `salimhafid/improv` was disabled.
- [ ] Decide about `sources/annoyance.py` and ThunderTix's robots.txt.

Companion to [CONTEXT.md](CONTEXT.md). As of November 28, 2026, Improv
1.8.2 (32) is live, 1.9 (34) is waiting for review, and the Class Alerts in-app purchase is approved.

## UCB sign-in after the December account redesign (1.9.1)

- [x] Fix merged to main 2026-12-08 (from `fix/student-ticket`): the sign-in
      sheet recognises UCB's redesigned account pages by WordPress's
      `logged-in` body class; reserved cards, the "claimed" banner and a
      spent weekly allowance are read from the new markup. The page-reading
      scripts were run read-only against a live signed-in student account.
- [x] **1.9.1 (35) uploaded** 2026-12-08 18:13 UTC (TestFlight, VALID; build
      `d3c496e9-6a97-4850-b082-de8b65ddbbfa`). 1.9 is live, so its train is
      closed. Next app change must bump the build past 35.
- [x] **1.9.1 (35) submitted for review** 2026-12-08 at 18:19:23 UTC:
      version `31564de2-9b5a-48cb-bcdf-af4d4ea70060`, submission
      `3985142c-51d0-493f-b359-6dcebec3dfb9` (WAITING_FOR_REVIEW, automatic
      release after approval). What's New: ios/AppStore/whatsnew-1.9.1.txt.
      Submitted before the device checks below were done.
- [ ] On a device: sign in from a show page and confirm the sheet closes by
      itself, the wallet lists reserved shows with titles and times, and the
      sign-in survives force-quitting the app.
- [ ] A real in-app claim (the test account's weekly allowance was spent;
      it resets 2026-12-15).

## Instructor alerts (1.9)

- [x] Watcher and app code merged 2026-11-28 (CONTEXT.md, "Instructor alerts
      and WGIS cadence"). Version set to 1.9 (34). The watcher half is live
      once the running chain hands over; the app half needs a release.
- [x] **1.9 (34) archived and uploaded** 2026-11-28 22:17 UTC (TestFlight).
- [x] **1.9 (34) submitted for review** 2026-11-28 at 22:27:42 UTC, replacing
      1.8.3 (33): the 1.8.3 submission `e3e7c015…` was withdrawn while still
      waiting for review (the version went to DEVELOPER_REJECTED), the same
      version record (`d9d98096-92e3-424e-b7c7-6dfe3c0a8988`) was renamed
      to 1.9 and given build 34 (`32ec8518-2c8c-4002-b8df-cea459b809f7`),
      and it was submitted as `42bf225a-dbb0-49b6-a951-c822343d0561`
      (WAITING_FOR_REVIEW, automatic release after approval). App Store
      Connect refuses a second version while one is in review (409), which
      is why 1.8.3 was replaced rather than followed. 1.8.3 never shipped;
      1.9 carries all of its fixes. Next app change must bump past 34.
- [ ] On a device with Class Alerts unlocked: add a name, confirm no
      subscription error in the sheet (production must accept the longer
      `ANY categories IN` list), and confirm a name alert arrives.
- [x] The iOS 18 notification-tap crash was reproduced on an iOS 18.6
      simulator with the pre-fix build (UIKit main-thread assertion from
      `NotificationRouter.didReceive`) and is gone with the fix.

## Notification taps, instant classes, scrolling (1.8.3)

- [x] Code and tests merged 2026-11-28; details in CONTEXT.md, "2026-11-28
      fix pass". Version set to 1.8.3 (33).
- [x] **1.8.3 (33) archived and uploaded** 2026-11-28 19:48 UTC from a Mac
      with no Xcode account: `xcodebuild` signed and uploaded with an App
      Store Connect API key (`-authenticationKeyPath/-KeyID/-KeyIssuerID`
      with `-allowProvisioningUpdates`). The key is "Improv release (Claude
      Code)", (key id in the owner's private notes), Admin, at
      `~/.appstoreconnect/private_keys/AuthKey_<key id>.p8` on that Mac.
      1.8.2 (32) was already live, so 1.8.3 is a new version
      (`d9d98096-92e3-424e-b7c7-6dfe3c0a8988`).
- [x] **1.8.3 (33) submitted for review** 2026-11-28 at 19:52:07 UTC. App
      Store Connect reported `WAITING_FOR_REVIEW` for the version and for
      submission `e3e7c015-76ee-4521-b9c5-704de04b9c12` (build
      `57c7ab8f-a651-4869-80b7-7c9a8ef740ab`), with automatic release after
      approval. Next app change must bump the build past 33. **Withdrawn the same day and replaced by 1.9 (34).**
- [x] **New Wallet pass certificate** `PD58VPH7LF` (expires 2027-12-28) issued
      with `tools/asc_pass_cert.py`, because the earlier PEMs were not on
      that Mac; its key was generated there. `W9X9BAT6PU` and `9Q4BX69A2Y`
      are still valid in the account and were left alone.
- [ ] Confirm with a real UCB account that a login made from a class or show
      page survives force-quitting the app.

## UCB sign-in (1.8.2)

- [x] Verified that UCB checkout and the student wallet share their session,
      a remembered WebKit cookie survives a cold launch, and explicit sign-out
      survives another launch. A clean iPhone simulator opened UCB’s live login
      form and a show’s ticket page. Personal-account authentication and purchases
      were outside these checks.
- [x] Submitted build 32 on November 24, 2026 at 7:48 p.m. Eastern. App Store
      Connect reported `WAITING_FOR_REVIEW` for submission
      `7cb16cb5-353c-4e34-b499-35d43278b3a1`, with automatic release after approval.

## Feed refresh and class alerts (1.8.1)

- [x] Deployed the updated class catalog, class watcher and talent directory.
      The live app decoded 460 classes, 1,597 shows and 1,787 people. CloudKit
      accepted nine new UCB class alerts. The next scan found no duplicates.
- [x] Archived and signed 1.8.1 (31). Release notes and the automatic release
      setting are in App Store Connect.
- [x] Submitted build 31 for review on 2026-11-23 at 06:05:58 UTC.
      App Store Connect verified `WAITING_FOR_REVIEW` for version 1.8.1 and
      submission `bb29c80d-8d9a-4b77-9d6f-119f5b68df6a`, with automatic
      release after approval.

## Class details + alert deep links (2026-11-10)

- [x] Merged to main and live: descriptions, full schedules and `location`
      for every class source (per-class pages for Magnet and WGIS fetched once,
      cached via `detail_done`; WGIS's page schedule overrides the listing's).
      A one-off forced class run published them on 2026-11-10 23:58 UTC.
- [x] Brooklyn CC classes moved from the dead Squarespace collection (empty
      since about 2026-11-08) to Crowdwork. Every BCC class id changed, so the
      watcher's next non-UCB scan sends BCC subscribers one summary push.
- [x] **1.8 (30) submitted for review** 2026-11-12 01:10 UTC together with
      the Class Alerts IAP (submission `41a7a9c3-f29d-4650-abdb-2ba2ee853abb`,
      both WAITING_FOR_REVIEW). It replaced the 1.8 (29) submission, withdrawn
      before review started so the student-ticket fix ships in 1.8. Recipe:
      the IAP's own page "Add for Review" starts the draft; the version is
      added to that draft via the API and submitted. Next app change must
      bump the build past 30.
- [x] **UCB free student tickets** (fixed in build 30). UCB redesigned its
      pages in November 2026: the reserve control is the ticket picker's
      "Student Ticket" radio (`input[data-student-claim]`), the ID card is
      `.ucb-id-card--student`, and the student-tickets page has Upcoming /
      Past / Cancelled tabs sharing one card markup. `UCBSession` reads the
      new markup, verified against the live signed-in pages. Not verified
      live: an actual claim, the "already reserved" banner after one, and an
      Upcoming card's release button (no ticket was reserved to test).
- [x] CloudKit `ClassAlert.url` (String, no index): added to development in
      CloudKit Console and deployed to production 2026-11-11. Server-key writes
      never create schema, so development did not learn it by itself; alerts
      sent in between went out without the url (none lost).
- [x] `class-watch.yml -f mode=test` passes again (2026-11-11); the
      2026-11-10 "Invalid container to get datastore" failures did not recur.
      It could not delete its `__test__` development record that run.

## Release

- [x] **Ship 1.5** — done 2026-09-07 via `tools/asc_release.py`: version 1.5
      created, What's New + promo text set, App Review notes rewritten, build
      **25** (the first with Wallet pass signing; 24 hides Add to Wallet)
      attached, submitted (submission `bc15d605…`, WAITING_FOR_REVIEW).
- [x] **1.5 approved** — verified READY_FOR_DISTRIBUTION on 2026-09-08;
      that version train is closed.
- [x] **Submit 1.6 (26)** — submitted 2026-09-08 at 21:48:26 UTC, with
      release notes, review notes, inherited contact and screenshots verified.
      Version and submission both report WAITING_FOR_REVIEW; release is
      automatic after approval. Submission: `ed477148-5b78-43d4-a963-ada1ab0d0a95`.
      New builds must bump CURRENT_PROJECT_VERSION (both configs) past 26.
- [x] **1.6 approved** — verified READY_FOR_DISTRIBUTION on 2026-09-17.
- [x] **v3 class-alert subscription template deployed to production** —
      2026-10-09: development learned it on probe run 38000890535 (school
      EQUALS + categories LIST_CONTAINS_ANY); CloudKit Console → Deploy Schema
      Changes (diff showed no record type, index or role changes) → "Changes
      Deployed"; probe run 38002232662 then reported `production / ucb-v3:
      subscription type accepted; title/body payload verified`.
- [x] **Submit 1.7 (27)** — uploaded 2026-10-09; version 1.7 created, What's
      New + promo text set, build 27 attached and submitted 2026-10-10 04:06
      UTC (submission `8894a56c-9bd0-4f72-ab32-984778e00c95`,
      WAITING_FOR_REVIEW, releases automatically on approval).
- [ ] **After 1.7 is approved**, confirm on the phone. It carries: one push
      per class (one `ANY categories IN` subscription per school), taps open
      the class, foreground class-feed refresh, instructor names on a class
      page linking to their UCB bio (else a Google search). Then confirm on the phone:
      one banner per new UCB class ("New class at …" / name / instructor /
      category, no wrapped lines), tap lands
      on the class.
- [ ] **1.8 (28): Class Alerts in-app purchase** — design and runbook in
      CONTEXT.md, "Class Alerts in-app purchase (1.8)"; listing text in
      ios/AppStore/metadata.md.
  - [ ] **Paid Applications Agreement** active in App Store Connect →
        Business, tax and banking complete. Without it the IAP can't be sold
        and the product doesn't even load in TestFlight.
  - [x] **Create the IAP** — done 2026-10-11: `6821749802`
        `com.salimhafid.UCBShows.classalerts`, READY_TO_SUBMIT, en-US
        localization, USD 9.99 (other territories by Apple's equalization),
        175 territories + new ones, review note, review screenshot COMPLETE
        (paywall captured with `UITEST_PAYWALL_PRICE`). The first `create`
        stalled in an SSL read for 18 min and had to be killed; the rerun
        (idempotent) finished in under 90 s.
  - [x] **Upload build 28** — 1.8 (28) archived and uploaded 2026-10-11.
  - [ ] **TestFlight test of build 28** with `testflight_free` false: the
        paywall shows the price; a purchase (sandbox, not charged) unlocks and
        switches alerts on; Restore Purchase unlocks a reinstall or second
        device; alerts still arrive afterwards. Then flip the switch to true,
        confirm testers unlock without buying on a foreground (≤ 5 min), and
        flip it back. In Xcode, refund via Manage Transactions and check the
        `alert/` subscriptions are deleted once.
  - [ ] **Keep `testflight_free` false whenever a build is in review.** App
        Review runs in the sandbox like TestFlight; `true` unlocks alerts for
        the reviewer, hides the paywall, and the IAP can't be found.
  - [ ] **Submit the IAP with 1.8**: an app's first IAP can only go to review
        with an app version. 1.7 is live, so create version 1.8, attach
        build 28, add Class Alerts under In-App Purchases on the version
        page, set the 1.8 review notes and the description's "(a one-time
        in-app purchase)" wording from metadata.md, then submit.
  - [ ] **After 1.8 is live**: confirm an App Store install first downloaded
        before build 28 shows alerts unlocked ("Included free…") and keeps
        its subscriptions, and a fresh install sees the paywall —
        grandfathering can only be observed in production.
- [ ] **Verify physical-device class banners**. Pushes arrive in Notification
      Center, but the user reports no banner while backgrounded/locked. Check
      Banners, Lock Screen, Immediate Delivery and Focus on the phone, then
      observe actual delivery. New app diagnostics expose restricted settings
      and link directly to notification settings; they are not yet released.
- [x] Support / Privacy URLs confirmed 2026-09-07: the live Support and
      Marketing URL is `https://mabbles.org/improv/` (a working landing page,
      deliberately kept — not the GitHub URL metadata.md used to list);
      Privacy Policy URL is `https://github.com/salimhafid/improv/blob/main/PRIVACY.md`.
- [x] App Review notes on 1.5 now match `ios/AppStore/metadata.md` (optional
      UCB account, CloudKit pushes, iCloud sync); the old "no account or
      login" text is gone.
- [ ] App Privacy answers in ASC (web-only, no API): re-read against
      PRIVACY.md — nothing collected by us, CloudKit subscription for class
      alerts, iCloud KVS for settings/saved shows. Unchanged since 1.4 and
      not re-checked this round. 1.8's Apple-processed purchase adds nothing
      collected by us; re-check before submitting 1.8.
- [ ] A demo UCB student login for App Review (the reserve / QR / Wallet flow
      is invisible without one). 1.5's notes state the flow needs an enrolled
      UCB student account and that the rest of the app reviews without one.

## Watchlist (check occasionally; all fail-soft)

- [ ] **Second City shows** were frozen 2026-08-12 → 2026-09 (PatronTicket
      dropped `Event_City__c`; the Toronto guard rejected everything). Fixed
      on this branch; confirm on the first scheduled run after merge that
      `second_city.scraped_at` in `docs/shows.json` is no longer null and the
      count moves off 541. The stage now comes from `showAttributes.venue`
      — the blank-venue rate (68 % of the frozen carry) should drop; if it
      doesn't, the field moved again.
- [ ] Confirm that all four talent groups advance their `scraped_at` on the
      first production sweep with the WordPress REST adapter.
- [ ] **A failing source is due every run** (its `scraped_at` stays null), and
      the cron is now hourly: a broken Second City costs ~91 requests/hour
      until fixed. Consider a failure back-off in `run_sources` like the
      talent sweep's.
- [ ] Annoyance meta enrichment (descriptions/images) is partial whenever
      ThunderTix 429s mid-run; self-heals daily. If chronically bad, add
      per-URL carry-over like the UCB detail cache. (180-day horizon ≈ 80
      productions/run — watch 429 frequency.)
- [ ] UCB shows pagination (`?_page=N`) stops when a page adds nothing new,
      capped at `_MAX_PAGES = 8` — no page-size assumption any more. If UCB's
      feed count ever snaps back to exactly one page (88/city today), WPGB
      stopped server-rendering history pages; if LA ever needs > 8 pages the
      cap truncates silently.
- [ ] Second City classes ride `/_next/data/<buildId>/find-a-class/chicago.json`;
      a Next.js build mid-scrape 404s once (fail-soft, carries). Chronic
      failure likely means the route or payload shape changed.
- [ ] Detail-enrichment: budget 400 fetches/run plus an 8-minute wall-clock
      deadline (bios: 150 + 5 minutes). Live first-time targets are ~247 UCB
      shows + ~70 Magnet URLs, so a backlog converges in one or two runs via
      `detail_done`; a source that starts hanging (not erroring) now costs at
      most the deadline.
- [ ] Playground depends on a hardcoded Google Calendar id (in
      sources/playground.py). If the theater regenerates it, the source
      raises and carries; re-extract the id from their show-calendar page
      (`calendar.google.com/calendar/embed?src=…` in the Canva HTML).
- [ ] GitHub Actions cron starvation: the scrape cron moved to hourly (`23 * *
      * *`) because a 3-hourly one was delivered 2–5×/day. If delivered
      cadence drops again, the same trick (more ticks, cheap no-ops) is the
      only lever short of a real scheduler. The bot's own commits keep the
      workflow from being auto-disabled at 60 days of repo inactivity.
- [ ] **Class-alert watcher on Actions** (`class-watch.yml`): a job that loops
      and re-dispatches itself ~24 h/day is a serverless cron, which GitHub's
      Actions usage policy lists as prohibited. Never enforced so far; if the
      workflow is ever disabled, alerts stop. A real host (or accepting a
      slower scheduled cadence) is the fallback plan. Related: up to ~720
      `class-watch-state` commits/day because `updated` is rewritten every
      scan (it doubles as the `--all-if-stale` stamp — a second "last scanned"
      stamp would let it commit only on id changes); a one-shot `ucb|all|both`
      dispatched while a chain is live runs concurrently and can double-alert.
- [x] **UCB location-tag blind spot** — public sessions without a `LOC_*` tag
      now use their venue metadata in the feed and watcher. Live event `41946`
      demonstrated the old exclusion. UCB's polling target is now two minutes,
      and its alerts are sent before the daily non-UCB crawl. Elf Lyons `42589`
      was detected and accepted by CloudKit Thursday at 6:04 p.m. EDT; preserved
      data cannot prove why the reported morning listing wasn't detected then.
- [ ] ASC screenshots predate the Second City / Logan Square / Playground
      additions, the Classes redesign (school folders) and the **Tickets** tab
      (no set has a wallet shot), and the iPad shot still shows the retired
      "All Theaters" row and "Change City" footer. A
      refresh would show the current app (recipe in CONTEXT.md; wallet via
      `UITEST_FAKE_TICKETS=1`).
- [x] **Production push receipt on a physical device**: the owner-only test
      wrote to production at `2026-09-08T20:32:32Z` (run `34275363613`), and
      the user confirmed receipt on their phone. Temporary test objects were
      removed; the record cleanup retry succeeded in run `34275715138`.
- [x] **UCB production subscription recovery (2026-09-08)**: record writes,
      exact queries, and owner-only phone push receipt succeeded, but native
      registration failed with a missing `notif_title_loc_arg_0` production
      schema field. Earlier REST probes used incorrect notification-title wire
      names and did not check the returned settings, so query-shape acceptance
      after two schema promotions did not establish native compatibility.
      The corrected probe reproduced the exact failure; the title-bearing
      templates are now deployed. Run `34278590602` verified all three shapes'
      full title/body configuration in both environments at 21:05 UTC.
      After the user reopened the app, read-only run `34280552493` at 21:26 UTC
      confirmed 14 persisted production app subscriptions (13 UCB v2 categories
      and one school-only), all with visible alerts on record creation. Native
      registration has recovered. Individual preference values are not logged;
      natural new-class push receipt was not observed during verification.
      Evidence and diagnostic modes are in CONTEXT.md's failure runbook.

## Open items left by the 2026-09-07 fix pass

Skipped or deferred by the fixing agents, with the reason — none are bugs
that break the build.

- [ ] **Wallet signing key ships in the binary** (`PassSigning/`): an extractor
      could sign cosmetic passes under our pass type id. Accepted for now;
      rotate the certificate if it ever matters. Also pin `swift-certificates`
      tighter than `upToNextMajor 1.0.0` — `@_spi(CMS)` is not covered by
      semver.
- [ ] **LA Annex coordinates**: `Venue.forSource` maps every `ucb_la` ticket to
      Franklin, so an Annex ticket's Wallet pass geo-surfaces a block away.
      Needs verified coordinates for a per-`venueLabel` map — none exist in
      the repo, do not invent them.
- [ ] **Swift 6 readiness**: `SWIFT_VERSION = 5.0`. Known blockers under
      strict concurrency: `DateUtils`' static `ISO8601DateFormatter`s, the
      harness's `var failures`, `Task.detached` captures of
      `UIImage`/`Ticket`/`SigningIdentity` in `WalletPass.pass(for:)` and the
      `NSString` key in `PosterPipeline`. Also the dead project-level
      `IPHONEOS_DEPLOYMENT_TARGET = 17.0` (target is 18.6) and the
      `#available(iOS 18.0, *)` else-branches in `Modifiers.swift`.
- [ ] **Localisation**: the app is English-only; `Localizable.strings` sits at
      the bundle root and holds only the `CA_TITLE`/`CA_BODY` passthroughs
      that CloudKit pushes need. The first real `en.lproj` localisation must
      migrate that file or pushes lose their titles.
- [x] iCloud KVS **last-writer-wins ping-pong** for `tickets.json`: device B
      signing out publishes an empty wallet and device A re-pushes its own. B
      now ignores it (`ucbWalletSignedOut`) until its next confirmed sign-in.
- [ ] `CloudSync.pushFile` is not held back until the initial KVS sync, so a
      heart in the first seconds after a fresh install can be overwritten by
      the cloud copy — needs a merge in `GoingStore.reloadFromCloud`.
- [ ] **Mixed-city day sections** in the I'm-Going list take Today/Tomorrow
      from the first show's zone (`DaySection.group`); keying sections on
      city+day would change the grouping — product decision.
- [ ] The Classes tab shows each stale school's last successful refresh.
      The Shows sidebar could also display per-source freshness.
- [ ] `ShowsStore.sections` memo key does not include the moving 6-hour grace
      cutoff, so between 00:00 and 06:00 a show crossing the line waits for
      the next key change to drop out. `ClassItem.hasKeyword` tolerates `+s`
      plurals but not `+es`. `SearchText.normalized` does not apply the
      `nameKey` Latin-letter fold (typing "soren" won't find "Søren").
- [ ] `QRCodeView` keeps the previous image if a new SVG fails to render;
      `UCBSignInView` shows no message when a detected sign-in turns out
      `.signedOut` (the sheet just stays up on the login form).
- [ ] Arlo class data: `Categories[0]` / `AdvertisedOffers[0]` are taken
      arbitrarily and the real description lives on the eventtemplate (one
      extra request per template) — product/API call.
- [ ] `run_tests.sh` writes `~/Library/Preferences/improv_logic_tests.plist`
      and creates `~/Library/Application Support/UCBShows/` (no `UserDefaults`
      suite / cache-dir injection point yet; tests reset state explicitly so
      runs stay order-independent).
- [ ] `class-watch.yml` `mode: test` tests development only (`--test` is
      dev-only; production needs `--test-prod` from a shell).
- [ ] Non-UCB `comedy_types` are now genre-only (Crowdwork allow-list, Second
      City rating/policy tags dropped, BCC rooms → venue): watch the filter
      chips after the first live run for anything that disappeared and
      shouldn't have.

## Nice-to-haves (discussed, not committed)

- [x] ~~UCB online classes~~ — DONE: scraped as `ucb_online` (Arlo LOC_Online,
      16 offerings), alertable in Class Alerts, and shown as a "UCB Online"
      folder in the Classes tab whenever a UCB campus is selected (pseudo-city
      `Online`, Eastern time). WGIS `/onlineclasses` (~7 open workshops) is
      still unscoped — same question.
- [x] ~~Second City stage/venue~~ — DONE on this branch: stage from
      `showAttributes.venue[].name`, slug heuristic as fallback. Verify live.
- [x] ~~Brooklyn CC polish~~ — DONE on this branch: Squarespace categories
      (rooms) map to `venue`/`venues`; class start dates parse out of product
      titles when the title carries a day.
- [ ] Arlo satellite locations (Austin, Pittsburgh, Edinburgh) if the app ever
      expands beyond NY/LA/Chicago.
- [ ] WGIS class enrichment (0% descriptions/images — needs per-workshop
      detail-page fetches) and show prices (cost.formatted is in the API;
      shows have no price field in the feed model today).
- [ ] iO Fest passes appear as "shows" (they're ticket bundles); Annoyance
      "CLASS:"-titled ThunderTix entries duplicate Crowdwork classes —
      both could use tagging/dedupe.
- [ ] Cast/talent for non-UCB theaters (no structured data found so far;
      Second City's patronticket blob has no lineup info). UCB `cast_members`
      may also name *teams* (`/people/<team-slug>/`) that never resolve in the
      directory.
- [ ] Hosted OG interstitial pages so *pasted* links get custom previews —
      **explicitly skipped by user** (needs a GitHub org for generic Pages);
      revisit only if asked.
- [ ] Tonight home-screen widget — built once (build ~1), removed by user
      request when cutting bandwidth. The code is in git history, but note
      that `main` was rewritten on 2026-09-04, so search by message/date
      (`git log --all -- 'ios/UCBWidget/*'`), not by old hashes.
- [ ] Talent directory: the GROUP_TERMS mapping in sources/ucb_talent.py is the
      extension point if UCB adds rosters (e.g. touring companies).
- [x] Watcher payload: `classIDs` now carries feed ids and the app opens
      the tapped class from it (1.7). `count` is still unread.

## Docs debt

- [x] ~~Root README.md describes the Cloud Host era~~ — DONE 2026-08-08.
- [x] ~~Collapse ShowsService / ClassesService / TalentService~~ — DONE
      2026-08-13 (`FeedService<Payload>`).
- [x] ~~UCBapp.md predates the raw-CDN move~~ — refreshed 2026-09-07 along
      with CONTEXT/README/ios README/PRIVACY/metadata.
- [ ] `ios/UCBShows/PassSigning/README.md` is copied into the app bundle by
      the synchronized root group (harmless; an `explicitFolders` exception
      would keep it out — but the PEM lookup must keep working).
- [ ] Keep `ios/project.yml` in step with the pbxproj whenever a build
      setting, entitlement or package changes (it was two trains stale).

## Session hygiene reminders (for the next Claude)

- Re-ask the user for the GitHub PAT when pushing (never stored on disk).
- Always `git pull --rebase` before pushing (the scrape bot commits hourly);
  keep the newer docs/*.json on conflicts.
- Rate-limit empathy: ThunderTix ≤3 concurrent; don't loop full-scrape tests
  back-to-back against it — and don't hammer ucbcomedy.com while it is
  already answering 202.
- After any app-code change that ships: bump CURRENT_PROJECT_VERSION (both
  configs), archive, upload, commit — the full runbook is in CONTEXT.md.
- Before any App Review submission: `docs/app-config.json` on `main` must
  say `"testflight_free": false`.
- Run `./run_tests.sh` (Python + Swift harness) before committing; CI only
  runs the Python half.
