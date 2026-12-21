"""Offline tests for the class-alert watcher's pure logic. No network, no
CloudKit — scan/send are exercised only through the functions between them."""
from __future__ import annotations

import unittest
from unittest.mock import patch

import watcher
from watcher import _categories, _category, compose, compose_summary, diff_and_alert

# Arlo tags on UCB event 42057, "Sketch from Improv" with Kevin McDonald —
# the class that went out as `improv_electives` alone and reached nobody.
MCDONALD_TAGS = ["featured-programs", "improv-electives",
                 "sketch-electives", "workshop", "LOC_NY", "TOD_Afternoon"]


class CategoryTests(unittest.TestCase):
    def test_every_matching_tag_in_priority_order(self):
        self.assertEqual(_categories(MCDONALD_TAGS),
                         ["improv_electives", "sketch_electives", "featured_programs", "workshops"])

    def test_primary_is_first_match(self):
        self.assertEqual(_category(MCDONALD_TAGS), "improv_electives")
        self.assertEqual(_category(["improv", "LOC_NY"]), "improv")

    def test_electives_outrank_core_when_both_present(self):
        # The tag list carries Improv_Electives first on purpose.
        self.assertEqual(_categories(["improv", "improv-electives"]),
                         ["improv_electives", "improv"])

    def test_no_category_tags_is_other(self):
        self.assertEqual(_categories(["LOC_NY", "TOD_Evening"]), ["other"])
        self.assertEqual(_category([]), "other")


class CoreCategoryTests(unittest.TestCase):
    def test_ucb_numbered_core_is_exclusive_even_when_tags_cross_categories(self):
        tags = ["improv", "improv-electives", "sketch-and-character",
                "featured-programs", "workshop", "intensive"]
        for school in ("ucb_ny", "ucb_la", "ucb_online"):
            for discipline, levels in (("Improv", (101, 201, 301, 401)), ("Sketch", (101, 201, 301))):
                for level in levels:
                    title = f"{discipline} {level}"
                    if school == "ucb_online":
                        title = f"ONLINE {title}"
                    with self.subTest(school=school, title=title):
                        self.assertEqual(watcher.class_categories(school, title, tags),
                                         [f"{discipline.lower()}_core"])

    def test_numbered_drop_in_and_intensive_follow_the_explicit_core_level(self):
        for title in ("Improv 101 Drop-In", "[Online] Improv 201: Intensive", "Sketch 301 - Intensive"):
            with self.subTest(title=title):
                expected = "sketch_core" if title.startswith("Sketch") else "improv_core"
                self.assertEqual(watcher.class_categories("ucb_ny", title,
                    ["improv", "workshop", "intensive"]), [expected])
        self.assertEqual(watcher.class_categories("ucb_ny", "Improv Drop-In",
                         ["improv", "workshop"]), ["improv", "workshops"])

    def test_ucb_noncore_retains_every_existing_category(self):
        self.assertEqual(watcher.class_categories("ucb_ny", "Sketch from Improv", MCDONALD_TAGS),
                         _categories(MCDONALD_TAGS))
        self.assertEqual(watcher.class_categories("ucb_la", "Musical Improv 101",
                         ["musical-improv", "intensive"]), ["musical_improv", "intensives"])
        self.assertEqual(watcher.class_categories("ucb_ny", "Character 101", ["sketch-and-character"]),
                         ["sketch_character"])

    def test_core_matching_uses_title_heading_not_embedded_course_mentions(self):
        for title in ("Musical Improv 101", "Advanced Improv 101", "Workshop for Improv 101 graduates",
                      "Sketch from Improv", "After Sketch 201: Scene Lab"):
            with self.subTest(title=title):
                self.assertEqual(watcher.class_categories("ucb_ny", title, MCDONALD_TAGS),
                                 _categories(MCDONALD_TAGS))

    def test_exact_source_scoped_levels_and_malformed_numbers_do_not_fall_back(self):
        for title in ("Improv 999", "Improv 1010", "Improv 0101", "Improv 101A", "Sketch 401"):
            with self.subTest(title=title):
                self.assertEqual(watcher.class_categories("ucb_ny", title, ["improv"], "Improv 101"),
                                 ["improv"])
        self.assertEqual(watcher.class_categories("brooklyn_cc", "Improv Level 101"), ["improv"])
        self.assertEqual(watcher.class_categories("brooklyn_cc", "Sketch Level 3"), ["sketch"])
        self.assertEqual(watcher.class_categories("magnet", "Improv Level 1"), ["all"])
        self.assertEqual(watcher.class_categories("ucb", "Improv 101"), ["all"])

    def test_canonical_level_can_identify_renamed_section_but_not_override_conflicting_title(self):
        self.assertEqual(watcher.class_categories("ucb_ny", "Saturday Afternoon Section", [],
                         "3. Improv 101: Improv Basics"), ["improv_core"])
        for title in ("Musical Improv 101", "[Online] Advanced Scene Study"):
            with self.subTest(title=title):
                self.assertEqual(watcher.class_categories("ucb_ny", title,
                                 ["improv-electives"], "Improv 101"), ["improv_electives"])

    def test_bcc_listing_prefixes_and_course_punctuation_match_all_core_levels(self):
        for level in (1, 2, 3, 4):
            title = f"[Aug-Oct] [Virtual] Improv Level {level}: Scene Work w/ Teacher (Mondays)"
            with self.subTest(title=title):
                self.assertEqual(watcher.class_categories("brooklyn_cc", title, level="Improv"),
                                 ["improv_core"])
        for title in ("[Aug-Oct] Sketch: Level 1 w/ Devin Bockrath", "[Sep-Oct] Sketch: Level 2 w/ Alise Morales",
                      "  [Virtual] SKETCH:Level 2  "):
            with self.subTest(title=title):
                self.assertEqual(watcher.class_categories("brooklyn_cc", title), ["sketch_core"])

    def test_bcc_noncore_has_improv_sketch_or_other_categories(self):
        for title, level, expected in (
            ("[Aug-Oct] Musical Improv Level 1: Structure", "Musical Improv", ["improv"]),
            ("Drop-In: Intro to BCC Improv w/ Andy Junk", "Drop-In", ["improv"]),
            ("Sketch from Improv", "Workshop", ["improv", "sketch"]),
            ("Sketch Writing Lab", "Workshop", ["sketch"]),
            ("Scene Lab", "Improv", ["improv"]),
            ("[Sep-Oct] Physical Storytelling 201", "Storytelling", ["other"]),
            ("[Aug-Oct] Clown Level 1", "Clown", ["other"]),
        ):
            with self.subTest(title=title):
                self.assertEqual(watcher.class_categories("brooklyn_cc", title, level=level), expected)


class CategoryScanTests(unittest.TestCase):
    def test_bcc_scan_and_non_ucb_diff_keep_core_out_of_every_noncore_record(self):
        bcc = [
            {"id": "bcc/1", "title": "[Aug-Oct] Improv Level 1: Intro", "level": "Improv"},
            {"id": "bcc/2", "title": "[Sep-Oct] Improv Level 4: Long Forms", "level": "Improv"},
            {"id": "bcc/3", "title": "[Sep-Oct] Sketch: Level 2", "level": "Sketch"},
            {"id": "bcc/4", "title": "Improv Drop-In", "level": "Drop-In"},
            {"id": "bcc/5", "title": "Sketch Lab", "level": "Sketch"},
            {"id": "bcc/6", "title": "Creative Writing", "level": "Workshop",
             "description": "Requires Improv Level 1 and Sketch Level 2."},
        ]
        sources = [
            {"id": "brooklyn_cc", "fetch": lambda: bcc},
            {"id": "magnet", "fetch": lambda: [{"id": "magnet/1", "title": "Improv Level 1"}]},
        ]
        with patch("sources.CLASS_SOURCES", sources):
            scanned = watcher.scan_others()
        self.assertEqual(scanned["brooklyn_cc"]["bcc/2"]["categories"], ["improv_core"])
        # bcc/2 is already known, so five classes are new: under the flood cap,
        # each gets its own record with only its own categories.
        state = {"brooklyn_cc": {"ids": ["bcc/2"]}, "magnet": {"ids": []}}
        alerts = diff_and_alert(scanned, state, per_category=False)
        bcc_alerts = {a["classIDs"]: a for a in alerts if a["school"] == "brooklyn_cc"}
        self.assertEqual(set(bcc_alerts), {"bcc/1", "bcc/3", "bcc/4", "bcc/5", "bcc/6"})
        self.assertEqual(bcc_alerts["bcc/1"]["categories"], ["improv_core"])
        self.assertEqual(bcc_alerts["bcc/3"]["categories"], ["sketch_core"])
        self.assertEqual(bcc_alerts["bcc/1"]["pushTitle"], "New class at Brooklyn Comedy Collective")
        for cid in ("bcc/4", "bcc/5", "bcc/6"):
            with self.subTest(cid=cid):
                self.assertFalse({"improv_core", "sketch_core"} & set(bcc_alerts[cid]["categories"]))
        self.assertEqual(bcc_alerts["bcc/6"]["categories"], ["other"])
        self.assertTrue(all(a["count"] == 1 for a in alerts))
        self.assertEqual(next(a for a in alerts if a["school"] == "magnet")["categories"], ["all"])
        self.assertEqual(diff_and_alert(scanned, state, per_category=False), [])

    def test_non_ucb_record_uses_adapter_level_and_instructor(self):
        sources = [
            {"id": "wgis_la", "fetch": lambda: [
                {"id": "wgis_la/1826", "title": "Level 2", "level": "Currently Running",
                 "instructor": "Carla Cackowski", "start": "2026-10-10T10:00:00"},
                {"id": "wgis_la/1900", "title": "Drop Ins", "level": "Drop Ins", "instructor": ""},
            ]},
            {"id": "magnet", "fetch": lambda: [
                {"id": "magnet/12061", "title": "Level One", "level": "Improv",
                 "instructor": "Jason Farr", "start": "2026-10-13"},
                {"id": "magnet/12062", "title": "Musical Level One", "level": "Musical Improv",
                 "instructor": "", "start": None},
            ]},
        ]
        with patch("sources.CLASS_SOURCES", sources):
            scanned = watcher.scan_others()
        state = {"wgis_la": {"ids": []}, "magnet": {"ids": []}}
        alerts = {a["classIDs"]: a for a in diff_and_alert(scanned, state, per_category=False)}
        self.assertEqual(alerts["magnet/12061"]["pushBody"], "Level One\nJason Farr\nImprov")
        self.assertEqual(alerts["magnet/12062"]["pushBody"], "Musical Level One\nMusical Improv")
        self.assertEqual(alerts["wgis_la/1826"]["pushBody"], "Level 2\nCarla Cackowski",
                         "a status bucket is not a class type")
        self.assertEqual(alerts["wgis_la/1900"]["pushBody"], "Drop Ins", "a type equal to the title is dropped")
        self.assertEqual(alerts["magnet/12061"]["pushTitle"], "New class at Magnet Theater")
        self.assertTrue(all(a["category"] == "all" and a["categories"][0] == "all"
                            and all(c.startswith("instructor:") for c in a["categories"][1:])
                            for a in alerts.values()))


