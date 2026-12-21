"""Class-alert watcher: detects newly posted classes and writes CloudKit
records that fan out as push notifications (via each device's
CKQuerySubscriptions — see the app's ClassAlertsStore).

Run twice a day by .github/workflows/update.yml, in this order:

  --send-pending           first, settles what the last run left parked
  --ucb --all --park       scans, saves the state, and parks the new alerts in
                           it without sending
  (the feeds are built, committed once with that state, and waited for)
  --send-pending           sends them, so a tap finds the class in the feed

  --ucb    one public registration catalog, split by the section's location
           and classified using UCB's category and format filters.
  --all    every non-UCB class source; BCC is categorized like UCB (including
           exclusive core courses), other schools use category "all".

Without --park a scan sends its alerts at once, before saving its state.

Each newly detected class becomes ONE record (count 1): it lists every
category that class carries, so a device's single subscription (which matches
any of its picked categories) fires exactly once for it. The title is "New
class at <school>"; the body is the class's name, its instructor and its
category, one line each, every line cut with "…" rather than wrapped. classIDs carries the class's
id in the app's class feed (docs/classes.json: "ucb_ny/43407" for UCB, the
adapter's own id elsewhere) so a tap can open that listing, and url the
class's page on the school's site for a tap that arrives before the feed has
the class (written only when known; see send_alerts for environments whose
schema lacks the field). A school with
more than MAX_INDIVIDUAL_ALERTS new classes in one scan gets one summary
record instead (a new-term drop or an adapter re-id must not become dozens of
pushes).

State (known class ids per school) lives in state/class-watch.json on main,
committed with the feeds. Each school's entry is {"ids": [...], "updated": iso}
plus "new_at" (iso) once that school has had a detection: the time new classes
were last found there, which the feed publisher (publish_static.py) compares
with the class feed's scraped_at to refresh that source early; and "gone"
({id: iso}), the ids that left the listing in the last _GONE_DAYS days, so a
listing that drops out and returns is not alerted as new. When
WATCH_NEW_CLASSES_FILE is set, a run that
detected new classes also appends each such school id to that file after
saving state, so the workflow can dispatch a classes-only feed publish.
A school with NO prior state is baselined silently (no alert flood on the
first run). A scan that comes back EMPTY for a school that had classes is
treated as a failed scan (markup change, transient empty body): its state is
left alone and nothing is alerted, so the next good scan doesn't see every
class as new. Alerts are at-least-once: any that a CloudKit environment has
not accepted stay under `_pending_alerts` and are retried on the next run
(main() exits non-zero so the workflow's ::warning fires).

Sending the same alert twice is harmless. A record's name is computed from its classes, so
CloudKit refuses the second create ("CONFLICT") and pushes nothing, and that
refusal counts as accepted. The workflow relies on it: the state is committed
before the alerts go out, so the committed file still lists them, and the next
run's first --send-pending clears them. Detecting the same classes twice is
not harmless: another new class can turn them into a summary, and a start can
move, and either gives a new name and a second push. So the workflow sends
nothing when its commit failed; the next run finds those classes again.

CloudKit credentials come from the
environment; missing credentials leave alerts pending rather than consuming
them. Use --dry-run to preview a scan without sending or changing state.

CloudKit auth: server-to-server key (CloudKit Console) — ECDSA P-256 over
"<iso-date>:<sha256-b64 of body>:<subpath>" per Apple's spec.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

log = logging.getLogger("ucb.watcher")

STATE_PATH = os.environ.get("WATCH_STATE", "state/class-watch.json")
CONTAINER = os.environ.get("CLOUDKIT_CONTAINER", "iCloud.com.salimhafid.UCBShows")
KEY_ID = os.environ.get("CLOUDKIT_KEY_ID", "")
KEY_ID_PROD = os.environ.get("CLOUDKIT_KEY_ID_PROD", "")
PRIVATE_KEY_PEM = os.environ.get("CLOUDKIT_PRIVATE_KEY", "")
ENVIRONMENTS = [e.strip() for e in os.environ.get("CLOUDKIT_ENVS", "development,production").split(",")
                if e.strip()]
PENDING_KEY = "_pending_alerts"   # state slot for alerts CloudKit hasn't accepted yet
_PENDING_WARN_THRESHOLD = 50      # warn about backlog; never discard undelivered alerts
_MAX_CLOUDKIT_OPERATIONS = 200    # CloudKit Web Services limit per request
_MAX_SPLIT_REQUESTS = 100         # per environment and run, isolating records that sink a request
_GONE_DAYS = 60                   # a class back in the listing within this time is not new
MAX_INDIVIDUAL_ALERTS = 5         # more new classes than this at one school → one summary record
NEW_CLASSES_FILE_ENV = "WATCH_NEW_CLASSES_FILE"  # marker: schools with new classes this run
# Push body lines are cut to fit one line, never left to wrap. Widths are SF
# Pro (the iOS system font) at the notification body's 15 pt, measured with
# CoreText for ASCII 32-126; the iOS renderer comes out ~5% narrower. The
# budget is the narrowest body line observed on the smallest current phone
# (iPhone 12/13 mini, 360 pt: ~250-260 pt), less a margin. Larger Dynamic Type
# sizes can still wrap — the server can't know the reader's text size.
_BODY_LINE_BUDGET = 250.0
_ELLIPSIS_WIDTH = 11.84
_NON_ASCII_WIDTH = 17.0  # other scripts and symbols (Ж 15.1, Œ 16.8, ★ 15.0 measured)
_WIDE_WIDTH = 21.0       # East Asian wide/fullwidth and most emoji (🎃 21.0, 漢 14.9)
_GLYPH_WIDTHS = [float(w) for w in (
    "3.98,4.43,6.93,9.21,9.21,13.65,10.44,4.22,5.49,5.49,6.84,9.21,4.22,6.84,4.22,4.34,"
    "9.21,6.72,8.82,9.17,9.42,9.04,9.32,8.31,9.35,9.32,4.22,4.22,9.21,9.21,9.21,7.46,"
    "13.54,9.87,9.62,10.50,10.66,8.70,8.35,10.96,10.90,3.78,7.84,9.65,8.28,12.88,10.90,"
    "11.34,9.29,11.34,9.57,9.32,9.27,10.83,9.87,14.28,9.95,9.59,9.69,5.49,4.34,5.49,9.21,"
    "8.52,7.27,8.04,8.98,8.16,8.98,8.33,5.19,8.91,8.59,3.47,3.46,7.91,3.56,12.82,8.52,"
    "8.63,8.92,8.91,5.48,7.62,5.21,8.52,7.90,11.38,7.63,7.91,7.85,5.49,3.65,5.49,9.21"
).split(",")]
_EXTRA_WIDTHS = {"·": 4.22, "…": _ELLIPSIS_WIDTH, "’": 4.22, "‘": 4.22, "“": 6.93, "”": 6.93,
                 "–": 9.21, "—": 13.65}
_MAX_CLASS_IDS_CHARS = 900        # summary classIDs: whole ids only, comma-joined
# Category keys that describe a format or a missing tag rather than what the
# class teaches — never used as a class's type label.
_NON_TYPE_CATEGORIES = {"workshops", "intensives", "other"}


def _key_id(env: str) -> str:
    if env == "production" and KEY_ID_PROD:
        return KEY_ID_PROD
    return KEY_ID

DISPLAY = {
    "ucb_ny": "UCB New York", "ucb_la": "UCB Los Angeles", "ucb_online": "UCB Online",
    "brooklyn_cc": "Brooklyn Comedy Collective", "magnet": "Magnet Theater",
    "wgis_ny": "WGIS New York", "wgis_la": "WGIS Los Angeles",
    "annoyance": "The Annoyance", "io_chicago": "iO Theater",
    "second_city": "The Second City", "logan_square": "Logan Square Improv",
}

# Registration catalog tag → canonical category key. Order = priority: the first match is the
# record's primary `category`; every match lands in `categories`.
UCB_CATEGORY_TAGS = [
    ("improv-electives", "improv_electives"),
    ("improv", "improv"),
    ("sketch-electives", "sketch_electives"),
    ("sketch-and-character", "sketch_character"),
    ("musical-improv", "musical_improv"),
    ("stand-up", "standup"),
    ("clowning", "clowning"),
    ("acting", "acting"),
    ("writing-programs", "writing_programs"),
    ("featured-programs", "featured_programs"),
    ("workshop", "workshops"),
    ("intensive", "intensives"),
]

CATEGORY_LABEL = {
    "improv_core": "Improv Core", "sketch_core": "Sketch Core",
    "sketch": "Sketch",
    "improv": "Improv", "improv_electives": "Improv Electives",
    "sketch_character": "Sketch & Character", "sketch_electives": "Sketch Electives",
    "musical_improv": "Musical Improv", "standup": "Stand-Up",
    "clowning": "Clowning", "acting": "Acting",
    "writing_programs": "Writing Programs", "featured_programs": "Featured Programs",
    "workshops": "Workshops", "intensives": "Intensives", "other": "Other",
}

_UCB_SCHOOLS = {"ucb_ny", "ucb_la", "ucb_online"}
# Non-UCB schools --all-if-stale scans on every run, like UCB, instead of
# daily: WGIS's listing is one small static page per city.
_FAST_SCAN_HOURS = {"wgis_ny": 0, "wgis_la": 0}
# Adapter `level` values that are a page heading or a status, not a class type.
_GENERIC_LEVELS = {"currently running", "classes"}
_CORE_LEVELS = {
    "ucb": {"improv": {"101", "201", "301", "401"}, "sketch": {"101", "201", "301"}},
    "brooklyn_cc": {"improv": {"1", "2", "3", "4"}, "sketch": {"1", "2"}},
}
_COURSE_NUMBER_PREFIX = r"^(improv|sketch)(?:\s*:\s*|\s+)(?:level\s+)?([0-9]+)"
_COURSE_LEVEL = re.compile(_COURSE_NUMBER_PREFIX + r"\b", re.I)


def _course_heading(value: str) -> str:
    """Remove listing labels, not prose: BCC seasons and UCB's ONLINE prefix."""
    text = re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""
    text = re.sub(r"^(?:\[[^\]]*\]\s*)+", "", text)
    return re.sub(r"^ONLINE\s+", "", text, flags=re.I)


