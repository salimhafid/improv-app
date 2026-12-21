"""Scrape shows, classes and talent and publish them as static JSON in docs/,
which GitHub Pages serves to the app. The shows go out twice: shows.json, and
the same rows in the compact shape of shows_v2.py.

Run with LOCAL_STORE_DIR=docs so the checked-out docs/ folder is both the
previous-payload cache (per-source scrape cadences carry across runs — sources
not yet due keep their last-good data) and the content Pages serves.

Usage (as in .github/workflows/update.yml):
    LOCAL_STORE_DIR=docs python publish_static.py
    LOCAL_STORE_DIR=docs python publish_static.py --classes-only

--classes-only aggregates and saves only the classes feed (shows.json and
talent.json are left untouched).

WATCH_STATE_FILE (optional, either mode) is a path to the watcher's
class-watch.json. Class sources at which the watcher has detected new classes
since their last scrape are forced due (see classes.aggregate_classes). Unset
means no forcing; a missing, unreadable or corrupt file is warned about and
treated the same way, because a stale feed is better than no publish.

Exits nonzero if no show source contributed any shows (a partial failure keeps
the last-good data for the failing sources and still publishes), or if any feed
could not be written to the store. A classes or talent payload to which no
source contributed items is skipped (the previous file stays in place) rather
than blanking that feed. With --classes-only, only a failed classes write
exits nonzero.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

import shows_v2
import storage
from classes import aggregate_classes
from scraper import scrape
from sources import CLASS_SOURCES, SOURCES
from talent import aggregate_talent


def _healthy(source: dict) -> bool:
    """A source vouches for a feed only when it contributed items. `ok` alone
    is not enough: a legitimately empty scrape (wgis_ny answers with zero
    shows every run) is ok=True/count=0 and must not let an otherwise-empty
    payload — every other source failed with nothing to carry — overwrite the
    last-good file."""
    return bool(source.get("ok")) and (source.get("count") or 0) > 0


# Sources for which "0 listings" is an ordinary answer.
_MAY_BE_EMPTY = {(name, src["id"]) for name, sources in (("shows", SOURCES), ("classes", CLASS_SOURCES))
                 for src in sources if src.get("may_be_empty")}


def _report_source_failures(name: str, payload: dict) -> None:
    """Surface partial refresh failures even when publishing saved data
    succeeds, and a source that "succeeded" with nothing: a listing that
    moved looks the same as a theater with no shows."""
    prefix = "::warning::" if os.environ.get("GITHUB_ACTIONS") == "true" else ""
    for source in payload.get("sources", []):
        if source.get("stale") or not source.get("ok") or source.get("error"):
            last_good = source.get("scraped_at") or "never"
            print(f"{prefix}{name}/{source['id']} could not refresh. "
                  f"Last successful scrape: {last_good}. "
                  f"Retained {source.get('count', 0)} listings.", file=sys.stderr)
        elif not source.get("count") and (name, source["id"]) not in _MAY_BE_EMPTY:
            print(f"{prefix}{name}/{source['id']} published 0 listings; "
                  "check whether its listing moved.", file=sys.stderr)


def _save_guarded(name: str, payload: dict, save_fn) -> bool:
    """Refuse to overwrite a feed with emptiness: no source contributing items
    can only mean total scrape failure (or corrupt previous state), so keep
    the last-published file instead. Returns False only when the write itself
    failed."""
    _report_source_failures(name, payload)
    if not any(_healthy(s) for s in payload.get("sources", [])):
        print(f"{name}: no source contributed items — keeping the previous file",
              file=sys.stderr)
        return True
    return save_fn(payload)


def _load_watch_state() -> dict | None:
    """The class watcher's state from WATCH_STATE_FILE, or None. Every failure
    is a warning, never fatal: the state only lets class sources refresh
    early, and without it they keep their normal daily cadence."""
    path = os.environ.get("WATCH_STATE_FILE")
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError) as e:    # missing, unreadable, corrupt JSON
        print(f"WATCH_STATE_FILE {path} could not be read ({e!r}); "
              "class sources keep their normal cadence", file=sys.stderr)
        return None
    if not isinstance(state, dict):
        print(f"WATCH_STATE_FILE {path} is not a JSON object; "
              "class sources keep their normal cadence", file=sys.stderr)
        return None
    return state


def _publish_classes_only(watch_state: dict | None) -> int:
    """Aggregate and save only the classes feed. scrape() and
    aggregate_talent() are not called, so their feeds (and their scrape
    cadences) are untouched by this run."""
    classes_payload = aggregate_classes(watch_state=watch_state)
    print(f"classes: {classes_payload.get('count')} (classes-only run; shows and talent untouched)")
    if not _save_guarded("classes", classes_payload, storage.save_classes):
        print("could not write classes to the store (is LOCAL_STORE_DIR set?)", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish the static JSON feeds into LOCAL_STORE_DIR.")
    parser.add_argument("--classes-only", action="store_true",
                        help="aggregate and save only the classes feed; shows and talent are untouched")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)

    watch_state = _load_watch_state()
    if args.classes_only:
        return _publish_classes_only(watch_state)

    payload = scrape()
    classes_payload = aggregate_classes(watch_state=watch_state)
    talent_payload = aggregate_talent()

    print(f"shows: {payload.get('count')} · classes: {classes_payload.get('count')}"
          f" · talent: {talent_payload.get('count')}")
    _report_source_failures("shows", payload)
    healthy = []
    for s in payload.get("sources", []):
        if _healthy(s):
            healthy.append(s.get("id"))
        status = "ok" if s.get("ok") else f"FAILED: {s.get('error')}"
        stale = " (stale carry-over)" if s.get("stale") else ""
        print(f"  {s.get('id')}: {s.get('count')} {status}{stale}")

    if not healthy:
        print("no show source contributed shows — refusing to publish an empty feed",
              file=sys.stderr)
        return 1

    # A failed write (unserialisable value, disk error, LOCAL_STORE_DIR unset)
    # is logged by storage and returned as False; it must fail the run rather
    # than leave the old feed in place behind a green build.
    saved = {"shows": storage.save_payload(payload),
             "classes": _save_guarded("classes", classes_payload, storage.save_classes),
             "talent": _save_guarded("talent", talent_payload, storage.save_talent)}
    if saved["shows"]:
        saved["shows-v2"] = storage.save_shows_v2(shows_v2.build(payload))
    failed = [name for name, ok in saved.items() if not ok]
    if failed:
        print(f"could not write {', '.join(failed)} to the store (is LOCAL_STORE_DIR set?)",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