class ListingUrlScanTests(unittest.TestCase):
    def test_non_ucb_scan_carries_the_adapter_url(self):
        sources = [{"id": "magnet", "fetch": lambda: [
            {"id": "magnet/1", "title": "Level One", "url": "https://magnettheater.com/classes/1"},
            {"id": "magnet/2", "title": "Level Two"},
            {"id": "magnet/3", "title": "Level Three", "url": None},
        ]}]
        with patch("sources.CLASS_SOURCES", sources):
            scanned = watcher.scan_others()
        self.assertEqual({cid: m["url"] for cid, m in scanned["magnet"].items()},
                         {"magnet/1": "https://magnettheater.com/classes/1", "magnet/2": "", "magnet/3": ""})
        alerts = {a["classIDs"]: a for a in diff_and_alert(scanned, {"magnet": {"ids": []}}, per_category=False)}
        self.assertEqual(alerts["magnet/1"]["url"], "https://magnettheater.com/classes/1")
        self.assertEqual(alerts["magnet/2"]["url"], "")


def _ucb(title, categories, cid, when="2026-11-01", school="ucb_ny", **extra):
    """A scanned UCB class as scan_ucb() shapes it: bare EventID key, feed id."""
    return cid, {"title": title, "when": when, "categories": categories,
                 "feed_id": f"{school}/{cid}", **extra}


class DiffAndAlertTests(unittest.TestCase):
    def test_first_sight_baselines_without_alerting(self):
        state = {}
        scanned = {"ucb_ny": dict([_ucb("Improv 101", ["improv"], "1")])}
        self.assertEqual(diff_and_alert(scanned, state, per_category=True), [])
        self.assertEqual(state["ucb_ny"]["ids"], ["1"])

    def test_new_class_carries_every_category(self):
        state = {"ucb_ny": {"ids": ["1"]}}
        scanned = {"ucb_ny": dict([
            _ucb("Improv 101", ["improv"], "1"),
            _ucb("Sketch from Improv", _categories(MCDONALD_TAGS), "42057"),
        ])}
        alerts = diff_and_alert(scanned, state, per_category=True)
        self.assertEqual(len(alerts), 1)
        a = alerts[0]
        self.assertEqual(a["school"], "ucb_ny")
        self.assertEqual(a["categories"],
                         ["improv_electives", "sketch_electives", "featured_programs", "workshops"])
        self.assertEqual(a["category"], "improv_electives", "scalar stays the primary")
        self.assertEqual(a["classIDs"], "ucb_ny/42057")
        self.assertEqual(a["count"], 1)
        self.assertEqual(a["pushTitle"], "New class at UCB New York")
        self.assertEqual(a["pushBody"], "Sketch from Improv")

    def test_one_record_per_new_class_even_when_categories_match(self):
        # One record per class: a device's single any-of-my-picks subscription
        # then fires exactly once per class, whatever its category overlap.
        state = {"ucb_ny": {"ids": []}}
        scanned = {"ucb_ny": dict([
            _ucb("Improv 101", ["improv"], "1"),
            _ucb("Improv 201", ["improv"], "2"),
            _ucb("Sketch from Improv", ["improv_electives", "sketch_electives"], "3"),
        ])}
        alerts = diff_and_alert(scanned, state, per_category=True)
        self.assertEqual([a["classIDs"] for a in alerts], ["ucb_ny/1", "ucb_ny/2", "ucb_ny/3"])
        self.assertEqual([a["categories"] for a in alerts],
                         [["improv"], ["improv"], ["improv_electives", "sketch_electives"]])
        self.assertEqual({a["pushTitle"] for a in alerts}, {"New class at UCB New York"})
        self.assertEqual({a["count"] for a in alerts}, {1})

    def test_non_ucb_schools_get_per_class_all_records(self):
        state = {"magnet": {"ids": []}}
        scanned = {"magnet": {"magnet/a": {"title": "Level One", "when": "2026-10-01"},
                              "magnet/b": {"title": "Level Two", "when": "2026-10-02"}}}
        alerts = diff_and_alert(scanned, state, per_category=False)
        self.assertEqual([a["classIDs"] for a in alerts], ["magnet/a", "magnet/b"],
                         "a non-UCB state key is already the feed id")
        self.assertTrue(all(a["categories"] == ["all"] and a["category"] == "all" for a in alerts))
        self.assertEqual(alerts[0]["pushTitle"], "New class at Magnet Theater")
        self.assertEqual(alerts[0]["pushBody"], "Level One")

    def test_state_always_advances_to_current_ids(self):
        state = {"ucb_ny": {"ids": ["old"]}}
        scanned = {"ucb_ny": dict([_ucb("X", ["improv"], "new")])}
        diff_and_alert(scanned, state, per_category=True)
        self.assertEqual(state["ucb_ny"]["ids"], ["new"], "dropped classes leave state")

    def test_empty_scan_keeps_prior_state_and_alerts_nothing(self):
        # A 200-OK-but-empty scrape (markup change, transient empty body) must
        # not wipe the known ids — the next good scan would alert on all of them.
        state = {"ucb_ny": {"ids": ["1", "2"], "updated": "t0", "new_at": "t-1"},
                 "magnet": {"ids": ["a"], "updated": "t0"}}
        with self.assertLogs("ucb.watcher", level="WARNING"):
            alerts = diff_and_alert({"ucb_ny": {}}, state, per_category=True)
            alerts += diff_and_alert({"magnet": {}}, state, per_category=False)
        self.assertEqual(alerts, [])
        self.assertEqual(state["ucb_ny"], {"ids": ["1", "2"], "updated": "t0", "new_at": "t-1"},
                         "new_at is untouched too")
        self.assertEqual(state["magnet"], {"ids": ["a"], "updated": "t0"})
        # ...and the following good scan alerts only on what is genuinely new.
        alerts = diff_and_alert({"ucb_ny": dict([_ucb("A", ["improv"], "1"),
                                                 _ucb("B", ["improv"], "2"),
                                                 _ucb("C", ["improv"], "3")])}, state, per_category=True)
        self.assertEqual([a["classIDs"] for a in alerts], ["ucb_ny/3"])

    def test_empty_scan_of_a_school_that_was_empty_is_fine(self):
        state = {"ucb_la": {"ids": [], "updated": "t0"}}
        self.assertEqual(diff_and_alert({"ucb_la": {}}, state, per_category=True), [])
        self.assertNotEqual(state["ucb_la"]["updated"], "t0", "a legitimately empty school still advances")

    def test_corrupt_state_entry_is_rebaselined(self):
        state = {"ucb_ny": ["not", "a", "dict"]}
        with self.assertLogs("ucb.watcher", level="WARNING"):
            alerts = diff_and_alert({"ucb_ny": dict([_ucb("X", ["improv"], "1")])}, state, per_category=True)
        self.assertEqual(alerts, [])
        self.assertEqual(state["ucb_ny"]["ids"], ["1"])
        self.assertNotIn("new_at", state["ucb_ny"])


class GoneTests(unittest.TestCase):
    """A listing that drops out of a scan and returns is not a new class."""

    def _scan(self, state, *ids):
        return [a["classIDs"] for a in
                diff_and_alert({"magnet": {i: {"title": i} for i in ids}}, state, per_category=False)]

    def test_a_returning_class_is_not_alerted_again(self):
        state = {"magnet": {"ids": ["1", "2", "3"], "updated": "t0"}}
        self.assertEqual(self._scan(state, "3"), [])
        self.assertEqual(set(state["magnet"]["gone"]), {"1", "2"})
        first_seen = dict(state["magnet"]["gone"])
        self.assertEqual(self._scan(state, "3", "4"), ["4"])
        self.assertEqual(state["magnet"]["gone"], first_seen, "the clock starts when a class leaves")
        self.assertEqual(self._scan(state, "1", "2", "3", "4"), [])
        self.assertNotIn("gone", state["magnet"])

    def test_a_class_gone_for_long_is_new_again(self):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        state = {"magnet": {"ids": ["3"], "updated": "t0", "gone": {
            "old": (now - timedelta(days=61)).isoformat(), "recent": (now - timedelta(days=59)).isoformat(),
            "odd": None}}}
        self.assertEqual(self._scan(state, "3", "old", "recent", "odd"), ["old", "odd"])
        state = {"magnet": {"ids": ["3"], "updated": "t0", "gone": "garbage"}}
        self.assertEqual(self._scan(state, "3", "4"), ["4"])

    def test_a_section_that_changed_campus_is_not_gone(self):
        state = {"ucb_ny": {"ids": ["1", "2"]}, "ucb_online": {"ids": []}, "ucb_la": {"ids": []}}
        diff_and_alert({"ucb_ny": dict([_ucb("A", ["improv"], "1")]), "ucb_la": {},
                        "ucb_online": dict([_ucb("B", ["improv"], "2", school="ucb_online")])}, state, per_category=True)
        self.assertNotIn("gone", state["ucb_ny"])


