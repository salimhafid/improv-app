"""Offline tests for the shared cadence/carry loop (aggregation.run_sources)
as driven by scraper.py and classes.py: per-source cadence, carry-over on
not-due and on failure, upcoming filtering, summary bookkeeping, and class
sources forced due by the class watcher's "new_at" stamps. Fake sources only
— no network, tmpdir store."""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

import aggregation
import classes as classes_mod
import scraper
import storage
from common import Challenged, make_class, make_show

NOW = datetime(2026, 7, 22, 12, 0, 0, tzinfo=timezone.utc)


class MustNotScrape(Exception):
    """Raised by fetchers that a test expects to stay untouched. The loops
    swallow every Exception into a carry row, so the tests ALSO assert the
    mock was never called — this class just makes an accidental call show
    up by name in the error string."""


def _src(sid, fetch, *, org="Org", city="Chicago", detail=None):
    entry = {"id": sid, "org": org, "city": city, "fetch": fetch}
    if detail:
        entry["detail"] = detail
    return entry


def _show(sid, title, start):
    return make_show(title=title, start=start, url=f"https://x.test/{title}",
                     source=sid, org="Org", city="Chicago")


class AggregatorHarness(unittest.TestCase):
    """Shared tmpdir store so previous payloads round-trip like on CI."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = patch.object(storage, "LOCAL_DIR", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        # An exported REFRESH_DETAILS would force every source due and break
        # the cadence tests; isolate the harness from the caller's shell.
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("REFRESH_DETAILS", None)


class ScraperAggregateTests(AggregatorHarness):
    def test_fresh_scrape_and_upcoming_filter(self):
        fetch = lambda: [_show("a", "Future", "2026-07-23T20:00:00"),
                         _show("a", "Past", "2026-07-01T20:00:00")]
        with patch.object(scraper, "SOURCES", [_src("a", fetch)]):
            payload = scraper.aggregate(now=NOW)
        self.assertEqual([s["title"] for s in payload["shows"]], ["Future"])
        (summary,) = payload["sources"]
        self.assertTrue(summary["ok"])
        self.assertFalse(summary["stale"])
        self.assertEqual(summary["count"], 1)

    def test_hourly_tick_refreshes_both_ucb_show_calendars(self):
        venues = ["ucb_ny", "ucb_la", "magnet"]
        fetch = {sid: Mock(return_value=[_show(sid, sid, "2026-07-25T20:00:00")])
                 for sid in venues}
        with patch.object(scraper, "SOURCES", [_src(sid, fetch[sid]) for sid in venues]):
            storage.save_payload(scraper.aggregate(now=NOW))
            for mock in fetch.values():
                mock.reset_mock()
            scraper.aggregate(now=NOW + timedelta(minutes=15))
            for mock in fetch.values():
                mock.assert_not_called()
            next_hour = NOW + timedelta(hours=1)
            payload = scraper.aggregate(now=next_hour)

        fetch["ucb_ny"].assert_called_once_with()
        fetch["ucb_la"].assert_called_once_with()
        fetch["magnet"].assert_not_called()
        stamps = {s["id"]: s["scraped_at"] for s in payload["sources"]}
        self.assertEqual(stamps, {"ucb_ny": next_hour.isoformat(), "ucb_la": next_hour.isoformat(),
                                  "magnet": NOW.isoformat()})

    def test_not_due_carries_previous(self):
        prev = scraper.build_payload(
            [_show("a", "Carried", "2026-07-25T20:00:00")],
            [{"id": "a", "org": "Org", "city": "Chicago", "count": 1, "ok": True,
              "stale": False, "scraped_at": (NOW - timedelta(hours=1)).isoformat(),
              "error": None}])
        storage.save_payload(prev)
        fetch = Mock(side_effect=MustNotScrape("not due"))
        with patch.object(scraper, "SOURCES", [_src("a", fetch)]):
            payload = scraper.aggregate(now=NOW)
        fetch.assert_not_called()
        self.assertEqual([s["title"] for s in payload["shows"]], ["Carried"])
        self.assertFalse(payload["sources"][0]["stale"])
        self.assertIsNone(payload["sources"][0]["error"])

    def test_due_failure_carries_stale(self):
        prev = scraper.build_payload(
            [_show("a", "Stale but alive", "2026-07-25T20:00:00")],
            [{"id": "a", "org": "Org", "city": "Chicago", "count": 1, "ok": True,
              "stale": False, "scraped_at": (NOW - timedelta(days=2)).isoformat(),
              "error": None}])
        storage.save_payload(prev)
        def boom():
            raise RuntimeError("site down")
        with patch.object(scraper, "SOURCES", [_src("a", boom)]):
            payload = scraper.aggregate(now=NOW)
        (summary,) = payload["sources"]
        self.assertEqual(payload["shows"][0]["title"], "Stale but alive")
        self.assertTrue(summary["ok"])       # carried data keeps the source alive
        self.assertTrue(summary["stale"])    # ...but flagged stale
        self.assertEqual(summary["error"], "site down")

    def test_due_failure_with_nothing_to_carry_is_not_ok(self):
        def boom():
            raise RuntimeError("dead")
        with patch.object(scraper, "SOURCES", [_src("a", boom)]):
            payload = scraper.aggregate(now=NOW)
        (summary,) = payload["sources"]
        self.assertFalse(summary["ok"])
        self.assertEqual(payload["shows"], [])

    def test_empty_scrape_keeps_last_good_data(self):
        # A 200-OK fetch that parses to zero items must not wipe the source —
        # it's indistinguishable from a silent markup change.
        prev = scraper.build_payload(
            [_show("a", "Survivor", "2026-07-25T20:00:00")],
            [{"id": "a", "org": "Org", "city": "Chicago", "count": 1, "ok": True,
              "stale": False, "scraped_at": (NOW - timedelta(days=2)).isoformat(),
              "error": None}])
        storage.save_payload(prev)
        with patch.object(scraper, "SOURCES", [_src("a", lambda: [])]):
            payload = scraper.aggregate(now=NOW)
        (summary,) = payload["sources"]
        self.assertEqual([s["title"] for s in payload["shows"]], ["Survivor"])
        self.assertTrue(summary["stale"])
        # scraped_at unchanged so the next run retries immediately
        self.assertEqual(summary["scraped_at"], (NOW - timedelta(days=2)).isoformat())

    def test_legitimately_empty_source_publishes_empty(self):
        # No carry (e.g. wgis_ny) → an empty scrape is a real, healthy empty.
        with patch.object(scraper, "SOURCES", [_src("a", lambda: [])]):
            payload = scraper.aggregate(now=NOW)
        (summary,) = payload["sources"]
        self.assertTrue(summary["ok"])
        self.assertFalse(summary["stale"])
        self.assertEqual(summary["count"], 0)

    def test_evening_run_keeps_tonights_shows(self):
        # 03:17 UTC = 8:17pm PT the previous evening: an LA show at 9:30pm
        # that night must survive the venue-local today cut.
        evening = datetime(2026, 7, 22, 3, 17, tzinfo=timezone.utc)
        show = make_show(title="Tonight in LA", start="2026-07-21T21:30:00",
                         url="https://x.test/tonight", source="a", org="Org",
                         city="Los Angeles")
        with patch.object(scraper, "SOURCES",
                          [_src("a", lambda: [show], city="Los Angeles")]):
            payload = scraper.aggregate(now=evening)
        self.assertEqual([s["title"] for s in payload["shows"]], ["Tonight in LA"])

    def test_detail_cache_reused_without_refetch(self):
        prev_show = _show("a", "Known", "2026-07-25T20:00:00")
        prev_show["description"] = "cached desc"
        prev_show["detail_done"] = True
        prev = scraper.build_payload(
            [prev_show],
            [{"id": "a", "org": "Org", "city": "Chicago", "count": 1, "ok": True,
              "stale": False, "scraped_at": (NOW - timedelta(days=2)).isoformat(),
              "error": None}])
        storage.save_payload(prev)
        fetch = lambda: [_show("a", "Known", "2026-07-25T20:00:00")]
        detail = Mock(side_effect=MustNotScrape("detail refetched despite cache"))
        with patch.object(scraper, "SOURCES", [_src("a", fetch, detail=detail)]):
            payload = scraper.aggregate(now=NOW)
        detail.assert_not_called()
        self.assertEqual(payload["shows"][0]["description"], "cached desc")
        self.assertTrue(payload["shows"][0]["detail_done"])

    def _run_source(self, detail, *, now=NOW, titles=("Known",), **registry):
        fetch = lambda: [_show("a", t, "2026-07-29T20:00:00") for t in titles]
        with patch.object(scraper, "SOURCES", [{**_src("a", fetch, detail=detail), **registry}]):
            payload = scraper.aggregate(now=now)
        storage.save_payload(payload)
        return payload["shows"]

    def test_a_raised_detail_version_refetches_old_rows_once(self):
        self._run_source(lambda u: ("old copy", "", None, []))
        broken = Mock(side_effect=RuntimeError("503"))
        (show,) = self._run_source(broken, now=NOW + timedelta(days=1), detail_version=1)
        self.assertEqual(show["description"], "old copy", "kept while the refetch fails")
        self.assertNotIn("detail_done", show)
        detail = Mock(return_value=("copy", "", None, []))      # still no image: final all the same
        for day in (2, 3):
            (show,) = self._run_source(detail, now=NOW + timedelta(days=day), detail_version=1)
        detail.assert_called_once()
        self.assertEqual((show["description"], show["detail_done"], show["detail_v"]), ("copy", True, 1))

    def test_annoyance_style_details_converge_and_keep_the_free_flag(self):
        registry = {"detail_overrides": ("image", "is_free"), "detail_workers": 1}
        page = ("copy", "", "https://x.test/a.jpg", [], True)
        self._run_source(Mock(side_effect=[page, Challenged("429")]), titles=("A", "B", "C"), **registry)
        rest = Mock(return_value=page)
        shows = self._run_source(rest, titles=("A", "B", "C"), now=NOW + timedelta(days=1), **registry)
        self.assertEqual([c.args[0] for c in rest.call_args_list], ["https://x.test/B", "https://x.test/C"])
        self.assertTrue(all(s["is_free"] and s["description"] == "copy" for s in shows))

    def test_late_scheduled_runs_do_not_skip_a_day(self):
        for gap, due in ((timedelta(hours=22, minutes=55), True), (timedelta(hours=12), False)):
            storage.save_payload({})
            fetch = Mock(return_value=[_show("a", "S", "2026-07-29T20:00:00")])
            with patch.object(scraper, "SOURCES", [_src("a", fetch)]):
                storage.save_payload(scraper.aggregate(now=NOW))
                scraper.aggregate(now=NOW + gap)
            self.assertEqual(fetch.call_count, 2 if due else 1, gap)

    def test_long_descriptions_are_capped_from_listing_and_page(self):
        long, longest_today = "word " * 2000, "x" * 2964
        listing = {**_show("a", "L", "2026-07-25T20:00:00"), "description": long}
        exact = {**_show("a", "E", "2026-07-25T20:00:00"), "description": longest_today, "url": ""}
        paged = _show("a", "P", "2026-07-25T20:00:00")
        with patch.object(scraper, "SOURCES", [_src("a", lambda: [listing, exact, paged],
                                                    detail=lambda u: (long, "", None, []))]):
            shows = {s["title"]: s["description"] for s in scraper.aggregate(now=NOW)["shows"]}
        for title in "LP":
            self.assertLessEqual(len(shows[title]), 4000)
            self.assertTrue(shows[title].endswith("word…"))
        self.assertEqual(shows["E"], longest_today)

    def test_an_empty_small_school_is_let_go_after_a_week(self):
        for days, marked, titles in ((6, True, ["Undated"]), (8, True, []), (8, False, ["Undated"]),
                                     (None, True, ["Undated"])):
            with self.subTest(days=days, marked=marked):
                stamp = days and (NOW - timedelta(days=days)).isoformat()
                storage.save_payload(scraper.build_payload([_show("a", "Undated", None)], [
                    {"id": "a", "scraped_at": stamp}]))
                with patch.object(scraper, "SOURCES", [{**_src("a", lambda: []), "may_be_empty": marked}]):
                    payload = scraper.aggregate(now=NOW)
                (row,) = payload["sources"]
                self.assertEqual([s["title"] for s in payload["shows"]], titles)
                self.assertEqual((row["stale"], row["scraped_at"]),
                                 (False, NOW.isoformat()) if not titles else (True, stamp))

    def test_detail_fills_empty_excerpt_from_description(self):
        # Sources whose listing has no blurb (Magnet) get `excerpt` from the
        # detail description; a listing-provided excerpt is left alone.
        long_desc = " ".join(f"word{i}" for i in range(60))     # > 240 chars
        fetch = lambda: [_show("a", "Blank", "2026-07-25T20:00:00"),
                         {**_show("a", "Has", "2026-07-25T21:00:00"), "excerpt": "listing"}]
        detail = lambda url: (long_desc, "", None, [])
        with patch.object(scraper, "SOURCES", [_src("a", fetch, detail=detail)]):
            payload = scraper.aggregate(now=NOW)
        by_title = {s["title"]: s for s in payload["shows"]}
        blank, has = by_title["Blank"], by_title["Has"]
        self.assertEqual(blank["description"], long_desc)
        self.assertTrue(blank["excerpt"])
        self.assertTrue(blank["excerpt"].endswith("…"))
        self.assertLessEqual(len(blank["excerpt"]), 241)
        self.assertTrue(long_desc.startswith(blank["excerpt"][:-1]))
        self.assertFalse(blank["excerpt"][:-1].endswith(" "))    # cut at a word
        self.assertEqual(has["excerpt"], "listing")
        # Also applied when a cached detail is reused (no refetch needed).
        storage.save_payload(payload)
        with patch.object(scraper, "SOURCES",
                          [_src("a", fetch, detail=Mock(side_effect=MustNotScrape()))]):
            again = scraper.aggregate(now=NOW + timedelta(days=1))
        self.assertTrue({s["title"]: s for s in again["shows"]}["Blank"]["excerpt"])
        self.assertEqual(scraper._excerpt("short one"), "short one")

    def test_detail_deadline_already_elapsed_fetches_nothing(self):
        # With the per-run deadline already past, no detail page is fetched;
        # the shows still publish, unflagged so the next run picks them up.
        fetch = lambda: [_show("a", "Late", "2026-07-25T20:00:00")]
        detail = Mock(side_effect=MustNotScrape("past the deadline"))
        with patch.object(scraper, "SOURCES", [_src("a", fetch, detail=detail)]), \
             patch.object(scraper, "_DETAIL_DEADLINE", -1):
            payload = scraper.aggregate(now=NOW)
        detail.assert_not_called()
        (show,) = payload["shows"]
        self.assertNotIn("detail_done", show)
        self.assertTrue(payload["sources"][0]["ok"])

    def test_generated_at_uses_injected_clock(self):
        with patch.object(scraper, "SOURCES", [_src("a", lambda: [])]):
            payload = scraper.aggregate(now=NOW)
        self.assertEqual(payload["generated_at"], NOW.isoformat())

    def test_refresh_details_forces_due_but_keeps_stamp_on_failure(self):
        # REFRESH_DETAILS=1 must re-scrape a source that is not due, yet a
        # source that fails on that run keeps its last-good scraped_at for
        # provenance instead of carrying None forever.
        last = (NOW - timedelta(hours=1)).isoformat()
        prev = scraper.build_payload(
            [_show("a", "Carried", "2026-07-25T20:00:00")],
            [{"id": "a", "org": "Org", "city": "Chicago", "count": 1, "ok": True,
              "stale": False, "scraped_at": last, "error": None}])
        storage.save_payload(prev)
        fetch = Mock(side_effect=RuntimeError("site down"))
        os.environ["REFRESH_DETAILS"] = "1"
        with patch.object(scraper, "SOURCES", [_src("a", fetch)]):
            payload = scraper.aggregate(now=NOW)
        fetch.assert_called_once()
        (summary,) = payload["sources"]
        self.assertTrue(summary["stale"])
        self.assertEqual(summary["scraped_at"], last)
        self.assertEqual([s["title"] for s in payload["shows"]], ["Carried"])

    def test_corrupt_carried_row_is_dropped_not_fatal(self):
        # A non-dict row in the previous payload (hand edit, partial write)
        # must be dropped from the carry, not abort the whole run.
        prev = scraper.build_payload(
            [_show("a", "Fine", "2026-07-25T20:00:00")],
            [{"id": "a", "org": "Org", "city": "Chicago", "count": 1, "ok": True,
              "stale": False, "scraped_at": (NOW - timedelta(hours=1)).isoformat(),
              "error": None}])
        prev["shows"].append("not a show")
        storage.save_payload(prev)
        with patch.object(scraper, "SOURCES", [_src("a", Mock(side_effect=MustNotScrape()))]):
            payload = scraper.aggregate(now=NOW)
        self.assertEqual([s["title"] for s in payload["shows"]], ["Fine"])
        self.assertEqual(payload["sources"][0]["count"], 1)


class DetailEnrichmentTests(unittest.TestCase):
    def test_deadline_stops_new_fetches_and_leaves_rest_unflagged(self):
        # One worker, a detail page that hangs past the deadline: the first
        # fetch (started in time) lands, the queued ones are skipped and stay
        # unflagged/uncached so the next run retries them.
        calls = []
        def slow_detail(url):
            calls.append(url)
            time.sleep(0.2)
            return (f"desc {url}", "", None, [])
        shows = [_show("a", f"S{i}", "2026-07-25T20:00:00") for i in range(3)]
        prev_detail = {}
        with patch.object(scraper, "_DETAIL_WORKERS", 1):
            attempted = scraper._enrich_details(shows, slow_detail, prev_detail, 400,
                                                deadline=time.monotonic() + 0.05)
        self.assertEqual(attempted, 1)
        self.assertEqual(calls, [shows[0]["url"]])
        self.assertTrue(shows[0]["detail_done"])
        self.assertEqual(shows[0]["description"], f"desc {shows[0]['url']}")
        for s in shows[1:]:
            self.assertNotIn("detail_done", s)
            self.assertEqual(s["description"], "")
        self.assertEqual(set(prev_detail), {shows[0]["url"]})

    def test_a_refusal_ends_the_sources_fetches(self):
        shows = [_show("a", f"S{i}", "2026-07-25T20:00:00") for i in range(5)]
        detail = Mock(side_effect=[("d", "", None, []), Challenged("429")])
        with self.assertLogs("ucb.scraper", level="WARNING") as logs:
            attempted = scraper._enrich_details(shows, detail, {}, 400, workers=1, label="src")
        self.assertEqual((attempted, detail.call_count), (2, 2))
        self.assertEqual([bool(s.get("detail_done")) for s in shows], [True] + [False] * 4)
        self.assertEqual(len(logs.output), 1)
        for part in ("src: 1 of 2", "https://x.test/S1", "Challenged('429')", "3 not requested"):
            self.assertIn(part, logs.output[0])

    def test_failures_are_summed_up_in_one_warning(self):
        shows = [_show("a", f"S{i}", "2026-07-25T20:00:00") for i in range(3)]
        with self.assertLogs("ucb.scraper", level="WARNING") as logs:
            scraper._enrich_details(shows, lambda u: None, {}, 400, label="ucb_ny")
        (line,) = logs.output
        self.assertIn("ucb_ny: 3 of 3 detail page(s) could not be read, e.g. https://x.test/S0", line)

    def test_mostly_blank_pages_are_not_cached_but_a_few_are(self):
        def run(blank, total):
            shows = [_show("a", f"S{i}", "2026-07-25T20:00:00") for i in range(total)]
            pages = {s["url"]: ("" if i < blank else "copy", "", None, []) for i, s in enumerate(shows)}
            scraper._enrich_details(shows, pages.get, {}, 400)
            return [bool(s.get("detail_done")) for s in shows]
        self.assertEqual(run(1, 1), [True])
        self.assertEqual(run(2, 6), [True] * 6)
        with self.assertLogs("ucb.scraper", level="WARNING"):
            self.assertEqual(run(4, 6), [False] * 4 + [True] * 2)

    def test_overrides_let_the_page_decide(self):
        page = ("d", "", "https://x.test/page.jpg", [], True)
        for overrides, image, free in ((("image", "is_free"), "https://x.test/page.jpg", True),
                                       ((), "https://x.test/listing.jpg", False)):
            show = {**_show("a", "S", "2026-07-25T20:00:00"), "image": "https://x.test/listing.jpg"}
            scraper._enrich_details([show], lambda u: page, {}, 400, overrides=overrides)
            self.assertEqual((show["image"], show["is_free"]), (image, free))

    def test_no_deadline_fetches_everything(self):
        shows = [_show("a", f"S{i}", "2026-07-25T20:00:00") for i in range(3)]
        n = scraper._enrich_details(shows, lambda u: ("d", "", None, []), {}, 400)
        self.assertEqual(n, 3)
        self.assertTrue(all(s["detail_done"] for s in shows))


class RunSourcesTests(unittest.TestCase):
    def test_carried_item_keep_cannot_judge_is_dropped_not_fatal(self):
        # keep() blowing up on one malformed carried row must drop that row
        # and keep the rest, never abort the run before any feed is saved.
        def keep(item, today):
            if item.get("start") == "garbage":
                raise ValueError("unparseable")
            return True
        prev = {"a": [{"title": "Fine", "start": "2026-07-25"},
                      {"title": "Bad", "start": "garbage"}]}
        fetch = Mock(side_effect=MustNotScrape("not due"))
        items, summary = aggregation.run_sources(
            [_src("a", fetch)], previous_items=prev,
            prev_scraped={"a": (NOW - timedelta(hours=1)).isoformat()}, now=NOW,
            intervals={}, default_interval=24 * 3600, grace=1800, keep=keep)
        fetch.assert_not_called()
        self.assertEqual([x["title"] for x in items], ["Fine"])
        self.assertEqual(summary[0]["count"], 1)


class ClassesAggregateTests(AggregatorHarness):
    def test_daily_cadence_and_undated_kept(self):
        fetch = lambda: [make_class(id="x/1", title="Dated", start="2026-08-01",
                                    source="x", org="O", city="Chicago"),
                         make_class(id="x/2", title="Undated",
                                    source="x", org="O", city="Chicago"),
                         make_class(id="x/3", title="Ended", start="2026-07-01",
                                    source="x", org="O", city="Chicago")]
        with patch.object(classes_mod, "CLASS_SOURCES",
                          [{"id": "x", "org": "O", "city": "Chicago", "fetch": fetch}]):
            payload = classes_mod.aggregate_classes(now=NOW)
        self.assertEqual(sorted(c["title"] for c in payload["classes"]),
                         ["Dated", "Undated"])

    def test_not_due_carries(self):
        prev = {"generated_at": NOW.isoformat(), "count": 1,
                "sources": [{"id": "x", "org": "O", "city": "Chicago", "count": 1,
                             "ok": True, "stale": False,
                             "scraped_at": (NOW - timedelta(hours=2)).isoformat(),
                             "error": None}],
                "classes": [make_class(id="x/1", title="Carried", start="2026-08-01",
                                       source="x", org="O", city="Chicago")]}
        storage.save_classes(prev)
        fetch = Mock(side_effect=MustNotScrape("not due"))
        with patch.object(classes_mod, "CLASS_SOURCES",
                          [{"id": "x", "org": "O", "city": "Chicago", "fetch": fetch}]):
            payload = classes_mod.aggregate_classes(now=NOW)
        fetch.assert_not_called()
        self.assertEqual([c["title"] for c in payload["classes"]], ["Carried"])
        self.assertEqual(payload["generated_at"], NOW.isoformat())

    def test_ucb_seat_availability_refreshes_without_new_class_detection(self):
        fetch = Mock(side_effect=[
            [make_class(id="ucb_ny/1", title="Improv", is_full=False)],
            [make_class(id="ucb_ny/1", title="Improv", is_full=True)],
        ])
        source = {"id": "ucb_ny", "org": "UCB", "city": "New York", "fetch": fetch}
        with patch.object(classes_mod, "CLASS_SOURCES", [source]):
            storage.save_classes(classes_mod.aggregate_classes(now=NOW))
            payload = classes_mod.aggregate_classes(now=NOW + timedelta(hours=1))
        self.assertTrue(payload["classes"][0]["is_full"])

    def test_null_title_does_not_break_sort(self):
        # Two classes sharing a start where one has a present-but-null title
        # used to raise TypeError in the sort tie-break and abort the run.
        fetch = lambda: [make_class(id="x/1", title="B", start="2026-08-01",
                                    source="x", org="O", city="Chicago"),
                         {**make_class(id="x/2", title="A", start="2026-08-01",
                                       source="x", org="O", city="Chicago"), "title": None}]
        with patch.object(classes_mod, "CLASS_SOURCES",
                          [{"id": "x", "org": "O", "city": "Chicago", "fetch": fetch}]):
            payload = classes_mod.aggregate_classes(now=NOW)
        self.assertEqual([c["title"] for c in payload["classes"]], [None, "B"])


class ClassDetailEnrichmentTests(AggregatorHarness):
    """A class source with a `detail` function gets each class's page fetched
    once; later runs copy the fields from the previous payload by class id."""

    @staticmethod
    def _row(cid, **kw):
        return make_class(id=f"x/{cid}", title=f"Class {cid}", url=f"https://x.test/{cid}",
                          start="2026-08-01", source="x", org="O", city="Chicago", **kw)

    def _run(self, fetch, detail, **kw):
        src = [{"id": "x", "org": "O", "city": "Chicago", "fetch": fetch, "detail": detail}]
        with patch.object(classes_mod, "CLASS_SOURCES", src):
            return classes_mod.aggregate_classes(**kw)

    def test_detail_fills_only_fields_the_listing_left_empty(self):
        fetch = lambda: [self._row(1, schedule="Mondays 7pm", price="")]
        detail = Mock(return_value={"description": "About it", "location": "Room 2",
                                    "schedule": "from the page", "price": "$50"})
        row = self._run(fetch, detail, now=NOW)["classes"][0]
        self.assertEqual(row["description"], "About it")
        self.assertEqual(row["location"], "Room 2")
        self.assertEqual(row["price"], "$50")
        self.assertEqual(row["schedule"], "Mondays 7pm")    # the listing's wins
        self.assertTrue(row["detail_done"])
        detail.assert_called_once_with("https://x.test/1")

    def test_second_run_reuses_the_previous_payload(self):
        fetch = lambda: [self._row(1), self._row(2)]
        detail = Mock(side_effect=lambda url: {"description": f"desc {url}"})
        storage.save_classes(self._run(fetch, detail, now=NOW))
        self.assertEqual(detail.call_count, 2)
        # A day later the source is due again: nothing is refetched, and a
        # class that appeared since is the only page requested.
        fetch = lambda: [self._row(1), self._row(2), self._row(3)]
        payload = self._run(fetch, detail, now=NOW + timedelta(days=1))
        self.assertEqual(detail.call_count, 3)
        self.assertEqual({c["id"]: c["description"] for c in payload["classes"]},
                         {f"x/{i}": f"desc https://x.test/{i}" for i in (1, 2, 3)})

    def test_migrated_description_survives_until_the_new_page_is_read(self):
        storage.save_classes({"sources": [], "classes": [self._row(1, description="Prior bio")]})
        fetch = lambda: [self._row(1)]
        detail = Mock(return_value=None)
        offline = self._run(fetch, detail, now=NOW)
        self.assertEqual(offline["classes"][0]["description"], "Prior bio")
        self.assertNotIn("detail_done", offline["classes"][0])
        storage.save_classes(offline)
        detail.return_value = {"description": "Current details"}
        updated = self._run(fetch, detail, now=NOW + timedelta(days=1))
        self.assertEqual(updated["classes"][0]["description"], "Current details")
        self.assertTrue(updated["classes"][0]["detail_done"])

    def test_exhausted_budget_keeps_existing_detail_fields(self):
        fetch = lambda: [self._row(1)]
        detail = Mock(return_value={"description": "From the class page"})
        storage.save_classes(self._run(fetch, detail, now=NOW))
        with patch.object(classes_mod, "_DETAIL_BUDGET", 0):
            row = self._run(fetch, detail, now=NOW + timedelta(days=1))["classes"][0]
        self.assertEqual(row["description"], "From the class page")
        self.assertTrue(row["detail_done"])
        detail.assert_called_once()

    def test_failed_fetch_is_left_unflagged_and_retried(self):
        fetch = lambda: [self._row(1), self._row(2)]
        def flaky(url):
            if url.endswith("/1"):
                raise RuntimeError("blocked")
            return None                                   # could not fetch
        first = self._run(fetch, flaky, now=NOW)
        self.assertTrue(all("detail_done" not in c for c in first["classes"]))
        storage.save_classes(first)
        detail = Mock(return_value={"description": "now there"})
        second = self._run(fetch, detail, now=NOW + timedelta(days=1))
        self.assertEqual(detail.call_count, 2)
        self.assertTrue(all(c["description"] == "now there" for c in second["classes"]))

    def test_page_with_nothing_to_add_still_converges(self):
        fetch = lambda: [self._row(1)]
        detail = Mock(return_value={})
        storage.save_classes(self._run(fetch, detail, now=NOW))
        self._run(fetch, detail, now=NOW + timedelta(days=1))
        detail.assert_called_once()

    def test_refresh_details_refetches_everything(self):
        fetch = lambda: [self._row(1)]
        detail = Mock(return_value={"description": "old"})
        storage.save_classes(self._run(fetch, detail, now=NOW))
        detail.return_value = {"description": "new"}
        with patch.dict(os.environ, {"REFRESH_DETAILS": "1"}):
            payload = self._run(fetch, detail, now=NOW + timedelta(minutes=1))
        self.assertEqual(detail.call_count, 2)
        self.assertEqual(payload["classes"][0]["description"], "new")

    def test_budget_caps_pages_per_run(self):
        fetch = lambda: [self._row(i) for i in range(5)]
        detail = Mock(return_value={"description": "d"})
        with patch.object(classes_mod, "_DETAIL_BUDGET", 2):
            payload = self._run(fetch, detail, now=NOW)
        self.assertEqual(detail.call_count, 2)
        self.assertEqual(sum(1 for c in payload["classes"] if c.get("detail_done")), 2)

    def test_deadline_stops_new_fetches(self):
        def slow(url):
            time.sleep(0.2)
            return {"description": "d"}
        items = [self._row(i) for i in range(3)]
        with patch.object(classes_mod, "_DETAIL_WORKERS", 1):
            attempted = classes_mod._enrich_details(items, slow, {}, 10,
                                                    deadline=time.monotonic() + 0.05)
        self.assertEqual(attempted, 1)
        self.assertEqual([bool(c.get("detail_done")) for c in items], [True, False, False])

    def test_detail_overrides_replace_the_listing_value_and_survive_a_rerun(self):
        fetch = lambda: [self._row(1, schedule="short", price="$5")]
        detail = Mock(return_value={"schedule": "full schedule", "price": "$9"})
        src = [{"id": "x", "org": "O", "city": "Chicago", "fetch": fetch, "detail": detail,
                "detail_overrides": ("schedule",)}]
        with patch.object(classes_mod, "CLASS_SOURCES", src):
            first = classes_mod.aggregate_classes(now=NOW)
            storage.save_classes(first)
            second = classes_mod.aggregate_classes(now=NOW + timedelta(days=1))
        for payload in (first, second):
            self.assertEqual(payload["classes"][0]["schedule"], "full schedule")
            self.assertEqual(payload["classes"][0]["price"], "$5")
        detail.assert_called_once()

    def _wgis_run(self, detail, start, schedule, now, version=0):
        src = [{"id": "x", "org": "O", "city": "Chicago", "detail": detail, "detail_overrides": ("schedule",),
                "detail_version": version,
                "fetch": lambda: [{**self._row(1, schedule=schedule), "start": start}]}]
        with patch.object(classes_mod, "CLASS_SOURCES", src):
            payload = classes_mod.aggregate_classes(now=now)
        storage.save_classes(payload)
        return payload["classes"][0]

    def test_a_rescheduled_class_is_read_again(self):
        detail = Mock(return_value={"schedule": "Thursdays 7pm · Aug 6 - Aug 27", "location": "Room 2"})
        jan = ("2026-08-06T19:00:00", "Thu Aug 6 7pm")
        for day in (0, 1):
            row = self._wgis_run(detail, *jan, now=NOW + timedelta(days=day))
        self.assertEqual((row["schedule"], detail.call_count), ("Thursdays 7pm · Aug 6 - Aug 27", 1))
        # The start moved and the page is down: the listing's own schedule stands.
        moved = ("2026-09-01T19:00:00", "Tue Sep 1 7pm")
        detail.return_value = None
        row = self._wgis_run(detail, *moved, now=NOW + timedelta(days=2))
        self.assertEqual((row["schedule"], row["location"]), ("Tue Sep 1 7pm", "Room 2"))
        self.assertNotIn("detail_done", row)
        detail.return_value = {"schedule": "Tuesdays 7pm · Sep 1 - Sep 22"}
        row = self._wgis_run(detail, *moved, now=NOW + timedelta(days=3))
        self.assertEqual((row["schedule"], detail.call_count), ("Tuesdays 7pm · Sep 1 - Sep 22", 3))

    def test_a_page_that_contradicts_the_start_loses_to_the_listing(self):
        detail = Mock(return_value={"schedule": "Thursdays 7pm · Jan 7 - Jan 28, 2027", "description": "Copy"})
        for day in (0, 1):
            row = self._wgis_run(detail, "2027-02-02T19:00:00", "Tue Feb 2 7pm", now=NOW + timedelta(days=day))
            self.assertEqual((row["schedule"], row["description"]), ("Tue Feb 2 7pm", "Copy"))
        detail.assert_called_once()

    def test_a_raised_detail_version_repairs_rows_already_mismatched(self):
        start = ("2027-02-02T19:00:00", "Tue Feb 2 7pm")
        storage.save_classes({"sources": [], "classes": [{**self._row(1, schedule="Thursdays · Jan 7 - Jan 28"),
                                                          "start": start[0], "detail_done": True}]})
        detail = Mock(return_value={"schedule": "Tuesdays 7pm · Feb 2 - Feb 23, 2027"})
        for day in (0, 1):
            row = self._wgis_run(detail, *start, now=NOW + timedelta(days=day), version=1)
        self.assertEqual((row["schedule"], row["detail_v"]), ("Tuesdays 7pm · Feb 2 - Feb 23, 2027", 1))
        detail.assert_called_once()

    def test_a_moved_start_does_not_refetch_where_the_listing_decides(self):
        detail = Mock(return_value={"description": "d"})
        storage.save_classes(self._run(lambda: [self._row(1)], detail, now=NOW))
        self._run(lambda: [{**self._row(1), "start": "2026-08-08"}], detail, now=NOW + timedelta(days=1))
        detail.assert_called_once()

    def test_source_without_detail_is_untouched(self):
        fetch = lambda: [self._row(1)]
        with patch.object(classes_mod, "CLASS_SOURCES",
                          [{"id": "x", "org": "O", "city": "Chicago", "fetch": fetch}]):
            row = classes_mod.aggregate_classes(now=NOW)["classes"][0]
        self.assertNotIn("detail_done", row)
        self.assertEqual(row["location"], "")


class ClassesWatcherForceTests(AggregatorHarness):
    """A class source is forced due when the class watcher's state says it saw
    new classes there ("new_at") after that source's last scrape — the push
    already went out, so the Classes tab must not wait for the daily cadence."""

    SCRAPED = NOW - timedelta(hours=2)      # inside the 24h cadence: not due

    def save_previous(self, scraped):
        """A previous classes.json with one carried class per source;
        `scraped` maps source id -> scraped_at (None = never scraped)."""
        storage.save_classes({
            "generated_at": NOW.isoformat(), "count": len(scraped),
            "sources": [{"id": sid, "org": "O", "city": "Chicago", "count": 1, "ok": True,
                         "stale": False, "scraped_at": when and when.isoformat(), "error": None}
                        for sid, when in scraped.items()],
            "classes": [make_class(id=f"{sid}/old", title=f"{sid} carried", start="2026-08-01",
                                   source=sid, org="O", city="Chicago") for sid in scraped]})

    @staticmethod
    def fresh(sid):
        return Mock(return_value=[make_class(id=f"{sid}/new", title=f"{sid} fresh",
                                             start="2026-08-02", source=sid, org="O",
                                             city="Chicago")])

    @staticmethod
    def sources(**fetches):
        return [{"id": sid, "org": "O", "city": "Chicago", "fetch": fetch}
                for sid, fetch in fetches.items()]

    def test_newer_detection_forces_that_source_and_carries_the_rest(self):
        self.save_previous({"x": self.SCRAPED, "y": self.SCRAPED})
        fetch_x = self.fresh("x")
        fetch_y = Mock(side_effect=MustNotScrape("not due and not forced"))
        state = {"x": {"ids": ["1"], "updated": NOW.isoformat(),
                       "new_at": (self.SCRAPED + timedelta(minutes=5)).isoformat()},
                 "y": {"ids": ["2"], "updated": NOW.isoformat()},
                 "_pending_alerts": []}
        with patch.object(classes_mod, "CLASS_SOURCES", self.sources(x=fetch_x, y=fetch_y)), \
             self.assertLogs("ucb.classes", "INFO") as logs:
            payload = classes_mod.aggregate_classes(now=NOW, watch_state=state)
        fetch_x.assert_called_once()
        fetch_y.assert_not_called()
        self.assertEqual(sorted(c["title"] for c in payload["classes"]),
                         ["x fresh", "y carried"])
        rows = {r["id"]: r for r in payload["sources"]}
        self.assertEqual(rows["x"]["scraped_at"], NOW.isoformat())
        self.assertEqual(rows["y"]["scraped_at"], self.SCRAPED.isoformat())
        self.assertTrue(any("forced due" in line and "x" in line for line in logs.output))

    def test_detection_older_or_equal_to_last_scrape_does_not_force(self):
        for new_at in (self.SCRAPED - timedelta(minutes=1), self.SCRAPED):
            with self.subTest(new_at=new_at):
                self.save_previous({"x": self.SCRAPED})
                fetch = Mock(side_effect=MustNotScrape("already scraped since detection"))
                state = {"x": {"ids": [], "updated": NOW.isoformat(),
                               "new_at": new_at.isoformat()}}
                with patch.object(classes_mod, "CLASS_SOURCES", self.sources(x=fetch)):
                    payload = classes_mod.aggregate_classes(now=NOW, watch_state=state)
                fetch.assert_not_called()
                self.assertEqual([c["title"] for c in payload["classes"]], ["x carried"])

    def test_stamp_formats_compare_as_instants(self):
        # The watcher writes isoformat() with microseconds and +00:00; a "Z"
        # or naive (assumed UTC) stamp must compare as the same instant.
        prev = {"x": self.SCRAPED.isoformat()}
        for new_at, forced in ((self.SCRAPED.strftime("%Y-%m-%dT%H:%M:%SZ"), set()),
                               ((self.SCRAPED + timedelta(microseconds=1)).isoformat(), {"x"}),
                               ((self.SCRAPED + timedelta(seconds=1)).replace(tzinfo=None)
                                .isoformat(), {"x"}),
                               ((self.SCRAPED + timedelta(hours=1))
                                .astimezone(timezone(timedelta(hours=-4))).isoformat(), {"x"})):
            with self.subTest(new_at=new_at), \
                 patch.object(classes_mod, "CLASS_SOURCES", self.sources(x=None)):
                self.assertEqual(classes_mod._forced_by_watcher(
                    {"x": {"new_at": new_at}}, prev), forced)

    def test_detection_with_no_previous_scrape_is_forced(self):
        state = {"x": {"ids": [], "new_at": NOW.isoformat()},
                 "y": {"ids": [], "new_at": NOW.isoformat()}}
        with patch.object(classes_mod, "CLASS_SOURCES", self.sources(x=None, y=None)):
            # x: never scraped (null stamp); y: absent from the previous payload.
            self.assertEqual(classes_mod._forced_by_watcher(state, {"x": None}), {"x", "y"})
            # An unparseable previous stamp is no stamp at all.
            self.assertEqual(classes_mod._forced_by_watcher(
                {"x": state["x"]}, {"x": "not a time"}), {"x"})

    def test_unknown_ids_and_malformed_state_are_ignored(self):
        self.save_previous({"x": self.SCRAPED})
        later = (self.SCRAPED + timedelta(hours=1)).isoformat()
        for state in (None, [], "garbage", {},
                      {"not_a_source": {"new_at": later}},          # not a class source
                      {"x": ["new_at", later]},                     # entry not a dict
                      {"x": "new_at"},
                      {"x": {"ids": []}},                           # never detected
                      {"x": {"new_at": None}},
                      {"x": {"new_at": "yesterday-ish"}},           # unparseable
                      {"x": {"new_at": 1760000000}},
                      {"x": {"new_at": {"at": later}}}):
            with self.subTest(state=state):
                fetch = Mock(side_effect=MustNotScrape("malformed state must not force"))
                with patch.object(classes_mod, "CLASS_SOURCES", self.sources(x=fetch)):
                    payload = classes_mod.aggregate_classes(now=NOW, watch_state=state)
                fetch.assert_not_called()
                self.assertEqual([c["title"] for c in payload["classes"]], ["x carried"])

    def test_forced_source_that_fails_keeps_its_stamp_so_the_next_run_retries(self):
        self.save_previous({"x": self.SCRAPED})
        state = {"x": {"new_at": (self.SCRAPED + timedelta(minutes=5)).isoformat()}}
        fetch = Mock(side_effect=RuntimeError("arlo down"))
        with patch.object(classes_mod, "CLASS_SOURCES", self.sources(x=fetch)):
            payload = classes_mod.aggregate_classes(now=NOW, watch_state=state)
        fetch.assert_called_once()
        (row,) = payload["sources"]
        self.assertTrue(row["stale"])
        self.assertEqual(row["scraped_at"], self.SCRAPED.isoformat())
        with patch.object(classes_mod, "CLASS_SOURCES", self.sources(x=None)):
            self.assertEqual(classes_mod._forced_by_watcher(
                state, {"x": row["scraped_at"]}), {"x"})


class ClassCadenceTests(unittest.TestCase):
    def test_ucb_and_wgis_availability_refresh_hourly(self):
        import classes
        for sid in ("ucb_ny", "ucb_la", "ucb_online", "wgis_ny", "wgis_la"):
            self.assertEqual(classes._CLASS_INTERVALS.get(sid), 3600, sid)
        self.assertNotIn("magnet", classes._CLASS_INTERVALS)

    def test_other_schools_are_due_on_every_scheduled_run(self):
        for minutes, due in ((11 * 60, True), (30, False)):
            fetch = Mock(return_value=[])
            aggregation.run_sources([_src("magnet", fetch)], previous_items={"magnet": [{"id": "magnet/1"}]},
                                    prev_scraped={"magnet": (NOW - timedelta(minutes=minutes)).isoformat()}, now=NOW,
                                    intervals={}, default_interval=classes_mod._DEFAULT_CLASS_INTERVAL,
                                    grace=classes_mod._GRACE, keep=classes_mod._is_upcoming)
            self.assertEqual(fetch.called, due, minutes)

    def test_a_source_with_nothing_published_is_looked_at_on_every_run(self):
        for may_be_empty, due in ((False, True), (True, False)):
            fetch = Mock(return_value=[])
            src = dict(_src("brooklyn_cc", fetch), may_be_empty=may_be_empty)
            aggregation.run_sources([src], previous_items={}, prev_scraped={"brooklyn_cc": NOW.isoformat()}, now=NOW,
                                    intervals={}, default_interval=24 * 3600, grace=6 * 3600, keep=lambda x, t: True)
            self.assertEqual(fetch.called, due, may_be_empty)


if __name__ == "__main__":
    unittest.main()