def _core_category(school: str, title: str, level: str = "") -> str | None:
    if school not in _UCB_SCHOOLS and school != "brooklyn_cc":
        return None
    family = "ucb" if school in _UCB_SCHOOLS else school
    allowed = _CORE_LEVELS.get(family)
    if allowed is None:
        return None
    heading = _course_heading(title)
    match = _COURSE_LEVEL.match(heading)
    if match is None:
        # A canonical course label can identify a renamed section, but cannot
        # turn an explicitly musical/advanced class into the ordinary core.
        if (re.match(r"^(?:musical|advanced)\b", heading, re.I)
                or re.match(_COURSE_NUMBER_PREFIX, heading, re.I)):
            return None
        canonical = re.sub(r"^\d+\.\s*", "", _course_heading(level))
        match = _COURSE_LEVEL.match(canonical)
    if match is None:
        return None
    discipline, number = match.group(1).lower(), match.group(2)
    # An explicit unsupported title level never falls back to a different
    # canonical level (Improv 999 with a stale Improv 101 label stays noncore).
    return f"{discipline}_core" if number in allowed[discipline] else None


def class_categories(school: str, title: str, tags=(), level: str = "") -> list[str]:
    """Alert categories, with numbered core courses in exclusive buckets.

    Core never also carries broad genre, Featured, workshop or intensive
    tags: a subscriber who chooses everything except core must not match it
    through another tag. Matching reads titles/canonical labels, never course
    descriptions or prerequisites. A numbered 'Improv 101 Drop-In' is core;
    an unnumbered drop-in keeps its ordinary categories.
    """
    core = _core_category(school, title, level)
    if core:
        return [core]
    if school in _UCB_SCHOOLS:
        return _categories(tags)
    if school == "brooklyn_cc":
        text = f"{title} {level}"
        matched = [key for key in ("improv", "sketch")
                   if re.search(rf"\b{key}\b", text, re.I)]
        return matched or ["other"]
    return ["all"]


def _categories(tags: list[str]) -> list[str]:
    """Every category a class carries, in priority order. A workshop tagged
    Featured Programs + Improv Electives + Sketch Electives is all three, and
    a device subscribed to any one of them should hear about it — picking only
    the first is how a Kevin McDonald workshop went out as `improv_electives`
    alone and reached nobody subscribed to Improv, Sketch, or Featured."""
    keys = [key for tag, key in UCB_CATEGORY_TAGS if tag in tags]
    return keys or ["other"]


def _category(tags: list[str]) -> str:
    """Primary category — the first match. Still written as the record's
    scalar `category` so builds subscribed on `category ==` keep matching."""
    return _categories(tags)[0]