class NewAtStateTests(unittest.TestCase):
    """`new_at` tells the feed publisher a school had a detection its class
    feed may not show yet."""

    def test_detection_sets_new_at_to_the_scan_time(self):
        state = {"ucb_ny": {"ids": ["1"], "updated": "t0"}, "ucb_la": {"ids": ["9"], "updated": "t0"}}
        diff_and_alert({"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2")]),
                        "ucb_la": dict([_ucb("Z", ["improv"], "9", school="ucb_la")])},
                       state, per_category=True)
        self.assertEqual(state["ucb_ny"]["new_at"], state["ucb_ny"]["updated"])
        self.assertNotIn("new_at", state["ucb_la"], "a school with no detection never gains one")
        from datetime import datetime
        self.assertIsNotNone(datetime.fromisoformat(state["ucb_ny"]["new_at"]).tzinfo)

    def test_new_at_is_carried_until_the_next_detection(self):
        state = {"magnet": {"ids": ["magnet/1"], "updated": "t0", "new_at": "2026-10-01T00:00:00+00:00"}}
        scanned = {"magnet": {"magnet/1": {"title": "A"}}}
        diff_and_alert(scanned, state, per_category=False)
        self.assertEqual(state["magnet"]["new_at"], "2026-10-01T00:00:00+00:00")
        self.assertNotEqual(state["magnet"]["updated"], "t0")
        # A class leaving the catalog is not a detection either.
        diff_and_alert({"magnet": {"magnet/2": {"title": "B"}}}, state, per_category=False)
        self.assertNotEqual(state["magnet"]["new_at"], "2026-10-01T00:00:00+00:00", "magnet/2 is new")
        stamp = state["magnet"]["new_at"]
        diff_and_alert({"magnet": {"magnet/2": {"title": "B"}}}, state, per_category=False)
        self.assertEqual(state["magnet"]["new_at"], stamp)

    def test_baseline_does_not_set_new_at(self):
        state = {}
        diff_and_alert({"ucb_ny": dict([_ucb("A", ["improv"], "1")])}, state, per_category=True)
        self.assertEqual(set(state["ucb_ny"]), {"ids", "updated"})


class FloodCapTests(unittest.TestCase):
    """Up to MAX_INDIVIDUAL_ALERTS new classes at a school are per-class
    records; more become one summary record for that school."""

    def _scan(self, n, categories=lambda i: ["improv"]):
        return {"ucb_ny": dict(_ucb(f"Class {i}", categories(i), str(i)) for i in range(n))}

    def test_five_new_classes_are_five_records(self):
        self.assertEqual(watcher.MAX_INDIVIDUAL_ALERTS, 5)
        alerts = diff_and_alert(self._scan(5), {"ucb_ny": {"ids": []}}, per_category=True)
        self.assertEqual([a["count"] for a in alerts], [1] * 5)

    def test_six_new_classes_are_one_summary_with_union_categories(self):
        cats = [["improv"], ["sketch_electives", "featured_programs"], ["improv"],
                ["standup", "improv"], ["workshops"], ["featured_programs"]]
        state = {"ucb_ny": {"ids": []}, "ucb_la": {"ids": []}}
        scanned = self._scan(6, lambda i: cats[i])
        scanned["ucb_la"] = dict([_ucb("Solo", ["acting"], "99", school="ucb_la")])
        with self.assertLogs("ucb.watcher", level="WARNING") as logs:
            alerts = diff_and_alert(scanned, state, per_category=True)
        self.assertTrue(any("6 new classes exceed 5" in line for line in logs.output))
        summary = next(a for a in alerts if a["school"] == "ucb_ny")
        self.assertEqual(len([a for a in alerts if a["school"] == "ucb_ny"]), 1)
        self.assertEqual(summary["count"], 6)
        self.assertEqual(summary["pushTitle"], "6 new classes at UCB New York")
        self.assertEqual(summary["pushBody"], "Class 0\nClass 1\nClass 2\nand 3 more")
        self.assertEqual(summary["categories"],
                         ["improv", "sketch_electives", "featured_programs", "standup", "workshops"],
                         "union in first-seen order")
        self.assertEqual(summary["category"], "improv")
        self.assertEqual(summary["classIDs"], ",".join(f"ucb_ny/{i}" for i in range(6)))
        self.assertEqual(state["ucb_ny"]["new_at"], state["ucb_ny"]["updated"])
        # The cap is per school: another school's single class is still its own record.
        self.assertEqual(next(a for a in alerts if a["school"] == "ucb_la")["classIDs"], "ucb_la/99")

    def test_summary_class_ids_keep_whole_ids_within_900_chars(self):
        items = [{"id": str(i), "title": f"T{i}", "categories": ["all"],
                  "feed_id": f"io_chicago/{'x' * 40}-{i:03d}"} for i in range(40)]
        ids = compose_summary("io_chicago", items)["classIDs"]
        self.assertLessEqual(len(ids), 900)
        kept = ids.split(",")
        self.assertEqual(kept, [i["feed_id"] for i in items[:len(kept)]], "a prefix of whole ids")
        self.assertGreater(len(ids) + 1 + len(items[len(kept)]["feed_id"]), 900, "the next id did not fit")
        self.assertEqual(compose_summary("io_chicago", items)["count"], 40)

class InstructorTokenTests(unittest.TestCase):
    def test_name_key_matches_the_apps_spelling(self):
        # The same pairs are asserted against the app's instructorKey in
        # tests/ios/ClassAlertPreferenceTests.swift.
        for raw, key in (("Will Hines", "will hines"), ("  Shannon   O'Neill ", "shannon o neill"),
                         ("José Peña-Ruiz", "jose pena ruiz"), ("Kevin McDonald (KITH)", "kevin mcdonald kith"),
                         ("", ""), ("—", "")):
            self.assertEqual(watcher.name_key(raw), key, raw)
        self.assertEqual(watcher.name_key(None), "")

    def test_tokens_cover_the_full_name_and_every_run_of_words(self):
        self.assertEqual(watcher.instructor_tokens("Mark David Christenson"),
                         ["instructor:mark david christenson", "instructor:mark david",
                          "instructor:david christenson", "instructor:mark", "instructor:david",
                          "instructor:christenson"])

    def test_several_teachers_and_placeholders(self):
        self.assertEqual(watcher.instructor_tokens("Will Hines and Sarah Claspell"),
                         ["instructor:will hines", "instructor:will", "instructor:hines",
                          "instructor:sarah claspell", "instructor:sarah", "instructor:claspell"])
        self.assertEqual(watcher.instructor_tokens("Andy, Sandy & Mandy"),
                         ["instructor:andy", "instructor:sandy", "instructor:mandy"])
        for placeholder in ("Teacher TBD", "TBA", "Staff", "", None, 7):
            self.assertEqual(watcher.instructor_tokens(placeholder), [], placeholder)

    def test_records_carry_the_tokens_after_their_categories(self):
        item = {"id": "wgis_la/1", "title": "Regifting", "categories": ["all"], "instructor": "Will Hines"}
        record = watcher.compose("wgis_la", item)
        self.assertEqual(record["category"], "all")
        self.assertEqual(record["categories"], ["all", "instructor:will hines", "instructor:will", "instructor:hines"])
        self.assertEqual(item["categories"], ["all"], "the scanned item is not modified")
        core = watcher.compose("ucb_ny", {"id": "1", "title": "Improv 101", "categories": ["improv_core"],
                                           "instructor": "Teacher TBD"})
        self.assertEqual(core["categories"], ["improv_core"])

    def test_a_summary_lists_each_teacher_once(self):
        items = [{"id": f"x/{n}", "title": f"Class {n}", "categories": ["all"], "instructor": who}
                 for n, who in enumerate(["Will Hines", "Will Hines", "Sarah Claspell", "", "Teacher TBD", "Jo"])]
        record = watcher.compose_summary("wgis_la", items)
        self.assertEqual(record["category"], "all")
        self.assertEqual(record["categories"],
                         ["all", "instructor:will hines", "instructor:will", "instructor:hines",
                          "instructor:sarah claspell", "instructor:sarah", "instructor:claspell", "instructor:jo"])


class OthersStaleTests(unittest.TestCase):
    def setUp(self):
        stub = patch("sources.CLASS_SOURCES", [{"id": "ucb_ny"}, {"id": "magnet"}, {"id": "second_city"}])
        stub.start()
        self.addCleanup(stub.stop)

    def test_stale_and_missing_schools_retry_independently_of_successful_peers(self):
        state = self._state(hours_ago=2)
        state["magnet"] = self._state(hours_ago=25)["magnet"]
        self.assertEqual(watcher.due_other_schools(state, 20), {"magnet"})
        del state["magnet"]
        self.assertEqual(watcher.due_other_schools(state, 20), {"magnet"})
        state["_failed_other_scans"] = {"magnet": self._state(hours_ago=0.1)["magnet"]["updated"]}
        self.assertEqual(watcher.due_other_schools(state, 20), set())
        self.assertEqual(watcher.due_other_schools(state, None), {"magnet", "second_city"})
        state["_failed_other_scans"] = {"magnet": self._state(hours_ago=2)["magnet"]["updated"]}
        self.assertEqual(watcher.due_other_schools(state, 20), {"magnet"})

    def _state(self, hours_ago):
        from datetime import datetime, timedelta, timezone
        ts = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
        return {"ucb_ny": {"ids": [], "updated": ts},
                "magnet": {"ids": [], "updated": ts},
                "second_city": {"ids": [], "updated": ts}}

    def test_wgis_is_scanned_on_every_iteration_like_ucb(self):
        from datetime import datetime, timedelta, timezone

        def ago(hours):
            return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()

        sources = [{"id": "magnet"}, {"id": "wgis_la"}, {"id": "wgis_ny"}]
        with patch("sources.CLASS_SOURCES", sources):
            state = {sid: {"ids": [], "updated": ago(0.01)} for sid in ("magnet", "wgis_la", "wgis_ny")}
            self.assertEqual(watcher.due_other_schools(state, 20), {"wgis_la", "wgis_ny"})
            # A failed WGIS scan is retried on the next iteration too.
            state["_failed_other_scans"] = {"wgis_la": ago(0.01)}
            self.assertEqual(watcher.due_other_schools(state, 20), {"wgis_la", "wgis_ny"})

    def test_generic_wgis_heading_is_not_a_class_type(self):
        rows = [{"id": "wgis_la/1", "title": "Regifting", "level": "Classes", "instructor": "Will Hines"},
                {"id": "wgis_la/2", "title": "Level 2", "level": "Currently Running"},
                {"id": "wgis_la/3", "title": "Harold", "level": "Advanced"}]
        with patch("sources.CLASS_SOURCES", [{"id": "wgis_la", "fetch": lambda: rows}]):
            scanned = watcher.scan_others()["wgis_la"]
        self.assertEqual([scanned[f"wgis_la/{n}"]["type"] for n in (1, 2, 3)], ["", "", "Advanced"])
        body = watcher.compose("wgis_la", scanned["wgis_la/1"] | {"id": "wgis_la/1", "categories": ["all"]})["pushBody"]
        self.assertEqual(body, "Regifting\nWill Hines")

    def test_never_scanned_is_stale(self):
        self.assertTrue(watcher.due_other_schools({}, 20))
        self.assertTrue(watcher.due_other_schools({"ucb_ny": {"ids": [], "updated": "2026-09-03T00:00:00+00:00"}}, 20),
                        "UCB-only state has no non-UCB scan on record")

    def test_recent_scan_is_not_stale(self):
        self.assertFalse(watcher.due_other_schools(self._state(hours_ago=2), 20))

    def test_old_scan_is_stale(self):
        self.assertTrue(watcher.due_other_schools(self._state(hours_ago=25), 20))

    def test_ucb_freshness_does_not_count(self):
        state = self._state(hours_ago=30)
        from datetime import datetime, timezone
        state["ucb_ny"]["updated"] = datetime.now(timezone.utc).isoformat()
        self.assertTrue(watcher.due_other_schools(state, 20), "a fresh UCB scan must not mask stale others")


