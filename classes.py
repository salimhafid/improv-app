"""Classes aggregator.

Every scheduled run (twice a day) reads every school's listing. It carries the
last successful rows when an adapter fails and filters out past classes using
the school's local date. The watcher's per-school new_at stamp forces a school
due until a successful fetch catches up.

Class detail pages: a source whose listing lacks a class's description,
location or price can register a `detail(url)` function (see
sources/__init__.py). It returns a dict of those fields scraped from the
class's own page, or None when the page could not be fetched. Each class is
fetched once: its row is flagged `detail_done`, and later runs copy the
fields from the previous payload by class id instead of refetching. It is
fetched again when the source's `detail_version` goes up, and, where the page
replaces the listing's schedule, when the listing's start changes. Detail
values only fill fields the listing left empty, so the listing stays the
authority for what it does publish (schedule, price, is_full).
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone

from dateutil import parser as dateparser

import storage
from aggregation import parse_dt, run_sources
from sources import CLASS_SOURCES, ucb_classes

log = logging.getLogger("ucb.classes")

# Due on any run an hour after the last: UCB's shared catalog, and WGIS, whose
# two listing pages are one request each and carry the "sold out" flag the app
# shows. The others are due on each scheduled run, which GitHub starts up to
# hours late; the grace absorbs that.
_CLASS_INTERVALS = {sid: 3600 for sid in ("ucb_ny", "ucb_la", "ucb_online", "wgis_ny", "wgis_la")}
_DEFAULT_CLASS_INTERVAL = 12 * 3600
_GRACE = 6 * 3600

# Detail pages (see the module docstring). The budget bounds requests per
# run and the deadline bounds time: a host that hangs costs ~100 s per URL,
# and the watcher's classes-only run exists to publish a new class within
# minutes. Whatever is not fetched stays unflagged and is picked up next run.
_DETAIL_FIELDS = ("description", "location", "instructor", "schedule", "price", "image")
_DETAIL_BUDGET = 200
_DETAIL_WORKERS = 4
_DETAIL_DEADLINE = 4 * 60
_PAST_DEADLINE = object()    # safe() result for a fetch skipped by the deadline


_MONTH_DAY = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})\b")


def _contradicts_start(schedule: str, start) -> bool:
    """Whether a page's schedule opens on another day than the listing's
    start. False when either gives no day to compare."""
    m = _MONTH_DAY.search(schedule)
    if not m or not start:
        return False
    try:
        day = dateparser.parse(start)
    except (ValueError, OverflowError, TypeError):
        return False
    return (m.group(1), int(m.group(2))) != (day.strftime("%b"), day.day)


def _apply_detail(item: dict, values: dict, overrides=(), version: int = 0) -> None:
    """Fill the fields the listing left empty (and replace those named in
    `overrides`) and flag the row as fetched — even when the page had nothing
    to add, so it is not refetched forever. A page schedule that contradicts
    the listing's start is out of date: the listing's is kept."""
    for key in _DETAIL_FIELDS:
        value = values.get(key)
        if (value and key == "schedule" and item.get(key)
                and _contradicts_start(value, item.get("start"))):
            continue
        if value and (key in overrides or not item.get(key)):
            item[key] = value
    item["detail_done"] = True
    if version:
        item["detail_v"] = version


def _enrich_details(items: list[dict], detail_fn, prev_by_id: dict[str, dict],
                    budget: int, deadline: float | None = None, overrides=(), *, version: int = 0,
                    refresh=False) -> int:
    """Give each class its detail-page fields: copied from the previous
    payload's row when that class was already fetched (at this `version`, and
    with the same start where the page overrides the listing), otherwise now
    (in parallel, at most `budget` pages, none started after `deadline`, a
    time.monotonic() instant). A failed fetch (None, or an exception) leaves
    the row unflagged so the next run retries it. Returns pages attempted."""
    def safe(url):
        if deadline is not None and time.monotonic() >= deadline:
            return _PAST_DEADLINE
        try:
            return detail_fn(url)
        except Exception:  # noqa: BLE001 - one bad page must not sink the source
            return None

    todo: list[dict] = []
    for item in items:
        cached = prev_by_id.get(item.get("id"))
        if (cached and cached.get("detail_done") and not refresh
                and (cached.get("detail_v") or 0) >= version
                and (not overrides or cached.get("start") == item.get("start"))):
            _apply_detail(item, cached, overrides, version)
        elif item.get("url"):
            todo.append(item)

    todo = todo[:max(0, budget)]
    results = []
    if todo:
        with ThreadPoolExecutor(max_workers=_DETAIL_WORKERS) as ex:
            results = list(ex.map(safe, [item["url"] for item in todo]))
    skipped = sum(1 for r in results if r is _PAST_DEADLINE)
    if skipped:
        log.warning("class detail deadline reached: %d page(s) left for the next run", skipped)
    for item, result in zip(todo, results):
        if isinstance(result, dict):
            _apply_detail(item, result, overrides, version)
    # A new adapter can move descriptions from the index onto detail pages.
    # While a fetch is deferred or fails, keep the last description and room
    # for that same class. Leave the row eligible for a retry on the next scrape.
    for item in items:
        if not item.get("detail_done"):
            prior = prev_by_id.get(item.get("id"), {})
            for key in ("description", "location"):
                if prior.get(key) and not item.get(key):
                    item[key] = prior[key]
    return len(todo) - skipped


def _is_upcoming(item: dict, today: date) -> bool:
    ref = item.get("start")
    if not ref:
        return True  # undated classes (e.g. drop-ins) always shown
    try:
        return dateparser.parse(ref).date() >= today
    except (ValueError, OverflowError, TypeError):
        return True


def _forced_by_watcher(watch_state, prev_scraped: dict) -> set[str]:
    """Class source ids the watcher has seen new classes at since their last
    scrape: "new_at" later than the previous payload's scraped_at, or no
    previous scraped_at at all.

    The comparison is against the durable stamps rather than "a dispatch
    asked for it", so any publish run (the watcher's dispatched classes-only
    run, or the hourly cron if GitHub replaced that pending run) forces the
    same sources, and a run whose fetch failed (scraped_at unchanged) leaves
    the source forced for the next one. Once a scrape lands, scraped_at moves
    past new_at and the source returns to its daily cadence.

    The state is another job's file, so anything malformed (a non-dict state
    or entry, an unparseable stamp) is ignored rather than allowed to break
    the publish; only ids that are actual class sources are considered.
    """
    if not isinstance(watch_state, dict):
        return set()
    forced: set[str] = set()
    for src in CLASS_SOURCES:
        sid = src["id"]
        entry = watch_state.get(sid)
        if not isinstance(entry, dict):
            continue
        new_at = parse_dt(entry.get("new_at"))
        if new_at is None:
            continue
        last = parse_dt(prev_scraped.get(sid))
        if last is None or new_at > last:
            forced.add(sid)
    return forced


def aggregate_classes(now: datetime | None = None, *, watch_state: dict | None = None) -> dict:
    """Build the classes payload. `watch_state` is the class watcher's parsed
    class-watch.json (or None): sources with newer detections than their
    last scrape are forced due this run (see _forced_by_watcher)."""
    now = now or datetime.now(timezone.utc)

    previous = storage.load_classes() or {}
    prev_by_source: dict[str, list[dict]] = {}
    for c in previous.get("classes", []):
        if isinstance(c, dict):    # a corrupt previous row is dropped, not fatal
            prev_by_source.setdefault(c.get("source"), []).append(c)
    prev_scraped = {s.get("id"): s.get("scraped_at") for s in previous.get("sources", [])}

    # Interval 0 makes a source due regardless of its last stamp, without
    # run_sources' force=True (which would refetch every source).
    forced = _forced_by_watcher(watch_state, prev_scraped)
    if forced:
        log.info("class sources forced due by new-class detections: %s",
                 ", ".join(sorted(forced)))

    refresh = bool(os.environ.get("REFRESH_DETAILS"))
    prev_detail = {c["id"]: c for rows in prev_by_source.values() for c in rows if c.get("id")}
    budget = [_DETAIL_BUDGET]    # shared across sources within one run
    deadline = time.monotonic() + _DETAIL_DEADLINE

    def enrich(src, items):
        if src.get("detail"):
            budget[0] -= _enrich_details(items, src["detail"], prev_detail, budget[0],
                                         deadline=deadline,
                                         overrides=src.get("detail_overrides", ()),
                                         version=src.get("detail_version", 0), refresh=refresh)

    with ucb_classes.feed_snapshot():
        all_classes, summary = run_sources(
            CLASS_SOURCES, previous_items=prev_by_source, prev_scraped=prev_scraped,
            now=now, intervals={**_CLASS_INTERVALS, **{sid: 0 for sid in forced}},
            default_interval=_DEFAULT_CLASS_INTERVAL, grace=_GRACE,
            keep=_is_upcoming, on_scraped=enrich, log=log, label="class source", force=refresh,
        )
    # `or ""` (not a .get default): a present-but-null title would otherwise
    # make the tie-break compare None with str and abort the run.
    all_classes.sort(key=lambda c: (c.get("start") or "9999-12-31", c.get("title") or ""))
    return {
        "generated_at": now.isoformat(),
        "count": len(all_classes),
        "sources": summary,
        "classes": all_classes,
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    print(json.dumps(aggregate_classes(), indent=2, ensure_ascii=False))
