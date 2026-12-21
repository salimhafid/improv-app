#!/bin/bash
# Run the whole offline test suite: Python (scrapers + aggregators) and the
# Swift harnesses (compiled straight against the app sources, no Xcode test
# target). The suites are independent, so they build and run side by side, a
# few at a time (JOBS overrides how many). Each writes its own log; a failing
# one's is printed whole, and any failure fails the script.
set -euo pipefail
cd "$(dirname "$0")"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/improv-tests.XXXXXX")"
JOBS="${JOBS:-4}"
APP=ios/UCBShows
suites=()

mkdir "$WORK/bin"
# The logs stay behind; the binaries don't.
trap 'rm -rf "${WORK:?}/bin"' EXIT
trap 'kill $(jobs -rp) 2>/dev/null; exit 130' INT TERM

# suite <name> <command...>: run it in the background once a slot is free.
suite() {
  local name="$1"
  shift
  while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do sleep 0.1; done
  suites+=("$name")
  (
    status=0
    "$@" >"$WORK/$name.log" 2>&1 || status=$?
    echo "$status" >"$WORK/$name.status"
  ) &
}

# swift_suite <name> <sources...>: compile a macOS command-line binary and run
# it. Only files free of UIKit/SwiftUI imports can be here.
swift_suite() {
  local name="$1"
  shift
  suite "$name" build_and_run "$WORK/bin/$name" "$@"
}
build_and_run() {
  local bin="$1"
  shift
  xcrun swiftc -parse-as-library -o "$bin" "$@" && "$bin"
}

# The longest first.
swift_suite improv_logic_tests \
  $APP/Support/DateUtils.swift \
  $APP/Models/Show.swift \
  $APP/Models/Ticket.swift \
  $APP/Models/Venue.swift \
  $APP/Models/Class.swift \
  $APP/Models/ClassCurriculum.swift \
  $APP/Services/ClassAlertPreferences.swift \
  $APP/Services/ClassAlertsAccessPolicy.swift \
  $APP/Services/NotificationDeliveryStatus.swift \
  $APP/Models/Source.swift \
  $APP/Models/Filters.swift \
  $APP/Models/Talent.swift \
  $APP/Support/AppSupport.swift \
  $APP/Support/SearchText.swift \
  $APP/Services/FeedService.swift \
  $APP/Services/ReminderPlan.swift \
  $APP/Services/ShowsStore.swift \
  $APP/Services/ClassesStore.swift \
  $APP/Services/TalentStore.swift \
  tests/ios/ClassAlertPreferenceTests.swift \
  tests/ios/ClassAlertsAccessTests.swift \
  tests/ios/NotificationDeliveryTests.swift \
  tests/ios/LogicTests.swift

# UCB account pages, in WebKit.
swift_suite ucb_account_tests \
  $APP/Support/DateUtils.swift \
  $APP/Support/UCBWebOrigin.swift \
  $APP/Models/Source.swift \
  $APP/Models/Venue.swift \
  $APP/Models/Show.swift \
  $APP/Models/Ticket.swift \
  $APP/Services/UCBSession.swift \
  $APP/Services/QRPage.swift \
  tests/ios/QRPageTests.swift \
  tests/ios/UCBWebOriginTests.swift \
  tests/ios/UCBSessionRefreshTests.swift \
  tests/ios/UCBAccountPageTests.swift

# REFRESH_DETAILS is the scraper's opt-in re-scrape switch; exported in a
# shell it would flip three aggregator tests. PYTHON overrides the venv.
suite python env -u REFRESH_DETAILS "${PYTHON:-.venv/bin/python}" -m unittest discover -s tests

swift_suite notification_router_tests \
  $APP/Support/DateUtils.swift \
  $APP/Support/AppSupport.swift \
  $APP/Support/SearchText.swift \
  $APP/Models/Show.swift \
  $APP/Models/Talent.swift \
  $APP/Models/Class.swift \
  $APP/Models/ClassCurriculum.swift \
  $APP/Models/Source.swift \
  $APP/Services/FeedService.swift \
  $APP/Services/ClassesStore.swift \
  $APP/Services/NotificationRouter.swift \
  tests/ios/NotificationRouterTests.swift

# Class alert registration and subscription sync.
swift_suite class_alert_store_tests \
  $APP/Services/ClassAlertPreferences.swift \
  $APP/Services/NotificationDeliveryStatus.swift \
  $APP/Services/ClassAlertsStore.swift \
  tests/ios/ClassAlertsStoreTests.swift

swift_suite going_store_tests \
  $APP/Support/DateUtils.swift \
  $APP/Models/Show.swift \
  $APP/Models/Source.swift \
  $APP/Services/ReminderPlan.swift \
  $APP/Services/GoingStore.swift \
  tests/ios/GoingStoreTests.swift

# UCB sign-in restoration and lifecycle.
swift_suite ucb_account_store_tests \
  $APP/Services/UCBAccountStore.swift \
  tests/ios/UCBAccountStoreTests.swift

wait

failed=0
for name in "${suites[@]}"; do
  status="$(cat "$WORK/$name.status" 2>/dev/null || echo "no result")"
  if [ "$status" = 0 ]; then
    echo "ok    $name: $(grep -v '^$' "$WORK/$name.log" | tail -1)"
  else
    failed=1
    echo "FAIL  $name ($status)"
    sed 's/^/  | /' "$WORK/$name.log"
  fi
done
echo "Logs: $WORK (${SECONDS}s)"
exit "$failed"
