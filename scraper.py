"""Multi-source show aggregator.

Runs every venue adapter in `sources/`, merges their normalized show dicts into a
single payload (each show tagged with source/org/city), filters to upcoming, and
sorts chronologically. A per-source failure is captured in the `sources` summary
(ok=false) and never breaks the feed.

Runnable standalone (`python scraper.py` prints the JSON payload) and importable
by publish_static.py, which writes it to the static store.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone

from dateutil import parser as dateparser

import storage
from aggregation import run_sources
from common import Challenged
from sources import SOURCES

log = logging.getLogger("ucb.scraper")

# Detail-page enrichment: reuse cached details for known shows, fetch only new
# ones, capped per run (parallelized) so a scrape stays bounded.
_DETAIL_BUDGET = 400
_DETAIL_WORKERS = 8
# The budget bounds requests, not time: a host that hangs instead of erroring
# costs ~100 s per URL (3 attempts x 30 s + backoff), so 400 URLs / 8 workers
# could outlive scrape.yml's 20-minute job timeout. Once this many seconds
# have passed since aggregate() started, no NEW detail fetch is begun; the
# rest stay unflagged (no detail_done) and are picked up next run.
_DETAIL_DEADLINE = 8 * 60
_PAST_DEADLINE = object()    # safe() result for a fetch skipped by the deadline
_REFUSED = object()          # ... and for one skipped because the site refused an earlier one

# Per-source scrape cadence: scrape a source at most this often (the scheduler
# may fire more frequently; sources not yet due are carried over from the store).
_SCRAPE_INTERVALS = {"ucb_ny": 3600, "ucb_la": 3600}
_DEFAULT_SCRAPE_INTERVAL = 24 * 3600  # other venues refresh daily
# GitHub starts scheduled runs up to hours late, by a different amount each
# time: with a short grace, a late run followed by a prompt one made the next
# scrape ~36 h after the last. Runs are 12 h apart, so this stays daily.
_SCRAPE_GRACE = 6 * 3600


def _is_upcoming(show: dict, today: date) -> bool:
    ref = show.get("end") or show.get("start")
    if not ref:
        return True
    try:
        return dateparser.parse(ref).date() >= today
    except (ValueError, OverflowError, TypeError):
        return True


def _excerpt(text: str, limit: int = 240) -> str:
    """First `limit` characters of a description, cut at a word boundary."""
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:—-")
    return (cut or text[:limit]) + "…"


# Below this many pages, "most of them were empty" says nothing about the site.
_EMPTY_CHECK_MIN = 5


def _enrich_details(shows, detail_fn, prev_detail, budget, deadline=None, *, outdated=None,
                    overrides=(), version=0, workers=None, label="") -> int:
    """Fill description/cast/hero image: reuse cached details by url for shows
    already fetched in a prior run; fetch each *unique* uncached url once (in
    parallel, up to `budget` — per-occurrence sources like Magnet share one
    page across many calendar dates). The detail page's og:image only fills in
    when the listing gave no artwork. Successful fetches are flagged
    `detail_done` so pages that legitimately have no description/cast still
    converge; a FAILED fetch (detail_fn returns None) is left unflagged so the
    next run retries instead of caching emptiness forever. `deadline` is a
    time.monotonic() instant after which no new fetch is started (those are
    left unflagged too). The first refusal (Challenged) ends the source's
    fetches the same way. `outdated` holds the details of rows cached under a
    lower `version`: they are refetched, and shown unflagged until that works.
    `overrides`, `version` and `workers` come from the source's registry entry
    (see sources/__init__.py). Returns the number of unique pages attempted."""
    errors: list[Exception] = []
    refused = threading.Event()

    def safe(url):
        if refused.is_set():
            return _REFUSED
        if deadline is not None and time.monotonic() >= deadline:
            return _PAST_DEADLINE
        try:
            return detail_fn(url)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
            if isinstance(e, Challenged):
                refused.set()
            return None    # failure — retry next run

    def apply(show, desc, cast, img, members, is_free=False, *, done=True):
        if desc:
            show["description"] = desc
            # Sources whose listing carries no blurb (Magnet's calendar) get
            # their excerpt from the detail copy: the app searches and writes
            # calendar notes from `excerpt`, not `description`.
            if not show.get("excerpt"):
                show["excerpt"] = _excerpt(desc)
        if cast:
            show["cast"] = cast
        if img and ("image" in overrides or not show.get("image")):
            show["image"] = img
        if members:
            show["cast_members"] = members
        if is_free and "is_free" in overrides:
            show["is_free"] = True
        if done:
            show["detail_done"] = True
            if version:
                show["detail_v"] = version

    urls_to_fetch: list[str] = []
    pending: dict[str, list[dict]] = {}
    for show in shows:
        url = show.get("url")
        if not url:
            continue
        cached = prev_detail.get(url)
        if cached is not None:
            apply(show, *cached)  # reuse even if empty — it was fetched OK once
        else:
            if url not in pending:
                urls_to_fetch.append(url)
            pending.setdefault(url, []).append(show)

    urls_to_fetch = urls_to_fetch[:max(0, budget)]
    attempted = 0
    if urls_to_fetch:
        with ThreadPoolExecutor(max_workers=workers or _DETAIL_WORKERS) as ex:
            results = list(ex.map(safe, urls_to_fetch))
        late = sum(1 for r in results if r is _PAST_DEADLINE)
        if late:
            log.warning("detail deadline reached: %d page(s) left for the next run", late)
        unasked = sum(1 for r in results if r is _REFUSED)
        failed = [url for url, r in zip(urls_to_fetch, results) if r is None]
        if failed:
            log.warning("%s: %d of %d detail page(s) could not be read, e.g. %s; first error: %r%s",
                        label or "details", len(failed), len(results) - late - unasked, failed[0],
                        errors[0] if errors else "no show content on the page",
                        f"; {unasked} not requested after the site refused" if unasked else "")
        read = {url: r for url, r in zip(urls_to_fetch, results) if isinstance(r, tuple)}
        empty = [url for url, (desc, cast, _, members, *_rest) in read.items()
                 if not (desc or cast or members)]
        if len(read) >= _EMPTY_CHECK_MIN and len(empty) * 2 > len(read):
            # One show without copy is normal; most of them is a markup change,
            # and flagging those rows would cache the blanks for good.
            log.warning("%s: %d of %d detail page(s) had no description or cast, e.g. %s; not cached",
                        label or "details", len(empty), len(read), empty[0])
            for url in empty:
                del read[url]
        for url, result in read.items():
            prev_detail[url] = result  # in-run cache for later sources/occurrences
            for show in pending.pop(url):
                apply(show, *result)
        attempted = len(results) - late - unasked
    for url, waiting in pending.items():    # failed, late or over budget: retried next run
        if outdated and url in outdated:
            for show in waiting:
                apply(show, *outdated[url], done=False)
    return attempted


def aggregate(now: datetime | None = None) -> dict:
    """Build the payload, scraping each source only when it's due per its cadence.

    Sources not due, or that fail (or suspiciously scrape zero items), carry
    over their last-good shows from the previous payload — so we honor the
    cadence and a transient failure (e.g. a Cloudflare blip on UCB) never
    wipes a source from the feed. Upcoming-ness is judged against each
    source's own city-local today.
    """
    now = now or datetime.now(timezone.utc)

    previous = storage.load_payload() or {}
    prev_by_source: dict[str, list[dict]] = {}
    for s in previous.get("shows", []):
        if isinstance(s, dict):    # a corrupt previous row is dropped, not fatal
            prev_by_source.setdefault(s.get("source"), []).append(s)
    prev_scraped = {s.get("id"): s.get("scraped_at") for s in previous.get("sources", [])}
    # Per-show detail cache (by url) carried from the previous payload. A show
    # counts as already-attempted if it was flagged detail_done OR already has a
    # description/cast (covers payloads written before detail_done existed), so we
    # neither re-fetch description-less pages forever nor drop cast-only results.
    # Rows cached under a lower detail_version than their source's go to
    # `outdated`, which are fetched once more.
    versions = {src["id"]: src.get("detail_version", 0) for src in SOURCES}
    prev_detail: dict[str, tuple] = {}
    outdated: dict[str, tuple] = {}
    for s in previous.get("shows", []):
        if (isinstance(s, dict) and s.get("url")
                and (s.get("detail_done") or s.get("description") or s.get("cast"))):
            current = (s.get("detail_v") or 0) >= versions.get(s.get("source"), 0)
            (prev_detail if current else outdated)[s["url"]] = (
                s.get("description", ""), s.get("cast", ""), s.get("image"),
                s.get("cast_members") or [], bool(s.get("is_free")))
    # One-run cache buster for the SHOWS feed only: re-scrape every show
    # source and re-fetch every detail page (e.g. after a change to how
    # descriptions are extracted). Classes and talent keep their cadences.
    # The previous stamps are kept so a source that fails on the refresh run
    # still carries its last-good scraped_at instead of None.
    # Usage: REFRESH_DETAILS=1 python publish_static.py
    refresh = bool(os.environ.get("REFRESH_DETAILS"))
    if refresh:
        prev_detail, outdated = {}, {}

    # Detail enrichment rides the shared loop as a post-scrape hook; the budget
    # and the wall-clock deadline are shared across sources within one run
    # (the clock starts here, so slow listing fetches eat into detail time
    # rather than into the job timeout).
    budget = [_DETAIL_BUDGET]
    deadline = time.monotonic() + _DETAIL_DEADLINE

    def enrich(src, shows):
        if src.get("detail"):
            budget[0] -= _enrich_details(shows, src["detail"], prev_detail, budget[0],
                                         deadline=deadline, outdated=outdated,
                                         overrides=src.get("detail_overrides", ()),
                                         version=src.get("detail_version", 0),
                                         workers=src.get("detail_workers"), label=src["id"])

    all_shows, summary = run_sources(
        SOURCES, previous_items=prev_by_source, prev_scraped=prev_scraped,
        now=now, intervals=_SCRAPE_INTERVALS,
        default_interval=_DEFAULT_SCRAPE_INTERVAL, grace=_SCRAPE_GRACE,
        keep=_is_upcoming, on_scraped=enrich, log=log, force=refresh,
    )
    all_shows.sort(key=lambda s: (s.get("start") or s.get("end") or "9999-12-31"))
    return build_payload(all_shows, summary, now=now)


def build_payload(shows: list[dict], sources: list[dict] | None = None,
                  now: datetime | None = None) -> dict:
    return {
        "generated_at": (now or datetime.now(timezone.utc)).isoformat(),
        "count": len(shows),
        "sources": sources or [],
        "shows": shows,
    }


def scrape() -> dict:
    return aggregate()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    print(json.dumps(scrape(), indent=2, ensure_ascii=False))