def _item(cid="1", title="Improv 101", categories=("improv",), **extra):
    return {"id": cid, "title": title, "when": "", "categories": list(categories), **extra}


class ComposeTests(unittest.TestCase):
    def test_per_class_record_shape(self):
        a = compose("ucb_la", _item("41719", "Sketch Lab", ["sketch_electives", "featured_programs"],
                                    feed_id="ucb_la/41719", type="Sketch Electives",
                                    instructor="Monika Smith", when="2026-12-01"))
        self.assertEqual(a, {
            "school": "ucb_la", "category": "sketch_electives",
            "categories": ["sketch_electives", "featured_programs", "instructor:monika smith", "instructor:monika", "instructor:smith"], "count": 1,
            "pushTitle": "New class at UCB Los Angeles",
            "pushBody": "Sketch Lab\nMonika Smith\nSketch Electives",
            "classIDs": "ucb_la/41719", "url": "", "recordName": a["recordName"],
        })

    def test_record_name_is_the_same_for_the_same_classes_only(self):
        name = compose("ucb_ny", _item("1", when="2026-12-01"))["recordName"]
        self.assertRegex(name, r"^alert-[0-9a-f]{32}$")
        self.assertEqual(compose("ucb_ny", _item("1", "Retitled", when="2026-12-01"))["recordName"], name)
        for school, item in (("ucb_ny", _item("2", when="2026-12-01")), ("ucb_la", _item("1", when="2026-12-01")),
                             ("ucb_ny", _item("1", when="2027-03-01"))):   # next term under a reused id
            self.assertNotEqual(compose(school, item)["recordName"], name)

    def test_summary_name_covers_ids_past_the_classids_limit(self):
        items = [_item("x" * 60 + str(i)) for i in range(40)]
        a, b = compose_summary("ucb_ny", items), compose_summary("ucb_ny", items[:-1])
        self.assertEqual(a["classIDs"], b["classIDs"], "both lists were cut")
        self.assertNotEqual(a["recordName"], b["recordName"])
        self.assertEqual(compose_summary("ucb_ny", items[::-1])["recordName"], a["recordName"])

    def test_record_carries_the_listing_url_and_a_summary_has_none(self):
        url = "https://ucbcomedy.com/course/?eventtemplate=12&event=41719"
        self.assertEqual(compose("ucb_la", _item("41719", url=url))["url"], url)
        self.assertEqual(compose("ucb_la", _item("41719", url=None))["url"], "")
        items = [_item(str(i), f"T{i}", url=f"https://example.com/{i}") for i in range(6)]
        self.assertEqual(compose_summary("ucb_ny", items)["url"], "")

    def test_summary_body_caps_at_three_titles(self):
        items = [_item(str(i), f"T{i}") for i in range(6)]
        self.assertEqual(compose_summary("ucb_ny", items)["pushBody"], "T0\nT1\nT2\nand 3 more")
        blank_first = [_item("0", "")] + items[1:]
        self.assertEqual(compose_summary("ucb_ny", blank_first)["pushBody"], "T1\nT2\nT3\nand 3 more",
                         "every class is accounted for")

    def test_every_category_key_has_a_label(self):
        for _, key in watcher.UCB_CATEGORY_TAGS:
            self.assertIn(key, watcher.CATEGORY_LABEL)

    def test_each_line_is_cut_to_fit_never_wrapped(self):
        body = compose("ucb_ny", _item(title="Generating Ideas For Stand Up Comedy: Going from Nothing to Something",
                                       instructor=", ".join(["Kevin McDonald"] * 5),
                                       type="W" * 60))["pushBody"]
        lines = body.split("\n")
        self.assertEqual(len(lines), 3, "one line per field, however long")
        for line in lines:
            with self.subTest(line=line):
                self.assertTrue(line.endswith("…"))
                self.assertLessEqual(watcher._line_width(line), watcher._BODY_LINE_BUDGET)
        self.assertTrue(lines[0].startswith("Generating Ideas For Stand Up"))
        self.assertTrue(lines[1].startswith("Kevin McDonald, "))

    def test_short_lines_are_untouched_and_inner_whitespace_collapses(self):
        self.assertEqual(compose("ucb_ny", _item(title="Improv 101", instructor="Monika Smith",
                                                 type="Improv 101: Improv Basics"))["pushBody"],
                         "Improv 101\nMonika Smith\nImprov 101: Improv Basics")
        self.assertEqual(compose("magnet", _item(title="Level\nOne  Two", categories=["all"]))["pushBody"],
                         "Level One Two", "a newline inside a value must not start a new line")

    def test_missing_or_repeated_lines_are_left_out(self):
        self.assertEqual(compose("ucb_ny", _item(title="Improv 101"))["pushBody"], "Improv 101")
        self.assertEqual(compose("ucb_ny", _item(title="Improv 101", type="improv 101"))["pushBody"],
                         "Improv 101", "a category equal to the name is dropped")
        self.assertEqual(compose("ucb_ny", _item(title="Improv  101", type="Improv 101"))["pushBody"],
                         "Improv 101", "...whatever its spacing")
        self.assertEqual(compose("ucb_ny", _item(title="Improv 101", type="Improv", instructor=" "))["pushBody"],
                         "Improv 101\nImprov")

    def test_line_width_measures_accents_and_unknown_glyphs_safely(self):
        self.assertEqual(watcher._line_width("é"), watcher._line_width("e"))
        self.assertEqual(watcher._line_width("漢"), watcher._WIDE_WIDTH)
        self.assertEqual(watcher._line_width("🎃"), watcher._WIDE_WIDTH)
        self.assertEqual(watcher._line_width("Ж"), watcher._NON_ASCII_WIDTH)
        # Measured 288 pt with CoreText: must be cut, not left to wrap.
        self.assertTrue(watcher._fit_line("🎃🎃🎃 Halloween Improv Jam 🎃🎃🎃").endswith("…"))
        self.assertGreater(watcher._line_width("WWW"), watcher._line_width("iii"))
        # All capitals are wider than mixed case: they must be cut earlier.
        caps = watcher._fit_line("WRITE TO SHOOT: WRITING THE SHORT FILM SCRIPT")
        mixed = watcher._fit_line("Write to Shoot: Writing the Short Film Script")
        self.assertLess(len(caps), len(mixed))



class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        import json
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _alert(school="ucb_ny", cid="1"):
    return compose(school, _item(cid))


# A record composed before per-class alerts: a (school, category set) bundle
# with bare UCB EventIDs. One parked in _pending_alerts must still send as is.
_OLD_BUNDLED_ALERT = {
    "school": "ucb_ny", "category": "improv", "categories": ["improv", "sketch_electives"],
    "count": 2, "pushTitle": "New Improv classes at UCB New York", "pushBody": "Improv 201 · Improv 301",
    "classIDs": "42353,42333", "envs": ["production"],
}