def _ucb_class_type(canonical: str, tags, categories: list[str]) -> str:
    """The UCB class's type for the push body: the catalog's course group
    (the feed's `level`, numbering stripped the same way), plus the format
    when the name doesn't already say it. Without a canonical name, the label
    of the class's first subject category stands in; format-only or untagged
    classes get no type rather than a meaningless "Other"."""
    kind = re.sub(r"^\d+\.\s*", "", canonical)
    if not kind:
        subject = next((c for c in categories if c not in _NON_TYPE_CATEGORIES), None)
        kind = CATEGORY_LABEL.get(subject, "") if subject else ""
    if not kind:
        return ""
    named = kind.casefold()
    for word in ("workshop", "intensive"):
        if word in tags and word not in named:
            kind += f" {word}"
    return kind


# Optional lookups for just-posted, uncategorized sections run together, so
# a change to dozens of listings can't turn the watcher into a detail crawl.
_MAX_UCB_CATEGORY_LOOKUPS = 4


def scan_ucb(state: dict | None = None) -> dict[str, dict[str, dict]]:
    """Use the same registration rows, session IDs and links as the class feed."""
    from sources.ucb_classes import catalog, section_category_tags

    state = state or {}
    known = {cid for school, prior in state.items() if school in _UCB_SCHOOLS and isinstance(prior, dict)
             for cid in prior.get("ids") or []}
    lookups = []
    out = {school: {} for school in _UCB_SCHOOLS}
    for item, tags, missing_subjects in catalog():
        school, cid = item["id"].split("/", 1)
        categories = class_categories(school, item["title"], tags, item["level"])
        out[school][cid] = {
            "title": item["title"], "when": (item["start"] or "")[:10],
            "categories": categories, "feed_id": item["id"], "instructor": item["instructor"],
            "type": _ucb_class_type(item["level"], tags, categories), "url": item["url"],
        }
        if (missing_subjects and isinstance(state.get(school), dict) and cid not in known
                and categories[0] not in ("improv_core", "sketch_core") and len(lookups) < _MAX_UCB_CATEGORY_LOOKUPS):
            lookups.append((school, cid, item, tags))
    if lookups:
        with ThreadPoolExecutor(max_workers=len(lookups)) as pool:
            extra_tags = pool.map(section_category_tags, [item["url"] for _, _, item, _ in lookups])
            for (school, cid, item, tags), extra in zip(lookups, extra_tags):
                if extra:
                    categories = class_categories(school, item["title"], tags + extra, item["level"])
                    out[school][cid]["categories"] = categories
                    out[school][cid]["type"] = _ucb_class_type(item["level"], tags + extra, categories)
    return out


def scan_others(schools: set[str] | None = None) -> dict[str, dict[str, dict]]:
    """Every non-UCB class source → class metadata, with categories for BCC.
    The adapter's id is both the state key and the class feed id. Its `level`
    is the class type, except WGIS LA's "Currently Running" bucket, which is a
    status. A source that raises is skipped (state untouched → retried next
    run)."""
    from common import clean
    from sources import CLASS_SOURCES

    out: dict[str, dict[str, dict]] = {}
    for src in CLASS_SOURCES:
        if src["id"].startswith("ucb") or (schools is not None and src["id"] not in schools):
            continue
        try:
            items = src["fetch"]()
        except Exception as e:  # noqa: BLE001 — one bad source must not kill the run
            log.warning("%s failed: %r", src["id"], e)
            continue
        current = {}
        for c in items:
            if not c.get("id"):
                continue
            # clean() tolerates a non-string field, so one odd value can't
            # take down the whole non-UCB scan.
            level = clean(c.get("level"))
            meta = {"title": c.get("title") or "", "when": (c.get("start") or "")[:10],
                    "feed_id": str(c["id"]), "instructor": clean(c.get("instructor")),
                    "type": "" if level.casefold() in _GENERIC_LEVELS else level,
                    "url": clean(c.get("url"))}
            if src["id"] == "brooklyn_cc":
                meta["categories"] = class_categories(src["id"], meta["title"], level=level)
            current[str(c["id"])] = meta
        out[src["id"]] = current
    return out


def due_other_schools(state: dict, hours: float | None) -> set[str]:
    """Use each school's last successful scan. Retry failed schools hourly
    so one unavailable source doesn't force a full crawl on every run."""
    from aggregation import parse_dt
    from sources import CLASS_SOURCES

    now = datetime.now(timezone.utc)
    failures = state.get("_failed_other_scans") or {}
    due = set()
    for source in CLASS_SOURCES:
        school = source["id"]
        if school in _UCB_SCHOOLS:
            continue
        entry = state.get(school)
        updated = parse_dt(entry.get("updated")) if isinstance(entry, dict) else None
        failed = parse_dt(failures.get(school)) if isinstance(failures, dict) else None
        if hours is not None:
            interval = min(hours, _FAST_SCAN_HOURS.get(school, hours))
            if updated and (now - updated).total_seconds() < interval * 3600:
                continue
            if failed and (now - failed).total_seconds() < min(1, interval) * 3600:
                continue
        due.add(school)
    return due


def load_state() -> dict:
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    """Replace the state file in one step: load_state reads a half-written
    one as empty, which would re-baseline every school and drop the parked
    alerts."""
    os.makedirs(os.path.dirname(STATE_PATH) or ".", exist_ok=True)
    tmp = f"{STATE_PATH}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=1, sort_keys=True)
        os.replace(tmp, STATE_PATH)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _recently_gone(prior: dict, now: datetime) -> dict[str, str]:
    """The school's `gone` ids that still count as known."""
    from aggregation import parse_dt

    gone = prior.get("gone")
    cutoff = now - timedelta(days=_GONE_DAYS)
    return {cid: stamp for cid, stamp in (gone.items() if isinstance(gone, dict) else ())
            if (parse_dt(stamp) or cutoff) > cutoff}


def _move_ucb_sections(scanned: dict, state: dict) -> set[str]:
    """A UCB section keeps its identity when the catalog corrects its campus.

    Move known IDs before computing additions. An old state entry whose only
    class moved may then legitimately be empty. A section first published at
    two locations together is still new at each.
    """
    changed = set()
    for previous_school in _UCB_SCHOOLS.intersection(scanned):
        prior = state.get(previous_school)
        if not isinstance(prior, dict):
            continue
        removed = set(prior.get("ids") or []) - scanned[previous_school].keys()
        for school in _UCB_SCHOOLS.intersection(scanned) - {previous_school}:
            transferred = removed.intersection(scanned[school])
            if not transferred:
                continue
            if isinstance(state.get(school), dict):
                state[school]["ids"] = sorted(set(state[school].get("ids") or []).union(transferred))
            prior["ids"] = sorted(set(prior["ids"]) - transferred)
            changed.update((previous_school, school))
    return changed


