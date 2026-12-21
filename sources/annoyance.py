"""The Annoyance Theatre (Chicago) adapter.

Primary source: ThunderTix's own calendar-feed endpoint
(/reports/calendar?start=<epoch>&end=<epoch>) — the JSON the theatre's
show-calendar widget renders from. One request returns every public
performance in the window (~215 across ~54 productions for two months),
including per-performance sold-out state and a poster. Descriptions,
higher-quality art and the free flag come from each production's event page
(schema.org JSON-LD) through scraper.py's detail cache: a page is read once,
by `detail_workers` at a time (ThunderTix 429s at ~8 concurrent requests),
and the first refusal leaves the rest for the next run.

A calendar failure raises so the aggregator carries last-good data — there
used to be a ~1-week JSON-LD fallback here, but replacing 180 carried days
with 1 fresh week is strictly worse than a flagged stale carry.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from dateutil import parser as dateparser

from common import clean, fetch_html, local_today, make_show, safe_url, strip_html
from . import crowdwork

TT = "https://theannoyance.thundertix.com"

_HORIZON_DAYS = 180  # the calendar endpoint serves ~6 months in one request;
                     # covers announced holiday runs

# Classes live on Crowdwork (the ThunderTix calendar is shows-only).
CLASSES_SLUG = "annoyancetrial"
# The location name in the event pages' JSON-LD.
DEFAULT_VENUE = "Annoyance Theatre"


def fetch_classes() -> list[dict]:
    return crowdwork.fetch_classes(CLASSES_SLUG, "annoyance", "The Annoyance", "Chicago")


def _event_ld(html: str) -> dict | None:
    """The schema.org Event block on a ThunderTix event page."""
    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html, re.S):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        # @type may be a subtype ("TheaterEvent", "ComedyEvent") or a list.
        types = data.get("@type")
        types = types if isinstance(types, list) else [types]
        if any(isinstance(t, str) and "Event" in t for t in types):
            return data
    return None


def detail(url: str) -> tuple[str, str, str | None, list[dict], bool] | None:
    """A production's event page → (description, cast, image, structured cast,
    free flag); it publishes no cast. A failed fetch raises, and a page
    without an Event block gives None, so neither is cached as empty."""
    ev = _event_ld(fetch_html(url))
    if not ev:
        return None
    img = ev.get("image")
    if isinstance(img, list):
        img = img[0] if img else None
    offers = ev.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    low_price = offers.get("lowPrice") if isinstance(offers, dict) else None
    is_free = bool(ev.get("isAccessibleForFree")) or str(low_price) in ("0", "0.0", "0.00")
    return strip_html(ev.get("description")), "", safe_url(img) or None, [], is_free


def fetch(today: date | None = None) -> list[dict]:
    import time as _time

    today = today or local_today("Chicago")
    horizon = today + timedelta(days=_HORIZON_DAYS)

    start_epoch = int(_time.mktime(_time.strptime(today.isoformat(), "%Y-%m-%d")))
    end_epoch = start_epoch + (_HORIZON_DAYS + 1) * 86400
    raw = fetch_html(f"{TT}/reports/calendar?start={start_epoch}&end={end_epoch}")
    performances = json.loads(raw)  # a JSONDecodeError raises too: carry beats garbage
    performances = [p for p in performances
                    if isinstance(p, dict) and p.get("event_id") and p.get("start")
                    and p.get("access_type", "public") == "public"]
    if not performances:
        # The Annoyance always has upcoming shows; an empty window means the
        # endpoint changed shape. Raise so last-good data carries.
        raise RuntimeError("annoyance: calendar endpoint returned no public performances")

    shows: list[dict] = []
    seen: set[str] = set()
    for p in performances:
        try:
            dt = dateparser.parse(p["start"]).replace(tzinfo=None, microsecond=0)
        except (ValueError, OverflowError, TypeError):
            continue
        if not (today <= dt.date() <= horizon):
            continue
        eid = p["event_id"]
        key = f"{eid}/{dt.isoformat()}"
        if key in seen:
            continue
        seen.add(key)
        title = clean(p.get("longTitle") or p.get("title"))
        if not title:
            continue
        shows.append(make_show(
            title=title,
            url=f"{TT}/events/{eid}",
            slug=f"{eid}/{dt.strftime('%Y%m%d%H%M')}",
            date_raw=dt.strftime("%A, %B %-d @ %-I:%M %p"),
            start=dt.isoformat(),
            has_time=True,
            venue=DEFAULT_VENUE,
            venues=[DEFAULT_VENUE],
            comedy_types=[],
            image=safe_url(p.get("picture")) or None,
            source="annoyance",
            org="The Annoyance",
            city="Chicago",
        ))
    return shows