class SendAlertsRetryTests(unittest.TestCase):
    """CloudKit is never contacted: urlopen and _sign are patched."""

    def setUp(self):
        from unittest.mock import patch
        p1 = patch.object(watcher, "KEY_ID", "key")
        p2 = patch.object(watcher, "PRIVATE_KEY_PEM", "pem")
        p3 = patch.object(watcher, "ENVIRONMENTS", ["development", "production"])
        p4 = patch.object(watcher, "_sign", return_value={})
        p5 = patch.object(watcher, "KEY_ID_PROD", "")
        for p in (p1, p2, p3, p4, p5):
            p.start()
            self.addCleanup(p.stop)

    def _run(self, alerts, responder):
        from unittest.mock import patch
        calls = []

        def urlopen(req, timeout=None):
            import json
            env = req.full_url.split("/")[6]
            calls.append(env)
            names = [op["record"]["recordName"] for op in json.loads(req.data)["operations"]]
            return responder(env, names)
        with patch.object(watcher.urllib.request, "urlopen", side_effect=urlopen):
            return watcher.send_alerts(alerts), calls

    def test_all_accepted_returns_nothing(self):
        unsent, calls = self._run([_alert()], self._accepted)
        self.assertEqual(unsent, [])
        self.assertEqual(calls, ["development", "production"])

    def test_failed_environment_is_returned_tagged_for_retry(self):
        import io, urllib.error

        def responder(env, names):
            if env == "production":
                raise urllib.error.HTTPError("u", 401, "auth", {}, io.BytesIO(b"bad key"))
            return self._accepted(env, names)
        unsent, _ = self._run([_alert(), _alert(cid="2")], responder)
        self.assertEqual([a["envs"] for a in unsent], [["production"], ["production"]])
        self.assertEqual([a["classIDs"] for a in unsent], ["1", "2"])

    def test_per_record_server_error_counts_as_unsent(self):
        def urlopen_echo(req, timeout=None):
            # Echo the record names back, failing the last one.
            import json
            ops = json.loads(req.data)["operations"]
            recs = [{"recordName": op["record"]["recordName"]} for op in ops]
            recs[-1]["serverErrorCode"] = "BAD_REQUEST"
            return _FakeResponse({"records": recs})
        from unittest.mock import patch
        with patch.object(watcher.urllib.request, "urlopen", side_effect=urlopen_echo):
            unsent = watcher.send_alerts([_alert(), _alert(cid="2")])
        self.assertEqual([(a["classIDs"], a["envs"]) for a in unsent],
                         [("2", ["development", "production"])])

    def test_retried_alert_only_goes_to_the_environments_it_is_owed(self):
        parked = dict(_alert(), envs=["production"])
        unsent, calls = self._run([parked], self._accepted)
        self.assertEqual(calls, ["production"])
        self.assertEqual(unsent, [])

    def test_bad_key_does_not_raise_out_of_send(self):
        from unittest.mock import patch
        with patch.object(watcher, "_sign", side_effect=ValueError("not a PEM")):
            unsent, calls = self._run([_alert()], self._accepted)
        self.assertEqual(calls, [], "signing failed before any request")
        self.assertEqual(unsent[0]["envs"], ["development", "production"])

    @staticmethod
    def _accepted(env, names):
        return _FakeResponse({"records": [{"recordName": name} for name in names]})

    def test_old_bundled_pending_alert_is_written_with_its_original_fields(self):
        import json
        from unittest.mock import patch
        written = []

        def urlopen(req, timeout=None):
            ops = json.loads(req.data)["operations"]
            written.extend((req.full_url.split("/")[6], op["record"]) for op in ops)
            return _FakeResponse({"records": [{"recordName": op["record"]["recordName"]} for op in ops]})
        with patch.object(watcher.urllib.request, "urlopen", side_effect=urlopen):
            unsent = watcher.send_alerts([dict(_OLD_BUNDLED_ALERT)])
        self.assertEqual(unsent, [])
        self.assertEqual([env for env, _ in written], ["production"], "only the owed environment")
        record = written[0][1]
        self.assertEqual(record["recordName"], watcher._alert_name(_OLD_BUNDLED_ALERT), "the same on every retry")
        self.assertEqual({k: v["value"] for k, v in record["fields"].items()},
                         {k: v for k, v in _OLD_BUNDLED_ALERT.items() if k != "envs"})

    def test_a_record_that_already_exists_counts_as_delivered(self):
        def responder(env, names):
            return _FakeResponse({"records": [
                {"recordName": names[0], "serverErrorCode": "CONFLICT", "reason": "record to insert already exists"},
                {"recordName": names[1]},
                {"recordName": names[2], "serverErrorCode": "THROTTLED"}]})
        unsent, _ = self._run([_alert(cid=str(i)) for i in range(3)], responder)
        self.assertEqual([a["classIDs"] for a in unsent], ["2"], "any other error stays pending")

    def test_repeats_of_one_alert_are_written_once_to_every_environment_owed(self):
        names = []

        def responder(env, batch):
            names.append((env, len(batch)))
            return self._accepted(env, batch)
        unsent, _ = self._run([dict(_alert(), envs=["production"]), _alert()], responder)
        self.assertEqual((unsent, names), ([], [("development", 1), ("production", 1)]))

    def _with_poison(self, code, count=5, urls=False):
        import io, urllib.error
        alerts = [_url_alert(str(i)) if urls else _alert(cid=str(i)) for i in range(count)]
        poison = watcher._alert_name(alerts[2])

        def responder(env, names):
            if poison in names:
                raise urllib.error.HTTPError("u", code, "no", {}, io.BytesIO(b"bad record"))
            return self._accepted(env, names)
        return self._run(alerts, responder)

    def test_one_bad_record_does_not_hold_back_the_rest(self):
        for code in (400, 413):
            for count, urls in ((5, False), (5, True), (200, True)):
                with self.subTest(code=code, count=count, urls=urls), \
                     self.assertLogs("ucb.watcher", level="WARNING") as logs:
                    unsent, _ = self._with_poison(code, count, urls)
                    self.assertEqual([(a["classIDs"], a["envs"]) for a in unsent],
                                     [("2", ["development", "production"])])
                    self.assertTrue(any("on its own" in line for line in logs.output))

    def test_refusals_of_the_sender_and_uncertain_failures_are_not_split(self):
        for code in (401, 403, 429, 503):
            unsent, calls = self._with_poison(code)
            self.assertEqual((len(unsent), calls), (5, ["development", "production"]), code)

    def test_a_request_refused_whatever_it_holds_is_split_a_bounded_number_of_times(self):
        import io, urllib.error

        def responder(env, names):
            raise urllib.error.HTTPError("u", 400, "no", {}, io.BytesIO(b"schema"))
        alerts = [_url_alert(str(i)) for i in range(200)]
        unsent, calls = self._run(alerts, responder)
        self.assertEqual([a["classIDs"] for a in unsent], [str(i) for i in range(200)], "nothing is dropped")
        self.assertLessEqual(len(calls), 2 * (watcher._MAX_SPLIT_REQUESTS + 2))

    def test_incomplete_or_unrelated_acknowledgements_remain_pending(self):
        for response in ({}, [], {"records": []}, {"records": [{}]},
                         {"records": [{"recordName": "some-other-record"}]}):
            with self.subTest(response=response):
                unsent, _ = self._run([_alert()], lambda env, names: _FakeResponse(response))
                self.assertEqual(unsent[0]["envs"], ["development", "production"])

    def test_only_unacknowledged_record_is_retried(self):
        unsent, _ = self._run([_alert(cid="1"), _alert(cid="2")],
                             lambda env, names: self._accepted(env, names[:1]))
        self.assertEqual([(a["classIDs"], a["envs"]) for a in unsent],
                         [("2", ["development", "production"])])

    def test_duplicate_acknowledgement_is_not_accepted(self):
        unsent, _ = self._run([_alert()],
                             lambda env, names: self._accepted(env, names * 2))
        self.assertEqual(unsent[0]["envs"], ["development", "production"])

    def test_missing_credentials_preserve_alerts_without_network_calls(self):
        from unittest.mock import patch
        for setting in ("KEY_ID", "PRIVATE_KEY_PEM"):
            with self.subTest(setting=setting), patch.object(watcher, setting, ""):
                unsent, calls = self._run([_alert()], self._accepted)
                self.assertEqual(calls, [])
                self.assertEqual(unsent[0]["envs"], ["development", "production"])

    def test_production_key_does_not_require_a_development_key(self):
        from unittest.mock import patch
        with patch.object(watcher, "KEY_ID", ""), patch.object(watcher, "KEY_ID_PROD", "production-key"):
            unsent, calls = self._run([_alert()], self._accepted)
        self.assertEqual(calls, ["production"])
        self.assertEqual(unsent[0]["envs"], ["development"])

    def test_missing_environment_configuration_preserves_pending(self):
        from unittest.mock import patch
        alerts = [_alert()]
        with patch.object(watcher, "ENVIRONMENTS", []):
            unsent, calls = self._run(alerts, self._accepted)
        self.assertEqual(calls, [])
        self.assertEqual(unsent, alerts)

    def test_unconfigured_pending_environment_is_preserved_until_reenabled(self):
        from unittest.mock import patch
        parked = dict(_alert(), envs=["production"])
        with patch.object(watcher, "ENVIRONMENTS", ["development"]):
            unsent, calls = self._run([parked], self._accepted)
        self.assertEqual(calls, [], "do not resend an already accepted environment")
        self.assertEqual(unsent, [parked])
        unsent, calls = self._run(unsent, self._accepted)
        self.assertEqual(calls, ["production"])
        self.assertEqual(unsent, [])

    def test_success_in_one_environment_does_not_consume_deferred_environment(self):
        from unittest.mock import patch
        parked = dict(_alert(), envs=["development", "production"])
        with patch.object(watcher, "ENVIRONMENTS", ["development"]):
            unsent, calls = self._run([parked], self._accepted)
        self.assertEqual(calls, ["development"])
        self.assertEqual(unsent, [dict(parked, envs=["production"])])

    def test_duplicate_configured_environments_do_not_duplicate_writes(self):
        from unittest.mock import patch
        with patch.object(watcher, "ENVIRONMENTS", ["development", "production", "production"]):
            unsent, calls = self._run([_alert()], self._accepted)
        self.assertEqual(calls, ["development", "production"])
        self.assertEqual(unsent, [])

    def test_large_backlog_and_fresh_alerts_use_bounded_environment_batches(self):
        parked = [dict(_alert(cid=str(i)), envs=["production"]) for i in range(201)]
        batches = []

        def responder(env, names):
            batches.append((env, len(names)))
            self.assertLessEqual(len(names), 200)
            return self._accepted(env, names)

        unsent, _ = self._run(parked + [_alert(cid="fresh")], responder)
        self.assertEqual(unsent, [])
        self.assertEqual(batches, [("development", 1), ("production", 200), ("production", 2)],
                         "accepted environments are not resent; fresh alerts still reach both")

    def test_failed_batch_does_not_block_later_batches_or_retry_their_successes(self):
        parked = [dict(_alert(cid=str(i)), envs=["production"]) for i in range(201)]

        def responder(env, names):
            if env == "production" and len(names) == 200:
                raise TimeoutError("batch request timed out")
            return self._accepted(env, names)

        unsent, calls = self._run(parked + [_alert(cid="fresh")], responder)
        self.assertEqual(calls, ["development", "production", "production"])
        self.assertEqual(unsent, parked[:200], "only the failed production batch stays pending")
        unsent, calls = self._run(unsent, self._accepted)
        self.assertEqual(calls, ["production"])
        self.assertEqual(unsent, [])

    def test_partial_batch_failure_preserves_only_its_unacknowledged_item(self):
        parked = [dict(_alert(cid=str(i)), envs=["production"]) for i in range(201)]

        def responder(env, names):
            return self._accepted(env, names[:-1] if len(names) == 200 else names)

        unsent, calls = self._run(parked, responder)
        self.assertEqual(calls, ["production", "production"])
        self.assertEqual(unsent, [parked[199]])


_URL = "https://ucbcomedy.com/course/?eventtemplate=12&event=1"


def _url_alert(cid="1", url=_URL):
    return compose("ucb_ny", _item(cid, url=url))