def diff_and_alert(scanned: dict[str, dict[str, dict]], state: dict, per_category: bool) -> list[dict]:
    """Update state and return alert payloads for genuinely new classes: one
    record per new class, or one summary record for a school with more than
    MAX_INDIVIDUAL_ALERTS of them. UCB (per_category) and BCC records carry
    each class's own categories; other schools use "all".

    A school with new classes gets `new_at` = now in its state entry; a school
    without keeps its earlier `new_at`. Baselines never set it, and the
    empty-scan guard leaves the whole entry untouched. Ids that leave the
    listing stay known for _GONE_DAYS under `gone`."""
    alerts: list[dict] = []
    clock = datetime.now(timezone.utc)
    now = clock.isoformat()
    relocated = _move_ucb_sections(scanned, state) if per_category else set()
    for school, current in scanned.items():
        prior = state.get(school)
        if prior is not None and not isinstance(prior, dict):
            log.warning("%s: corrupt state entry %r — re-baselining", school, prior)
            prior = None
        if not current and prior and prior.get("ids"):
            # An empty scan of a school that had classes is a failed scan, not
            # a school with no classes: keep the prior ids so the next good
            # scan doesn't alert on every one of them.
            log.warning("%s: scan returned no classes (had %d); keeping prior state, no alerts",
                        school, len(prior["ids"]))
            continue
        state[school] = {"ids": sorted(current.keys()), "updated": now}
        if prior is None:
            log.info("%s: baselined %d classes (no alerts on first sight)", school, len(current))
            continue
        if prior.get("new_at"):
            # Carried until the next detection: the feed publisher compares it
            # with the class feed's scraped_at, so dropping it would hide a
            # detection the feed has not caught up with yet.
            state[school]["new_at"] = prior["new_at"]
        listed = set(prior.get("ids") or [])
        recent = _recently_gone(prior, clock)
        known = listed.union(recent)
        gone = {cid: recent.get(cid, now) for cid in sorted(known - current.keys())}
        if gone:
            state[school]["gone"] = gone
        categorized = per_category or school == "brooklyn_cc"
        new = [meta | {"id": cid,
                       "categories": (meta.get("categories") or ["other"]) if categorized else ["all"]}
               for cid, meta in current.items() if cid not in known]
        if not new:
            continue
        state[school]["new_at"] = now
        for item in new:
            log.info("detected school=%s class_id=%s start=%s title=%r",
                     school, item["id"], item.get("when", ""), item["title"])
        if len(new) > MAX_INDIVIDUAL_ALERTS:
            # Per-class records are right for the usual one or two postings,
            # but a new-term drop or an adapter re-id (every class appearing
            # under a new id) would otherwise turn into dozens of pushes.
            log.warning("%s: %d new classes exceed %d; sending one summary record instead of one per class",
                        school, len(new), MAX_INDIVIDUAL_ALERTS)
            alerts.append(compose_summary(school, new))
        else:
            alerts.extend(compose(school, item) for item in new)
    for school in relocated:
        state[school]["new_at"] = now
    return alerts


INSTRUCTOR_PREFIX = "instructor:"
_NAME_SPLIT = re.compile(r"\s*(?:,|&|/|\+|\band\b|\bwith\b)\s*", re.I)
_NO_INSTRUCTOR = {"teacher tbd", "tbd", "tba", "staff", "instructor tbd", "instructor tba",
                  "instructor to be announced", "to be announced", "various", "ucbclasses"}
_MAX_NAME_WORDS = 5
_MAX_INSTRUCTOR_TOKENS = 150


