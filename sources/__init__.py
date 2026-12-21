"""Source registries. SOURCES = show adapters; CLASS_SOURCES = class adapters.
Each entry has a stable id, display org, city, and a `fetch()` returning
normalized dicts. The aggregators run them resiliently with per-source cadence.
A source may add `detail` (its per-item page scraper, see scraper.py and
classes.py) and with it:
  detail_overrides  fields the page decides, instead of only filling a blank
                    (WGIS: the page's schedule has the date range and hours)
  detail_version    raised when a scraper learns to read something new: rows
                    cached under a lower version are fetched once more
  detail_workers    fewer parallel page requests than the default (shows only)
`may_be_empty` marks a school small enough to have nothing listed, so an empty
listing is believed after a week (see aggregation.run_sources)."""
from __future__ import annotations

from . import annoyance, brooklyn_cc, io_chicago, logan_square, magnet, playground, second_city, ucb, ucb_classes, wgis

SOURCES = [
    {"id": "ucb_ny", "org": "UCB", "city": "New York", "fetch": lambda: ucb.fetch("ny"), "detail": ucb.detail,
     "detail_version": 1},
    {"id": "ucb_la", "org": "UCB", "city": "Los Angeles", "fetch": lambda: ucb.fetch("la"), "detail": ucb.detail,
     "detail_version": 1},
    {"id": "brooklyn_cc", "org": "Brooklyn Comedy Collective", "city": "New York", "fetch": brooklyn_cc.fetch},
    {"id": "magnet", "org": "Magnet Theater", "city": "New York", "fetch": magnet.fetch, "detail": magnet.detail,
     "detail_version": 1},
    {"id": "wgis_ny", "org": "WGIS", "city": "New York", "fetch": wgis.fetch_shows_ny,
     "may_be_empty": True},
    {"id": "wgis_la", "org": "WGIS", "city": "Los Angeles", "fetch": wgis.fetch_shows_la},
    {"id": "annoyance", "org": "The Annoyance", "city": "Chicago", "fetch": annoyance.fetch,
     "detail": annoyance.detail, "detail_overrides": ("image", "is_free"), "detail_workers": 3},
    {"id": "io_chicago", "org": "iO Theater", "city": "Chicago", "fetch": io_chicago.fetch},
    {"id": "second_city", "org": "The Second City", "city": "Chicago", "fetch": second_city.fetch},
    {"id": "logan_square", "org": "Logan Square Improv", "city": "Chicago", "fetch": logan_square.fetch,
     "may_be_empty": True},
    {"id": "playground", "org": "The Playground Theater", "city": "Chicago", "fetch": playground.fetch},
]

CLASS_SOURCES = [
    {"id": "ucb_ny", "org": "UCB", "city": "New York", "fetch": ucb_classes.fetch_ny, "detail": ucb_classes.class_detail},
    {"id": "brooklyn_cc", "org": "Brooklyn Comedy Collective", "city": "New York", "fetch": brooklyn_cc.fetch_classes},
    {"id": "magnet", "org": "Magnet Theater", "city": "New York", "fetch": magnet.fetch_classes, "detail": magnet.class_detail},
    {"id": "wgis_ny", "org": "WGIS", "city": "New York", "fetch": wgis.fetch_classes_ny, "detail": wgis.class_detail,
     "detail_overrides": ("schedule",), "detail_version": 1, "may_be_empty": True},
    {"id": "ucb_la", "org": "UCB", "city": "Los Angeles", "fetch": ucb_classes.fetch_la, "detail": ucb_classes.class_detail},
    {"id": "ucb_online", "org": "UCB", "city": "Online", "fetch": ucb_classes.fetch_online, "detail": ucb_classes.class_detail},
    {"id": "wgis_la", "org": "WGIS", "city": "Los Angeles", "fetch": wgis.fetch_classes_la, "detail": wgis.class_detail,
     "detail_overrides": ("schedule",), "detail_version": 1},
    {"id": "annoyance", "org": "The Annoyance", "city": "Chicago", "fetch": annoyance.fetch_classes},
    {"id": "io_chicago", "org": "iO Theater", "city": "Chicago", "fetch": io_chicago.fetch_classes},
    {"id": "second_city", "org": "The Second City", "city": "Chicago", "fetch": second_city.fetch_classes},
    {"id": "logan_square", "org": "Logan Square Improv", "city": "Chicago", "fetch": logan_square.fetch_classes,
     "may_be_empty": True},
]