class SendAlertsUrlTests(unittest.TestCase):
    """The record's url field, and environments whose schema lacks it."""

    def setUp(self):
        for name, value in (("KEY_ID", "key"), ("PRIVATE_KEY_PEM", "pem"), ("KEY_ID_PROD", ""),
                            ("ENVIRONMENTS", ["production"])):
            p = patch.object(watcher, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(watcher, "_sign", return_value={})
        p.start()
        self.addCleanup(p.stop)

    def _run(self, alerts, responder):
        """responder(env, records) → response; returns (unsent, requests),
        each request being (env, [fields of each record written])."""
        import json
        requests = []

        def urlopen(req, timeout=None):
            records = [op["record"] for op in json.loads(req.data)["operations"]]
            env = req.full_url.split("/")[6]
            requests.append((env, [r["fields"] for r in records]))
            return responder(env, records)
        with patch.object(watcher.urllib.request, "urlopen", side_effect=urlopen):
            return watcher.send_alerts(alerts), requests

    @staticmethod
    def _accept(env, records):
        return _FakeResponse({"records": [{"recordName": r["recordName"]} for r in records]})

    @staticmethod
    def _reject_url(env, records):
        """A schema without the field: per-record error for records carrying it."""
        return _FakeResponse({"records": [
            dict({"recordName": r["recordName"]},
                 **({"serverErrorCode": "BAD_REQUEST"} if "url" in r["fields"] else {}))
            for r in records]})

    def test_url_is_written_as_a_string_only_when_the_alert_has_one(self):
        old = {k: v for k, v in _url_alert("3").items() if k != "url"}   # parked before url existed
        unsent, requests = self._run([_url_alert("1"), _url_alert("2", url=""), old], self._accept)
        self.assertEqual(unsent, [])
        (_, (with_url, empty, legacy)), = requests
        self.assertEqual(with_url["url"], {"value": _URL, "type": "STRING"})
        expected = {"school", "category", "categories", "count", "pushTitle", "pushBody", "classIDs"}
        self.assertEqual(set(empty), expected)
        self.assertEqual(set(legacy), expected)
        self.assertEqual({k: v for k, v in with_url.items() if k != "url"},
                         dict(empty, classIDs={"value": "1", "type": "STRING"}),
                         "nothing else about the record changes")

    def test_record_rejected_with_url_is_resent_once_without_it(self):
        with self.assertLogs("ucb.watcher", level="WARNING") as logs:
            unsent, requests = self._run([_url_alert("1"), _url_alert("2", url=""), _url_alert("3")],
                                         self._reject_url)
        self.assertEqual(unsent, [], "no alert waits on the schema")
        self.assertEqual([(env, len(fields)) for env, fields in requests],
                         [("production", 3), ("production", 2)], "only the rejected records go again")
        self.assertEqual([f["classIDs"]["value"] for f in requests[1][1]], ["1", "3"])
        self.assertTrue(all("url" not in f for f in requests[1][1]))
        schema = [m for m in logs.output if "CloudKit Console" in m]
        self.assertEqual(len(schema), 1, "one schema warning per environment")
        self.assertIn("production: 2 alert record(s)", schema[0])

    def test_one_schema_warning_per_environment_across_batches(self):
        alerts = [_url_alert(str(i)) for i in range(201)]
        with patch.object(watcher, "ENVIRONMENTS", ["development", "production"]), \
             self.assertLogs("ucb.watcher", level="WARNING") as logs:
            unsent, requests = self._run(
                alerts, lambda env, records: (self._accept if env == "development" else self._reject_url)(env, records))
        self.assertEqual(unsent, [])
        self.assertEqual([(env, len(fields)) for env, fields in requests],
                         [("development", 200), ("development", 1),
                          ("production", 200), ("production", 200), ("production", 1), ("production", 1)])
        schema = [m for m in logs.output if "CloudKit Console" in m]
        self.assertEqual(len(schema), 1)
        self.assertIn("production: 201 alert record(s)", schema[0])

    def test_http_4xx_resends_the_whole_request_without_url(self):
        import io, urllib.error

        def responder(env, records):
            if any("url" in r["fields"] for r in records):
                raise urllib.error.HTTPError("u", 400, "bad request", {}, io.BytesIO(b"unknown field url"))
            return self._accept(env, records)
        unsent, requests = self._run([_url_alert("1"), _url_alert("2", url="")], responder)
        self.assertEqual(unsent, [], "the record without a url was in the rejected request too")
        self.assertEqual([len(fields) for _, fields in requests], [2, 2])
        self.assertTrue(all("url" not in f for f in requests[1][1]))

    def test_second_rejection_is_parked_with_the_url_intact(self):
        import io, urllib.error

        def reject(env, records):
            return _FakeResponse({"records": [{"recordName": r["recordName"], "serverErrorCode": "BAD_REQUEST"}
                                              for r in records]})

        def unauthorized(env, records):
            raise urllib.error.HTTPError("u", 401, "auth", {}, io.BytesIO(b"bad key"))
        for responder in (reject, unauthorized):
            with self.subTest(responder=responder.__name__), self.assertLogs("ucb.watcher", level="WARNING") as logs:
                alert = _url_alert()
                unsent, requests = self._run([alert], responder)
                self.assertEqual(unsent, [dict(alert, envs=["production"])])
                self.assertEqual(len(requests), 2, "resent once, never looped")
                self.assertFalse([m for m in logs.output if "CloudKit Console" in m],
                                 "nothing went out without its url")

    def test_uncertain_failures_are_never_resent(self):
        import io, urllib.error

        def server_error(env, records):
            raise urllib.error.HTTPError("u", 503, "unavailable", {}, io.BytesIO(b"try later"))

        def timeout(env, records):
            raise TimeoutError("timed out")

        def network(env, records):
            raise urllib.error.URLError("connection reset")

        def unacknowledged(env, records):
            return _FakeResponse({"records": []})

        def garbled(env, records):
            return _FakeResponse({"unexpected": True})
        for responder in (server_error, timeout, network, unacknowledged, garbled):
            with self.subTest(responder=responder.__name__):
                alert = _url_alert()
                unsent, requests = self._run([alert], responder)
                self.assertEqual(len(requests), 1, "the first write may have landed")
                self.assertEqual(unsent, [dict(alert, envs=["production"])], "parked whole, url included")

    def test_rejection_without_any_url_is_not_resent(self):
        import io, urllib.error

        def bad_request(env, records):
            raise urllib.error.HTTPError("u", 400, "bad request", {}, io.BytesIO(b"no"))
        for responder in (bad_request, lambda env, records: _FakeResponse({"records": [
                {"recordName": r["recordName"], "serverErrorCode": "BAD_REQUEST"} for r in records]})):
            unsent, requests = self._run([_url_alert(url="")], responder)
            self.assertEqual(len(requests), 1)
            self.assertEqual([a["envs"] for a in unsent], [["production"]])

    def test_resend_only_covers_the_rejecting_environment_and_parked_url_retries(self):
        alert = _url_alert()

        def responder(env, records):
            if env == "development":
                raise TimeoutError("timed out")
            return self._reject_url(env, records)
        with patch.object(watcher, "ENVIRONMENTS", ["development", "production"]):
            unsent, requests = self._run([alert], responder)
            self.assertEqual([env for env, _ in requests], ["development", "production", "production"])
            self.assertEqual(unsent, [dict(alert, envs=["development"])])
            # The parked alert still carries its url on the next iteration.
            unsent, requests = self._run(unsent, self._accept)
        self.assertEqual(unsent, [])
        (env, (fields,)), = requests
        self.assertEqual((env, fields["url"]["value"]), ("development", _URL))


class TestCloudKitUrlProbeTests(unittest.TestCase):
    """--test writes a probe carrying url and tells a missing field from broken auth."""

    def _probe(self, responder, envs=("production",)):
        import json
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption()).decode()
        writes = []

        def urlopen(req, timeout=None):
            op = json.loads(req.data)["operations"][0]
            if op["operationType"] == "delete":
                writes.append("delete")
                return _FakeResponse({"records": []})
            writes.append(sorted(op["record"]["fields"]))
            return responder(op["record"])
        with patch.object(watcher, "KEY_ID", "key"), patch.object(watcher, "KEY_ID_PROD", ""), \
             patch.object(watcher, "PRIVATE_KEY_PEM", pem), \
             patch.object(watcher.urllib.request, "urlopen", side_effect=urlopen), \
             self.assertLogs("ucb.watcher", level="INFO") as logs:
            code = watcher.test_cloudkit(list(envs))
        return code, writes, logs.output

    @staticmethod
    def _ok(record):
        return _FakeResponse({"records": [{"recordName": record["recordName"]}]})

    def test_probe_carries_url_and_is_cleaned_up(self):
        code, writes, logs = self._probe(self._ok)
        self.assertEqual(code, 0)
        self.assertEqual(len(writes), 2)
        self.assertIn("url", writes[0])
        self.assertEqual(writes[1], "delete")
        self.assertTrue(any("url field accepted" in m for m in logs))

    def test_rejected_url_is_reported_as_schema_not_as_auth_failure(self):
        import io, urllib.error

        def per_record(record):
            if "url" in record["fields"]:
                return _FakeResponse({"records": [{"recordName": record["recordName"],
                                                   "serverErrorCode": "BAD_REQUEST"}]})
            return self._ok(record)

        def http_400(record):
            if "url" in record["fields"]:
                raise urllib.error.HTTPError("u", 400, "bad", {}, io.BytesIO(b"unknown field"))
            return self._ok(record)
        for responder in (per_record, http_400):
            with self.subTest(responder=responder.__name__):
                code, writes, logs = self._probe(responder)
                self.assertEqual(code, 0, "auth works")
                self.assertIn("url", writes[0])
                self.assertNotIn("url", writes[1])
                self.assertEqual(writes[2], "delete")
                self.assertTrue(any(m.startswith("WARNING") and "CloudKit Console" in m for m in logs))
                self.assertFalse([m for m in logs if m.startswith("ERROR")])

    def test_broken_auth_still_fails(self):
        import io, urllib.error

        def unauthorized(record):
            raise urllib.error.HTTPError("u", 401, "auth", {}, io.BytesIO(b"bad key"))

        def unavailable(record):
            raise urllib.error.HTTPError("u", 503, "down", {}, io.BytesIO(b"later"))
        for responder, attempts in ((unauthorized, 2), (unavailable, 1)):
            with self.subTest(responder=responder.__name__):
                code, writes, logs = self._probe(responder)
                self.assertEqual(code, 1)
                self.assertEqual(len(writes), attempts)
                self.assertTrue(any(m.startswith("ERROR") for m in logs))
                self.assertFalse(any("CloudKit Console" in m for m in logs))