def name_key(text) -> str:
    """A name as the app and the watcher both spell it for matching: lower
    case, accents removed, anything but a-z and 0-9 turned into single spaces
    ("Søren O'Neill-Peña" -> "s ren o neill pena"). The app's
    ClassAlertPreferences.instructorKey must produce the same string."""
    if not isinstance(text, str):
        return ""
    folded = "".join(ch for ch in unicodedata.normalize("NFKD", text.lower())
                     if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", folded).strip()


def instructor_tokens(instructor) -> list[str]:
    """What an instructor alert can match, as entries for the record's
    `categories` list: each teacher's full name and every run of whole words
    in it ("instructor:will hines", "instructor:will", "instructor:hines").
    A device watching "Hines" subscribes to `ANY categories IN
    ["instructor:hines"]`, the query shape its school subscriptions already
    use, so no new CloudKit field or subscription type is needed. Placeholder
    names ("Teacher TBD") yield nothing."""
    tokens: list[str] = []
    for name in _NAME_SPLIT.split(instructor if isinstance(instructor, str) else ""):
        key = name_key(name)
        if not key or key in _NO_INSTRUCTOR:
            continue
        words = key.split()[:_MAX_NAME_WORDS]
        for size in range(len(words), 0, -1):
            for start in range(len(words) - size + 1):
                tokens.append(INSTRUCTOR_PREFIX + " ".join(words[start:start + size]))
    return list(dict.fromkeys(tokens))


def _record_name(school: str, classes: list[str]) -> str:
    """A CloudKit record name that is the same whenever the same classes are
    alerted, so a repeated create is refused instead of pushed again."""
    key = json.dumps([school, sorted(classes)])
    return "alert-" + hashlib.sha256(key.encode()).hexdigest()[:32]


def _name_part(item: dict) -> str:
    """One class in a record name. Its start is part of it because schools
    reuse ids: next term's section under an old id is a new class, and the
    old record would otherwise silence it."""
    return f"{item.get('feed_id') or item['id']}@{item.get('when') or ''}"


def compose(school: str, item: dict) -> dict:
    """One class's alert payload (count 1). `categories` is every category
    the class carries, so one subscription matching any picked category fires
    once; `category` (its first entry) is the primary, kept for older
    subscribers. classIDs is the class's feed id so the app can open it; url
    is its listing on the school's site, for a tap that arrives before the
    class is in the app's feed ("" when unknown)."""
    name = DISPLAY.get(school, school)
    # Subject categories first (`category` stays the primary one), then the
    # instructor entries that name-based alerts match.
    categories = item["categories"] + instructor_tokens(item.get("instructor"))
    return {
        "school": school, "category": categories[0], "categories": categories,
        "count": 1, "pushTitle": f"New class at {name}", "pushBody": _class_body(item),
        "classIDs": item.get("feed_id") or item["id"],
        "url": item.get("url") or "", "recordName": _record_name(school, [_name_part(item)]),
    }


def compose_summary(school: str, items: list[dict]) -> dict:
    """One record standing in for a flood of new classes at one school. Its
    categories are the union of the classes' (first-seen order) so every
    subscriber who would have heard about any one of them hears this once.
    It has no single listing, so its url is empty."""
    name = DISPLAY.get(school, school)
    categories = list(dict.fromkeys(c for i in items for c in i["categories"]))
    # Someone watching an instructor hears the summary too. Bounded, so a
    # whole term's drop can't grow the record without limit.
    teachers = list(dict.fromkeys(t for i in items for t in instructor_tokens(i.get("instructor"))))
    categories += teachers[:_MAX_INSTRUCTOR_TOKENS]
    return {
        "school": school, "category": categories[0], "categories": categories,
        "count": len(items), "pushTitle": f"{len(items)} new classes at {name}",
        "pushBody": _list_body([i["title"] for i in items]),
        "classIDs": _join_ids([i.get("feed_id") or i["id"] for i in items]),
        "url": "", "recordName": _record_name(school, [_name_part(i) for i in items]),
    }


def _join_ids(ids: list[str], limit: int = _MAX_CLASS_IDS_CHARS) -> str:
    """Comma-join whole ids up to `limit` characters. A cut-off id would
    point the app at a class that doesn't exist, so the list stops before the
    first id that doesn't fit."""
    joined = ""
    for cid in ids:
        candidate = f"{joined},{cid}" if joined else cid
        if len(candidate) > limit:
            break
        joined = candidate
    return joined


def _line_width(text: str) -> float:
    """Approximate rendered width of `text` in the push body font (see
    _GLYPH_WIDTHS). Accented Latin letters measure as their base letter."""
    total = 0.0
    for ch in text:
        code = ord(ch)
        if 32 <= code <= 126:
            total += _GLYPH_WIDTHS[code - 32]
        elif ch in _EXTRA_WIDTHS:
            total += _EXTRA_WIDTHS[ch]
        elif unicodedata.east_asian_width(ch) in ("W", "F"):
            total += _WIDE_WIDTH
        else:
            base = unicodedata.normalize("NFKD", ch)[:1]
            total += (_GLYPH_WIDTHS[ord(base) - 32] if base and 32 <= ord(base) <= 126
                      else _NON_ASCII_WIDTH)
    return total


def _fit_line(text: str, budget: float = _BODY_LINE_BUDGET) -> str:
    """One body line, cut with "…" where it would wrap. Whitespace (a newline
    inside a source title included) collapses first, so a value can never
    spill onto a second line on its own."""
    text = " ".join(text.split())
    if _line_width(text) <= budget:
        return text
    room = budget - _ELLIPSIS_WIDTH
    cut, used = 0, 0.0
    for i, ch in enumerate(text):
        used += _line_width(ch)
        if used > room:
            break
        cut = i + 1
    return text[:cut].rstrip() + "…"


def _class_body(item: dict) -> str:
    """The class's name, its instructor, then its category — one line each,
    every line cut to fit rather than wrapped, missing ones left out. The
    title is "New class at <school>". A collapsed banner shows two body lines
    (name and instructor); the Lock Screen and Notification Center show all
    three. The category is dropped when it only repeats the class name."""
    title = item.get("title") or ""
    kind = item.get("type") or ""
    same = " ".join(kind.split()).casefold() == " ".join(title.split()).casefold()
    lines = [title, item.get("instructor") or "", "" if same else kind]
    return "\n".join(_fit_line(line) for line in lines if line.strip())


def _list_body(titles: list[str]) -> str:
    """A summary record's body: the first three class names, one fitted line
    each, then "and N more"."""
    named = [t for t in titles if t.strip()]
    shown = [_fit_line(t) for t in named[:3]]
    more = len(titles) - len(shown)
    if more > 0:
        shown.append(f"and {more} more")
    return "\n".join(shown)


# ---------- CloudKit server-to-server ----------

def _sign(subpath: str, body: bytes, env: str) -> dict[str, str]:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils

    date = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    body_hash = base64.b64encode(hashlib.sha256(body).digest()).decode()
    message = f"{date}:{body_hash}:{subpath}".encode()
    key = serialization.load_pem_private_key(PRIVATE_KEY_PEM.encode(), password=None)
    der_sig = key.sign(message, ec.ECDSA(hashes.SHA256()))
    signature = base64.b64encode(der_sig).decode()
    return {
        "X-Apple-CloudKit-Request-KeyID": _key_id(env),
        "X-Apple-CloudKit-Request-ISO8601Date": date,
        "X-Apple-CloudKit-Request-SignatureV1": signature,
        "Content-Type": "application/json",
    }


# The answer to creating a record that already exists: "CONFLICT" ("record to
# insert already exists") in practice, "EXISTS" in Apple's documentation.
_ALREADY_EXISTS = {"CONFLICT", "EXISTS"}


def _alert_name(alert: dict) -> str:
    """The alert's record name; one parked before names were stored gets the
    same name on every retry from its own class ids."""
    return alert.get("recordName") or _record_name(alert["school"], str(alert.get("classIDs") or "").split(","))


def _write_batch(env: str, targets: list[tuple[int, dict]],
                 with_url: bool = True) -> tuple[list[tuple[int, dict]], list[tuple[int, dict]], bool]:
    """Write one request's worth of (alert index, alert) targets to `env`.
    Returns (failed, resend, sunk): the targets CloudKit did not acknowledge,
    the ones to write again without their `url` field, and whether the request
    was refused whole over its content (HTTP 400 or 413), which one bad record
    is enough to cause. A record that already exists is one of ours that an
    earlier send delivered, so it counts as accepted. `resend` are targets the
    environment definitely did not store while a url was in play — a
    per-record server error on a record carrying one, or an HTTP 4xx for a
    request carrying any (nothing in it was written). A network error,
    timeout or HTTP 5xx is never resent at once: the write may have landed,
    and the next run settles it."""
    subpath = f"/database/1/{CONTAINER}/{env}/public/records/modify"
    names = [_alert_name(a) for _, a in targets]    # distinct: see send_alerts
    operations = [{
        "operationType": "create",
        "record": {
            "recordType": "ClassAlert",
            "recordName": name,
            "fields": {
                "school": {"value": a["school"], "type": "STRING"},
                "category": {"value": a["category"], "type": "STRING"},
                "categories": {"value": a["categories"], "type": "STRING_LIST"},
                "count": {"value": a["count"], "type": "INT64"},
                "pushTitle": {"value": a["pushTitle"], "type": "STRING"},
                "pushBody": {"value": a["pushBody"], "type": "STRING"},
                "classIDs": {"value": a["classIDs"], "type": "STRING"},
                # Only when known: production rejects a field its schema lacks.
                **({"url": {"value": a["url"], "type": "STRING"}}
                   if with_url and a.get("url") else {}),
            },
        },
    } for name, (i, a) in zip(names, targets)]
    body = json.dumps({"operations": operations}).encode()
    failed: list[tuple[int, dict]] = []
    resend: list[tuple[int, dict]] = []
    sunk = False
    try:
        # _sign is inside the try: a malformed key must not raise out of
        # main() before the remaining environments (and state) are handled.
        req = urllib.request.Request(
            "https://api.apple-cloudkit.com" + subpath, data=body,
            headers=_sign(subpath, body, env), method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.load(resp)
        records = result.get("records") if isinstance(result, dict) else None
        if not isinstance(records, list):
            raise ValueError("CloudKit response has no records acknowledgement list")
        # A 200 response is not an acknowledgement of every write. Match
        # each requested name exactly once; omitted, malformed, duplicate,
        # or failed entries remain pending instead of silently losing them.
        for name, (i, a) in zip(names, targets):
            matches = [r for r in records if isinstance(r, dict) and r.get("recordName") == name]
            if len(matches) == 1 and matches[0].get("serverErrorCode") in _ALREADY_EXISTS:
                log.info("%s: %s school=%s was already delivered", env, name, a["school"])
                continue
            if len(matches) != 1 or matches[0].get("serverErrorCode"):
                reason = (matches[0].get("serverErrorCode") if len(matches) == 1
                          else "missing or duplicate record acknowledgement")
                log.warning("%s: record %s not accepted: %s", env, name, reason)
                failed.append((i, a))
                if with_url and a.get("url") and len(matches) == 1:
                    resend.append((i, a))
                continue
            log.info("%s: accepted %s school=%s categories=%s", env, name,
                     a["school"], "+".join(a["categories"]))
        log.info("%s: wrote %d alert record(s), %d unacknowledged or failed", env,
                 len(targets) - len(failed), len(failed))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        log.error("%s: CloudKit HTTP %d: %s", env, e.code, body[:500])
        failed = list(targets)
        sunk = e.code in (400, 413)
        if with_url and 400 <= e.code < 500 and any(a.get("url") for _, a in targets):
            resend = list(targets)
    except Exception as e:  # noqa: BLE001
        log.error("%s: CloudKit write failed: %r", env, e)
        failed = list(targets)
    return failed, resend, sunk


def _deliver(env: str, targets: list[tuple[int, dict]], splits: list[int]) -> tuple[list[tuple[int, dict]], int]:
    """Write `targets` to `env`, again without `url` where that was refused,
    and in halves while a request is refused whole, until the record at fault
    is alone. Nothing in a refused request was stored, so no half can push
    twice. `splits` holds the extra requests still allowed. Returns (failed,
    how many were accepted only without their url)."""
    failed, resend, sunk = _write_batch(env, targets)
    without_url = 0
    if resend:
        log.info("%s: writing %d rejected record(s) again without the url field", env, len(resend))
        resent = {i for i, _ in resend}
        still_failed, _, sunk = _write_batch(env, resend, with_url=False)
        without_url = sum(1 for _, a in resend if a.get("url")) \
            - sum(1 for _, a in still_failed if a.get("url"))
        failed = [t for t in failed if t[0] not in resent] + still_failed
        targets = resend
    if not sunk:
        return failed, without_url
    if len(targets) == 1:
        (_, alert), = targets
        log.warning("%s: CloudKit refuses the alert for school=%s %r on its own; it stays parked",
                    env, alert["school"], alert["pushBody"])
        return failed, without_url
    if splits[0] < 4:
        log.warning("%s: too many refused requests; %d alert(s) stay parked", env, len(targets))
        return failed, without_url
    splits[0] -= 4    # each half is at most two requests
    sunk_ids = {i for i, _ in targets}
    failed = [t for t in failed if t[0] not in sunk_ids]
    middle = len(targets) // 2
    for half in (targets[:middle], targets[middle:]):
        half_failed, half_without_url = _deliver(env, half, splits)
        failed += half_failed
        without_url += half_without_url
    return failed, without_url


def _distinct(alerts: list[dict]) -> list[dict]:
    """The alerts with repeats of one record merged: names must be unique in
    a request. A merged alert is owed to every environment either was."""
    by_name: dict[str, dict] = {}
    for alert in alerts:
        kept = by_name.setdefault(_alert_name(alert), alert)
        if kept is not alert:
            merged = dict(kept)
            merged.pop("envs", None)    # no `envs` means every environment
            if kept.get("envs") and alert.get("envs"):
                merged["envs"] = list(dict.fromkeys(kept["envs"] + alert["envs"]))
            by_name[_alert_name(alert)] = merged
    return list(by_name.values())


def send_alerts(alerts: list[dict]) -> list[dict]:
    """Write one ClassAlert record per alert to every environment. Returns the
    alerts that some environment did NOT accept (HTTP/auth/network failure or
    a per-record server error), each tagged with `envs` = the environments
    still owed, so the caller can park them for a retry. An alert carrying
    `envs` from an earlier retry only goes to those environments.

    A record's `url` field is new: an environment whose schema doesn't have
    it yet (production, until it is deployed in CloudKit Console) rejects the
    record. Records rejected that way are written again at once without the
    url, so no alert waits on the schema."""
    if not alerts:
        log.info("nothing new")
        return []
    environments = list(dict.fromkeys(ENVIRONMENTS))
    if not environments:
        log.error("no CloudKit environments configured; keeping %d alert(s) pending", len(alerts))
        return alerts

    alerts = _distinct(alerts)
    unsent: dict[int, list[str]] = {}   # alert index → environments still owed
    for i, a in enumerate(alerts):
        # Temporarily narrowing CLOUDKIT_ENVS must not erase an earlier
        # obligation. Those environments have not acknowledged anything and
        # remain pending until a later run enables them again.
        deferred = list(dict.fromkeys(env for env in (a.get("envs") or []) if env not in environments))
        if deferred:
            unsent[i] = deferred
            log.warning("keeping alert pending for unconfigured environment(s): %s", ",".join(deferred))
    for env in environments:
        env_targets = [(i, a) for i, a in enumerate(alerts) if env in (a.get("envs") or environments)]
        if not env_targets:
            continue
        if not _key_id(env) or not PRIVATE_KEY_PEM:
            log.error("%s: CloudKit credentials missing; keeping %d alert(s) pending", env, len(env_targets))
            for i, _ in env_targets:
                unsent.setdefault(i, []).append(env)
            continue
        without_url = 0
        splits = [_MAX_SPLIT_REQUESTS]
        # A long outage can leave more alerts than CloudKit accepts in one
        # request. Drain bounded batches, preserving failures per environment
        # without blocking the later batches (including newly found classes).
        for start in range(0, len(env_targets), _MAX_CLOUDKIT_OPERATIONS):
            failed, bare = _deliver(env, env_targets[start:start + _MAX_CLOUDKIT_OPERATIONS], splits)
            without_url += bare
            for i, _ in failed:
                unsent.setdefault(i, []).append(env)
        if without_url:
            log.warning("%s: %d alert record(s) were only accepted without their \"url\" field; deploy the "
                        "ClassAlert \"url\" (String) field to this environment's schema in CloudKit Console",
                        env, without_url)
    return [dict(alerts[i], envs=envs) for i, envs in sorted(unsent.items())]


def pending_alerts(state: dict) -> list[dict]:
    """Pop the alerts parked by an earlier run (tolerating a hand-edited
    or missing slot)."""
    parked = state.pop(PENDING_KEY, None)
    if not isinstance(parked, list):
        return []
    return [a for a in parked if isinstance(a, dict) and a.get("school") and a.get("category")]


def test_cloudkit(environments: list[str]) -> int:
    """Send a single test record to verify CloudKit auth, then delete it.
    The record carries a `url`; an environment that rejects it but accepts
    the same record without is reported as "schema not deployed" and passes."""
    if not environments:
        log.error("no CloudKit environment to test (CLOUDKIT_ENVS=%r; pass --test-prod for production)",
                  ",".join(ENVIRONMENTS))
        return 1
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import hashes, serialization

    if not KEY_ID or not PRIVATE_KEY_PEM:
        log.error("CLOUDKIT_KEY_ID and CLOUDKIT_PRIVATE_KEY must be set")
        return 1

    try:
        key = serialization.load_pem_private_key(PRIVATE_KEY_PEM.encode(), password=None)
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            log.error("Key is not EC: %s", type(key).__name__)
            return 1
        log.info("Key loaded: EC %s, Key ID: %s...%s",
                 key.curve.name, KEY_ID[:8], KEY_ID[-4:])
    except Exception as e:
        log.error("Failed to load PEM: %r", e)
        return 1

    ok = True
    for env in environments:
        record_name = f"test-{env}-{uuid.uuid4().hex[:8]}"
        w_subpath = f"/database/1/{CONTAINER}/{env}/public/records/modify"
        fields = {
            "school": {"value": "__test__", "type": "STRING"},
            "category": {"value": "test", "type": "STRING"},
            "categories": {"value": ["test"], "type": "STRING_LIST"},
            "count": {"value": 0, "type": "INT64"},
            "pushTitle": {"value": "CloudKit auth test", "type": "STRING"},
            "pushBody": {"value": "This record can be deleted.", "type": "STRING"},
            "classIDs": {"value": "", "type": "STRING"},
            "url": {"value": "https://example.com/class", "type": "STRING"},
        }
        # First with the url field (development learns it on first write). If
        # that is rejected, once more without it: a schema that lacks the
        # field is reported as such, not as broken auth.
        for with_url in (True, False):
            if not with_url:
                del fields["url"]
            w_payload = json.dumps({"operations": [{
                "operationType": "create",
                "record": {"recordType": "ClassAlert", "recordName": record_name, "fields": fields},
            }]}).encode()
            w_req = urllib.request.Request(
                "https://api.apple-cloudkit.com" + w_subpath, data=w_payload,
                headers=_sign(w_subpath, w_payload, env), method="POST")
            rejected = False   # definitely not written, so trying without url is safe
            try:
                with urllib.request.urlopen(w_req, timeout=30) as resp:
                    result = json.load(resp)
                records = result.get("records", [])
                errors = [r for r in records if r.get("serverErrorCode")]
                if errors:
                    rejected = True
                    if not with_url:
                        log.error("%s: write error: %s", env, errors[0])
                        ok = False
                    else:
                        log.warning("%s: write with the url field rejected: %s", env, errors[0])
                else:
                    if with_url:
                        log.info("%s: write OK (url field accepted) — cleaning up %s", env, record_name)
                    else:
                        log.warning("%s: auth and write OK, but only WITHOUT the \"url\" field: deploy the "
                                    "ClassAlert \"url\" (String) field to this environment's schema in "
                                    "CloudKit Console — cleaning up %s", env, record_name)
                    _delete_record(env, record_name)
            except urllib.error.HTTPError as e:
                body_text = e.read().decode("utf-8", errors="replace")
                rejected = 400 <= e.code < 500
                if with_url and rejected:
                    log.warning("%s: write with the url field rejected: HTTP %d: %s", env, e.code, body_text[:500])
                else:
                    log.error("%s: write HTTP %d: %s", env, e.code, body_text[:500])
                    ok = False
            except Exception as e:  # noqa: BLE001
                log.error("%s: write failed: %r", env, e)
                ok = False
            if not rejected:
                break
    return 0 if ok else 1


def _delete_record(env: str, record_name: str) -> None:
    subpath = f"/database/1/{CONTAINER}/{env}/public/records/modify"
    body = json.dumps({"operations": [{
        "operationType": "delete",
        "record": {"recordType": "ClassAlert", "recordName": record_name},
    }]}).encode()
    req = urllib.request.Request(
        "https://api.apple-cloudkit.com" + subpath, data=body,
        headers=_sign(subpath, body, env), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15):
            log.info("%s: cleaned up test record", env)
    except Exception:  # noqa: BLE001
        log.warning("%s: could not delete test record %s", env, record_name)


def mark_new_classes(schools: list[str]) -> None:
    """Append each school that had newly detected classes this run to the
    WATCH_NEW_CLASSES_FILE marker, one id per line, so the workflow can
    publish the class feed now instead of on its daily cadence (the push
    otherwise names a class the Classes tab doesn't show yet). Called after
    save_state, whether or not CloudKit accepted the alerts: the feed refresh
    is independent of push delivery. Pending-alert retries are not passed in,
    so they never trigger a publish. A marker failure costs only the early
    refresh — the next publish still sees `new_at` — so it warns and never
    fails the run."""
    path = os.environ.get(NEW_CLASSES_FILE_ENV)
    if not path or not schools:
        return
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.writelines(f"{school}\n" for school in schools)
    except OSError as e:
        log.warning("could not append new-class schools %s to %s: %r", ",".join(schools), path, e)
        return
    log.info("marked new classes for feed refresh: %s", ",".join(schools))


def _park(state: dict, alerts: list[dict]) -> None:
    """Leave `alerts` in the state for a later --send-pending."""
    if not alerts:
        return
    state[PENDING_KEY] = alerts
    if len(alerts) > _PENDING_WARN_THRESHOLD:
        log.warning("alert backlog exceeds %d; retaining all %d undelivered alert(s)",
                    _PENDING_WARN_THRESHOLD, len(alerts))


def send_pending() -> int:
    """Send the parked alerts, without scanning, and keep parked only what
    some environment did not accept."""
    state = load_state()
    alerts = pending_alerts(state)
    if not alerts:
        log.info("no parked alerts")
        return 0
    unsent = send_alerts(alerts)
    _park(state, unsent)
    save_state(state)
    if unsent:
        log.error("%d alert(s) not accepted by CloudKit; parked for retry", len(unsent))
    return 1 if unsent else 0


def _long_empty(school: str, state: dict) -> bool:
    """Whether an empty listing at `school` has gone on long enough to be real
    (small schools only, see aggregation.empty_is_real). Its ids are kept
    either way, so a listing that recovers does not alert on every class."""
    from aggregation import empty_is_real, parse_dt
    from sources import CLASS_SOURCES

    entry = state.get(school)
    last_good = parse_dt(entry.get("updated")) if isinstance(entry, dict) else None
    return any(src["id"] == school and empty_is_real(src, last_good, datetime.now(timezone.utc))
               for src in CLASS_SOURCES)


def main() -> int:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    ap = argparse.ArgumentParser()
    ap.add_argument("--ucb", action="store_true", help="scan the UCB registration catalog (NY/LA/Online)")
    ap.add_argument("--all", action="store_true", help="scan every non-UCB class source")
    ap.add_argument("--all-if-stale", type=float, metavar="HOURS",
                    help="scan the non-UCB sources only if their state is older than HOURS")
    ap.add_argument("--park", action="store_true",
                    help="with a scan: keep new alerts in the state file for --send-pending instead of sending")
    ap.add_argument("--send-pending", action="store_true",
                    help="send the alerts parked in the state file, without scanning")
    ap.add_argument("--dry-run", action="store_true",
                    help="preview alerts without CloudKit writes or state changes")
    ap.add_argument("--test", action="store_true",
                    help="send a test record to verify CloudKit auth (development only)")
    ap.add_argument("--test-prod", action="store_true",
                    help="with --test: also write (and delete) the test record in production")
    args = ap.parse_args()

    if args.dry_run and args.test:
        ap.error("--dry-run cannot be combined with --test (which writes a probe record)")
    if args.test:
        # Production is a real public DB with subscribers; a failed delete
        # would leave a __test__ record there, so it is opt-in.
        envs = ENVIRONMENTS if args.test_prod else [e for e in ENVIRONMENTS if e != "production"]
        return test_cloudkit(envs)

    if args.send_pending:
        if args.ucb or args.all or args.all_if_stale is not None or args.park or args.dry_run:
            ap.error("--send-pending cannot be combined with a scan, --park or --dry-run")
        return send_pending()

    if not (args.ucb or args.all or args.all_if_stale is not None):
        ap.error("pass --ucb, --all, and/or --all-if-stale")

    state = load_state()
    before = {school: entry.get("new_at") for school, entry in state.items() if isinstance(entry, dict)}
    alerts: list[dict] = pending_alerts(state)
    if alerts:
        log.info("%d alert(s) left pending by an earlier run", len(alerts))
    fresh: list[dict] = []   # this run's detections only, never retried ones
    scan_failed = False
    if args.ucb:
        try:
            scanned = scan_ucb(state)
        except Exception as e:  # noqa: BLE001 — still deliver previously parked alerts
            log.error("UCB scan failed; keeping prior school state: %r", e)
            scan_failed = True
        else:
            fresh += diff_and_alert(scanned, state, per_category=True)
    if args.all or args.all_if_stale is not None:
        due = due_other_schools(state, None if args.all else args.all_if_stale)
        if due:
            scanned = scan_others(due)
            retries = state.get("_failed_other_scans", {})
            retries = dict(retries) if isinstance(retries, dict) else {}
            for school in due:
                prior = state.get(school)
                if school not in scanned or (not scanned[school] and isinstance(prior, dict) and prior.get("ids")
                                             and not _long_empty(school, state)):
                    retries[school] = datetime.now(timezone.utc).isoformat()
                    scan_failed = True
                else:
                    retries.pop(school, None)
            if retries:
                state["_failed_other_scans"] = retries
            else:
                state.pop("_failed_other_scans", None)
            fresh += diff_and_alert(scanned, state, per_category=False)
    alerts += fresh
    if args.dry_run:
        log.info("DRY RUN: %d alert(s); no CloudKit writes or state changes", len(alerts))
        for a in alerts:
            log.info("  [%s/%s] %s — %s", a["school"], "+".join(a["categories"]),
                     a["pushTitle"], a["pushBody"])
        return 1 if scan_failed else 0
    # Once the ids are recorded as known they are never re-alerted, so
    # whatever has not been sent is parked in the same state file and retried
    # next run (at-least-once).
    unsent = []
    if args.park:
        log.info("parking %d alert(s) for --send-pending", len(alerts))
        _park(state, alerts)
    else:
        unsent = send_alerts(alerts)
        _park(state, unsent)
        if unsent:
            log.error("%d alert(s) not accepted by CloudKit; parked for retry", len(unsent))
    save_state(state)
    # Preserve detection order for regular postings and include both campuses
    # when only the location changed. Retried push records have no new stamp.
    changes = [a["school"] for a in fresh]
    changes.extend(school for school, entry in state.items() if isinstance(entry, dict)
                   and entry.get("new_at") and entry["new_at"] != before.get(school))
    mark_new_classes(list(dict.fromkeys(changes)))
    return 1 if unsent or scan_failed else 0


if __name__ == "__main__":
    sys.exit(main())