class MainAtLeastOnceTests(unittest.TestCase):
    """main() with the scans and CloudKit patched: state is written after the
    send, unsent alerts are parked in the state file and retried next run."""

    def setUp(self):
        import os, tempfile
        from unittest.mock import patch
        self.dir = tempfile.mkdtemp()
        p = patch.object(watcher, "STATE_PATH", os.path.join(self.dir, "state.json"))
        p.start(); self.addCleanup(p.stop)
        env = patch.dict(os.environ)
        env.start(); self.addCleanup(env.stop)
        os.environ.pop(watcher.NEW_CLASSES_FILE_ENV, None)

    def _marker(self):
        """Point WATCH_NEW_CLASSES_FILE at a fresh path; return a reader."""
        import os
        path = os.path.join(self.dir, "new-classes.txt")
        os.environ[watcher.NEW_CLASSES_FILE_ENV] = path

        def lines():
            if not os.path.exists(path):
                return None
            with open(path, encoding="utf-8") as f:
                return f.read().splitlines()
        return lines

    def _main(self, scanned, send_result, argv=("--ucb",)):
        from unittest.mock import patch
        sent = []

        def send(alerts):
            sent.extend(alerts)
            return send_result(alerts)
        with patch.object(watcher, "scan_ucb", return_value=scanned), \
             patch.object(watcher, "send_alerts", side_effect=send), \
             patch.object(watcher.sys, "argv", ["watcher.py", *argv]):
            rc = watcher.main()
        return rc, sent, watcher.load_state()

    def test_unsent_alerts_are_parked_and_exit_is_nonzero(self):
        watcher.save_state({"ucb_ny": {"ids": ["1"]}, "ucb_la": {"ids": []}, "ucb_online": {"ids": []}})
        scanned = {"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2")]),
                   "ucb_la": {}, "ucb_online": {}}
        rc, sent, state = self._main(scanned, lambda alerts: [dict(a, envs=["production"]) for a in alerts])
        self.assertEqual(rc, 1)
        self.assertEqual([a["classIDs"] for a in sent], ["ucb_ny/2"])
        self.assertEqual(state["ucb_ny"]["ids"], ["1", "2"], "state still advances")
        self.assertEqual([a["classIDs"] for a in state[watcher.PENDING_KEY]], ["ucb_ny/2"])
        self.assertEqual(state[watcher.PENDING_KEY][0]["envs"], ["production"])
        self.assertTrue(watcher.due_other_schools(state, 20), "a parked list is not a school stamp")

        # Next iteration: nothing new, but the parked alert is retried first
        # and, once accepted, the slot is cleared.
        rc, sent, state = self._main(scanned, lambda alerts: [])
        self.assertEqual(rc, 0)
        self.assertEqual([(a["classIDs"], a.get("envs")) for a in sent], [("ucb_ny/2", ["production"])])
        self.assertNotIn(watcher.PENDING_KEY, state)

    def test_a_failed_write_leaves_the_old_state_whole(self):
        import os
        watcher.save_state({"ucb_ny": {"ids": ["1"]}})
        with self.assertRaises(TypeError):
            watcher.save_state({"a": 1, "z": {1}})     # fails after part of the file was written
        self.assertEqual(watcher.load_state(), {"ucb_ny": {"ids": ["1"]}})
        self.assertEqual(os.listdir(self.dir), ["state.json"])

    def _send_pending(self, send_result):
        with patch.object(watcher, "scan_ucb", side_effect=AssertionError("scanned")), \
             patch.object(watcher, "scan_others", side_effect=AssertionError("scanned")):
            return self._main({}, send_result, argv=("--send-pending",))

    def test_park_then_send_pending_across_runs(self):
        """The workflow's order. What is committed is the state as --park left
        it, so each run starts with the alerts the last one already sent."""
        watcher.save_state({"ucb_ny": {"ids": ["1"]}})
        delivered = set()

        def cloudkit(alerts):       # creating an existing record is accepted, not pushed
            delivered.update(watcher._alert_name(a) for a in alerts)
            return []

        def run(*ids):
            _, settled, _ = self._send_pending(cloudkit)
            scanned = {"ucb_ny": dict(_ucb(i, ["improv"], i) for i in ids)}
            rc, sent, committed = self._main(scanned, cloudkit, argv=("--ucb", "--park"))
            self.assertEqual((rc, sent), (0, []), "--park sends nothing")
            _, fresh, after = self._send_pending(cloudkit)
            self.assertNotIn(watcher.PENDING_KEY, after)
            watcher.save_state(committed)       # the runner's later changes are lost
            return ([[a["classIDs"] for a in batch] for batch in (settled, fresh)],
                    [a["classIDs"] for a in committed.get(watcher.PENDING_KEY, [])])
        self.assertEqual(run("1", "2"), ([[], ["ucb_ny/2"]], ["ucb_ny/2"]))
        self.assertEqual(run("1", "2", "3"), ([["ucb_ny/2"], ["ucb_ny/3"]], ["ucb_ny/3"]))
        self.assertEqual(run("1", "2", "3"), ([["ucb_ny/3"], []], []), "nothing accumulates")
        self.assertEqual(len(delivered), 2, "one record per class")

    def test_park_keeps_what_an_earlier_run_could_not_deliver(self):
        old = dict(_alert(cid="old"), envs=["production"])
        watcher.save_state({"ucb_ny": {"ids": ["1"]}, watcher.PENDING_KEY: [old]})
        rc, _, state = self._send_pending(lambda alerts: alerts)
        self.assertEqual((rc, state[watcher.PENDING_KEY]), (1, [old]))
        self._main({"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2")])}, None,
                   argv=("--ucb", "--park"))
        self.assertEqual([a["classIDs"] for a in watcher.load_state()[watcher.PENDING_KEY]], ["old", "ucb_ny/2"])

    def test_a_lost_state_detects_the_same_classes_under_the_same_name(self):
        scanned = {"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2")])}
        names = []
        for _ in range(2):
            watcher.save_state({"ucb_ny": {"ids": ["1"]}})
            _, sent, _ = self._main(scanned, lambda alerts: [])
            names.append([watcher._alert_name(a) for a in sent])
        self.assertEqual(names[0], names[1])

    def test_a_small_school_may_stay_empty_after_a_week(self):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        for days, marked, rc in ((6, True, 1), (8, True, 0), (8, False, 1)):
            with self.subTest(days=days, marked=marked):
                source = {"id": "wgis_ny", "fetch": lambda: [], "may_be_empty": marked}
                stamp = (now - timedelta(days=days)).isoformat()
                watcher.save_state({"wgis_ny": {"ids": ["w/1"], "updated": stamp}})
                with patch("sources.CLASS_SOURCES", [source]):
                    got, sent, state = self._main({}, lambda alerts: [], argv=("--all",))
                    self.assertEqual((got, sent, state["wgis_ny"]["ids"]), (rc, [], ["w/1"]))
                    self.assertEqual("_failed_other_scans" in state, rc == 1)
                    source["fetch"] = lambda: [{"id": "w/1", "title": "Back"}]
                    got, sent, _ = self._main({}, lambda alerts: [], argv=("--all",))
                    self.assertEqual((got, sent), (0, []), "the class returning is not new")

    def test_clean_run_exits_zero_and_parks_nothing(self):
        watcher.save_state({"ucb_ny": {"ids": []}, "ucb_la": {"ids": []}, "ucb_online": {"ids": []}})
        rc, sent, state = self._main({"ucb_ny": dict([_ucb("A", ["improv"], "1")]), "ucb_la": {}, "ucb_online": {}},
                                     lambda alerts: [])
        self.assertEqual(rc, 0)
        self.assertEqual(len(sent), 1)
        self.assertNotIn(watcher.PENDING_KEY, state)

    def test_pending_slot_tolerates_garbage(self):
        self.assertEqual(watcher.pending_alerts({watcher.PENDING_KEY: "junk"}), [])
        self.assertEqual(watcher.pending_alerts({watcher.PENDING_KEY: [{"x": 1}, _alert()]})[0]["school"], "ucb_ny")
        state = {watcher.PENDING_KEY: []}
        watcher.pending_alerts(state)
        self.assertNotIn(watcher.PENDING_KEY, state, "the slot is consumed")

    def test_missing_credentials_park_new_alert_and_fail_run(self):
        from unittest.mock import patch
        watcher.save_state({"ucb_ny": {"ids": ["1"]}})
        scanned = {"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2")])}
        send = watcher.send_alerts
        with patch.object(watcher, "PRIVATE_KEY_PEM", ""), \
             patch.object(watcher, "ENVIRONMENTS", ["development", "production"]):
            rc, sent, state = self._main(scanned, send)
        self.assertEqual(rc, 1)
        self.assertEqual(state["ucb_ny"]["ids"], ["1", "2"])
        self.assertEqual(state[watcher.PENDING_KEY][0]["classIDs"], "ucb_ny/2")
        self.assertEqual(state[watcher.PENDING_KEY][0]["envs"], ["development", "production"])

    def test_more_than_fifty_failed_alerts_remain_pending_and_all_retry(self):
        parked = [dict(_alert(cid=str(i)), envs=["production"]) for i in range(51)]
        watcher.save_state({"ucb_ny": {"ids": [str(i) for i in range(51)]},
                            watcher.PENDING_KEY: parked})
        scanned = {"ucb_ny": dict(_ucb(f"Class {i}", ["improv"], str(i)) for i in range(52))}
        with self.assertLogs("ucb.watcher", level="WARNING") as logs:
            rc, sent, state = self._main(scanned,
                                         lambda alerts: [dict(a, envs=["production"]) for a in alerts])
        self.assertEqual(rc, 1)
        self.assertEqual([a["classIDs"] for a in sent], [str(i) for i in range(51)] + ["ucb_ny/51"])
        self.assertEqual(state[watcher.PENDING_KEY], parked + [dict(sent[-1], envs=["production"])])
        self.assertTrue(any("retaining all 52" in line for line in logs.output))

        rc, sent, state = self._main(scanned, lambda alerts: [])
        self.assertEqual(rc, 0)
        self.assertEqual([a["classIDs"] for a in sent], [str(i) for i in range(51)] + ["ucb_ny/51"])
        self.assertNotIn(watcher.PENDING_KEY, state)

    def test_large_deferred_environment_backlog_survives_repeated_runs(self):
        from unittest.mock import patch
        parked = [dict(_alert(cid=str(i)), envs=["production"]) for i in range(51)]
        watcher.save_state({watcher.PENDING_KEY: parked})
        send = watcher.send_alerts
        with patch.object(watcher, "ENVIRONMENTS", ["development"]), \
             patch.object(watcher.urllib.request, "urlopen") as request:
            for _ in range(2):
                with self.assertLogs("ucb.watcher", level="WARNING"):
                    rc, sent, state = self._main({}, send)
                self.assertEqual(rc, 1)
                self.assertEqual(sent, parked)
                self.assertEqual(state[watcher.PENDING_KEY], parked)
            request.assert_not_called()

    def test_dry_run_does_not_send_advance_state_or_consume_pending(self):
        initial = {"ucb_ny": {"ids": ["1"], "updated": "before"},
                   watcher.PENDING_KEY: [dict(_alert(cid="old"), envs=["production"])]}
        watcher.save_state(initial)
        scanned = {"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2")])}
        rc, sent, state = self._main(scanned, lambda alerts: [], argv=("--ucb", "--dry-run"))
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [])
        self.assertEqual(state, initial)

    def test_first_dry_run_does_not_write_a_baseline(self):
        import os
        scanned = {"ucb_ny": dict([_ucb("A", ["improv"], "1")])}
        rc, sent, state = self._main(scanned, lambda alerts: [], argv=("--ucb", "--dry-run"))
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [])
        self.assertFalse(os.path.exists(watcher.STATE_PATH))

    def test_failed_ucb_scan_still_retries_pending_without_changing_school_state(self):
        from unittest.mock import patch
        school = {"ids": ["1"], "updated": "before"}
        pending = [dict(_alert(cid="2"), envs=["production"])]
        watcher.save_state({"ucb_ny": school, watcher.PENDING_KEY: pending})
        with patch.object(watcher, "scan_ucb", side_effect=RuntimeError("catalog unavailable")), \
             patch.object(watcher, "send_alerts", return_value=[]) as send, \
             patch.object(watcher.sys, "argv", ["watcher.py", "--ucb"]):
            rc = watcher.main()
        self.assertEqual(rc, 1, "the workflow must still report the failed scan")
        send.assert_called_once_with(pending)
        self.assertEqual(watcher.load_state(), {"ucb_ny": school})

    def test_failed_first_ucb_scan_does_not_baseline_school(self):
        from unittest.mock import patch
        with patch.object(watcher, "scan_ucb", side_effect=RuntimeError("catalog unavailable")), \
             patch.object(watcher, "send_alerts", return_value=[]), \
             patch.object(watcher.sys, "argv", ["watcher.py", "--ucb"]):
            self.assertEqual(watcher.main(), 1)
        self.assertEqual(watcher.load_state(), {})

    def test_marker_appends_each_school_with_new_classes_once(self):
        lines = self._marker()
        with open(watcher.os.environ[watcher.NEW_CLASSES_FILE_ENV], "w", encoding="utf-8") as f:
            f.write("brooklyn_cc\n")   # an earlier run's line the workflow hasn't consumed yet
        watcher.save_state({"ucb_ny": {"ids": ["1"]}, "ucb_la": {"ids": []}, "ucb_online": {"ids": ["5"]}})
        scanned = {"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2"),
                                   _ucb("C", ["standup"], "3")]),
                   "ucb_la": dict([_ucb("D", ["acting"], "7", school="ucb_la")]),
                   "ucb_online": dict([_ucb("E", ["improv"], "5", school="ucb_online")])}
        rc, sent, state = self._main(scanned, lambda alerts: [])
        self.assertEqual(rc, 0)
        self.assertEqual(len(sent), 3)
        self.assertEqual(lines(), ["brooklyn_cc", "ucb_ny", "ucb_la"])
        self.assertIn("new_at", state["ucb_ny"])
        self.assertNotIn("new_at", state["ucb_online"])
        # Nothing new next iteration: nothing appended.
        self._main(scanned, lambda alerts: [])
        self.assertEqual(lines(), ["brooklyn_cc", "ucb_ny", "ucb_la"])

    def test_campus_move_refreshes_both_feeds_without_realerting_the_section(self):
        lines = self._marker()
        watcher.save_state({"ucb_ny": {"ids": ["44239"]}, "ucb_online": {"ids": []}})
        scanned = {"ucb_ny": {}, "ucb_online": dict([
            _ucb("ONLINE Sketch 201", ["sketch_core"], "44239", school="ucb_online"),
            _ucb("New Sketch", ["sketch_electives"], "section-sketch-038", school="ucb_online")])}
        rc, sent, state = self._main(scanned, lambda alerts: [])
        self.assertEqual(rc, 0)
        self.assertEqual([a["classIDs"] for a in sent], ["ucb_online/section-sketch-038"])
        self.assertEqual(state["ucb_ny"]["ids"], [])
        self.assertEqual(state["ucb_online"]["ids"], ["44239", "section-sketch-038"])
        self.assertEqual(set(lines()), {"ucb_ny", "ucb_online"})
        rc, sent, _ = self._main(scanned, lambda alerts: [])
        self.assertEqual((rc, sent, len(lines())), (0, [], 2))

    def test_non_ucb_failure_preserves_ids_and_only_retries_failed_school(self):
        from unittest.mock import Mock
        broken = Mock(side_effect=RuntimeError("down"))
        healthy = Mock(return_value=[{"id": "kept", "title": "Existing"}])
        registry = [{"id": "magnet", "fetch": broken}, {"id": "second_city", "fetch": healthy}]
        watcher.save_state({"magnet": {"ids": ["old"]}})
        with patch("sources.CLASS_SOURCES", registry):
            rc, sent, state = self._main({}, lambda alerts: [], argv=("--all-if-stale", "20"))
            self.assertEqual((rc, sent), (1, []))
            self.assertEqual(state["magnet"], {"ids": ["old"]})
            self.assertIn("magnet", state["_failed_other_scans"])
            self._main({}, lambda alerts: [], argv=("--all-if-stale", "20"))
            healthy.assert_called_once()
            broken.assert_called_once()
            state["_failed_other_scans"]["magnet"] = "2020-01-01T00:00:00+00:00"
            watcher.save_state(state)
            broken.side_effect = None
            broken.return_value = [{"id": "old", "title": "Existing"}, {"id": "new", "title": "Added"}]
            rc, sent, state = self._main({}, lambda alerts: [], argv=("--all-if-stale", "20"))
            self.assertEqual((rc, [a["classIDs"] for a in sent]), (0, ["new"]))
            self.assertNotIn("_failed_other_scans", state)
            healthy.assert_called_once()

    def test_marker_is_written_even_when_cloudkit_parks_the_alert(self):
        lines = self._marker()
        watcher.save_state({"ucb_ny": {"ids": ["1"]}})
        rc, _, state = self._main({"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2")])},
                                  lambda alerts: [dict(a, envs=["production"]) for a in alerts])
        self.assertEqual(rc, 1)
        self.assertEqual(len(state[watcher.PENDING_KEY]), 1)
        self.assertEqual(lines(), ["ucb_ny"], "the class feed refresh doesn't wait for push delivery")

    def test_old_bundled_pending_alert_retries_unchanged_without_a_marker(self):
        lines = self._marker()
        school = {"ids": ["42353", "42333"], "updated": "2026-10-01T00:00:00+00:00"}
        watcher.save_state({"ucb_ny": school, watcher.PENDING_KEY: [dict(_OLD_BUNDLED_ALERT)]})
        rc, sent, state = self._main({"ucb_ny": dict([_ucb("A", ["improv"], "42353"),
                                                      _ucb("B", ["improv"], "42333")])},
                                     lambda alerts: [])
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [_OLD_BUNDLED_ALERT])
        self.assertNotIn(watcher.PENDING_KEY, state)
        self.assertIsNone(lines(), "a retry is not a new detection")
        self.assertNotIn("new_at", state["ucb_ny"])

    def test_dry_run_never_writes_the_marker(self):
        lines = self._marker()
        watcher.save_state({"ucb_ny": {"ids": ["1"]}})
        rc, sent, _ = self._main({"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2")])},
                                 lambda alerts: [], argv=("--ucb", "--dry-run"))
        self.assertEqual((rc, sent), (0, []))
        self.assertIsNone(lines())

    def test_marker_write_failure_warns_and_keeps_the_exit_code(self):
        import os
        os.environ[watcher.NEW_CLASSES_FILE_ENV] = os.path.join(self.dir, "missing-dir", "new.txt")
        watcher.save_state({"ucb_ny": {"ids": ["1"]}})
        with self.assertLogs("ucb.watcher", level="WARNING") as logs:
            rc, _, state = self._main({"ucb_ny": dict([_ucb("A", ["improv"], "1"),
                                                       _ucb("B", ["improv"], "2")])}, lambda alerts: [])
        self.assertEqual(rc, 0)
        self.assertEqual(state["ucb_ny"]["ids"], ["1", "2"], "state was saved before the marker")
        self.assertTrue(any("could not append new-class schools ucb_ny" in line for line in logs.output))

    def test_no_marker_without_the_environment_variable(self):
        import os
        watcher.save_state({"ucb_ny": {"ids": ["1"]}})
        rc, sent, _ = self._main({"ucb_ny": dict([_ucb("A", ["improv"], "1"), _ucb("B", ["improv"], "2")])},
                                 lambda alerts: [])
        self.assertEqual((rc, len(sent)), (0, 1))
        self.assertEqual(sorted(os.listdir(self.dir)), ["state.json"])


class TestModeTests(unittest.TestCase):
    """--test never touches the production public DB unless --test-prod is passed."""

    def _envs(self, *argv):
        from unittest.mock import patch
        seen = []
        with patch.object(watcher, "ENVIRONMENTS", ["development", "production"]), \
             patch.object(watcher, "test_cloudkit", side_effect=lambda envs: seen.append(envs) or 0), \
             patch.object(watcher.sys, "argv", ["watcher.py", *argv]):
            self.assertEqual(watcher.main(), 0)
        return seen[0]

    def test_test_skips_production_by_default(self):
        self.assertEqual(self._envs("--test"), ["development"])

    def test_test_prod_opts_into_production(self):
        self.assertEqual(self._envs("--test", "--test-prod"), ["development", "production"])

    def test_no_environment_left_to_test_is_a_failure(self):
        # CLOUDKIT_ENVS=production alone + --test filters everything out; that
        # must not read as "auth OK".
        from unittest.mock import patch
        with patch.object(watcher, "KEY_ID", "key"), patch.object(watcher, "PRIVATE_KEY_PEM", "pem"):
            self.assertEqual(watcher.test_cloudkit([]), 1)

    def test_dry_run_refuses_a_writing_test_mode(self):
        from unittest.mock import patch
        with patch.object(watcher, "test_cloudkit") as probe, \
             patch.object(watcher.sys, "argv", ["watcher.py", "--test", "--dry-run"]):
            with self.assertRaises(SystemExit) as error:
                watcher.main()
        self.assertEqual(error.exception.code, 2)
        probe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
