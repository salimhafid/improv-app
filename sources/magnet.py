"""Magnet Theater (NYC) adapter.

Magnet's WordPress month-calendar (magnettheater.com/calendar/month/) is a table
grid: each day cell is a <td> with <strong class="date">N</strong> and one
<div class="an-event"> per show (a `.time` label like "6:00pm - $5", a title in
<p class="summary">, and a /show/<id> link). Padding cells have a blank date, so
only cells with a numeric day are real. We parse the current month plus the next
two to cover everything upcoming.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from dateutil import parser as dateparser

from common import NotFound, block_text, clean, fetch_html, local_today, make_class, make_show, safe_url

CAL = "https://magnettheater.com/calendar/month/?date=%04d-%02d-01"
CLASS_INDEX = "https://magnettheater.com/class/all-classes-in-session/"
_TIME = re.compile(r"\d{1,2}(?::\d{2})?\s*[ap]m", re.I)   # "6:00pm", also "8pm"
MONTHS_AHEAD = 3
# Show pages put the venue address and a per-performance ticket table right
# after the copy; when the narrow selector is missing, cut the text at the
# address, or — if the address is gone — at the ticket table's "Tickets"
# header: the last "Tickets" before the first "Buy Ticket" cell, so copy that
# itself opens with "Tickets …" survives.
_ADDRESS = re.compile(r"\s*Magnet Theater\s+254 West 29th\b")
_TICKET_TABLE = re.compile(r"\s*\bTickets\b(?=(?:(?!\bTickets\b).)*\bBuy Tickets?\b)", re.S)


def _months(today: date, n: int) -> list[tuple[int, int]]:
    y, m, out = today.year, today.month, []
    for _ in range(n):
        out.append((y, m))
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return out


def _parse_month(html: str, year: int, month: int) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    shows: list[dict] = []
    for td in soup.select("td"):
        day_el = td.select_one("strong.date")
        if not day_el:
            continue
        day_txt = day_el.get_text(strip=True)
        if not day_txt.isdigit():
            continue
        try:
            day = date(year, month, int(day_txt))
        except ValueError:
            continue

        for ev in td.select("div.an-event"):
            a = ev.select_one("a[href*='/show/']")
            if not a:
                continue
            title = clean((ev.select_one("p.summary") or a).get_text())
            url = safe_url(urljoin(CAL % (year, month), a.get("href") or ""))
            if not title or not url:
                continue

            time_el = ev.select_one(".time")
            time_text = clean(time_el.get_text()) if time_el else ""
            tm = _TIME.search(time_text)
            dt = None
            if tm:
                try:
                    dt = dateparser.parse(f"{day.isoformat()} {tm.group(0)}")
                except (ValueError, OverflowError):
                    dt = None
            if dt:
                start = dt.replace(microsecond=0).isoformat()
                date_raw = dt.strftime("%A, %B %-d @ %-I:%M %p")
            else:
                start = day.isoformat()
                date_raw = day.strftime("%A, %B %-d")

            shows.append(make_show(
                title=title,
                url=url,
                slug=url.rstrip("/").split("/")[-1],
                date_raw=date_raw,
                start=start,
                has_time=dt is not None,
                venue="Magnet Theater",
                venues=["Magnet Theater"],
                comedy_types=[],
                image=None,
                excerpt="",
                is_free=("free" in time_text.lower()),
                source="magnet",
                org="Magnet Theater",
                city="New York",
            ))
    return shows


# The theater's own logo or a theme graphic, not a show's artwork.
_SITE_GRAPHIC = re.compile(r"/wp-content/themes/|/logo\.\w+$", re.I)


def _artwork(url: str, soup: BeautifulSoup) -> str | None:
    """A show page's artwork: its og:image, or since that tag went away (seen
    December 2026) the image in the page's own header block."""
    og = soup.select_one('meta[property="og:image"]')
    sources = [og.get("content")] if og else []
    sources += [img.get("src") for img in soup.select("div.show-header div.show-page-desc img")]
    for src in sources:
        # An empty value would resolve to the page's own address.
        image = safe_url(urljoin(url, src.strip())) if src and src.strip() else ""
        if image and not _SITE_GRAPHIC.search(image):
            return image
    return None


def detail(url: str) -> tuple[str, str, str | None, list[dict]]:
    """Fetch a Magnet show page → (description, cast, hero image, structured
    cast). A failed fetch raises, so it's retried next run: the calendar grid
    has no images at all, so the one here is each show's only artwork and
    must not be cached away by one bad fetch. Cast isn't structured on
    Magnet, so only the description and the image are returned. The
    copy is the schema.org `itemprop="description"` paragraph; the wider
    #content fallback is cut before the address/ticket table. No whole-page
    fallback beyond that: nav/footer soup cached as a 'description' is worse
    than none."""
    soup = BeautifulSoup(fetch_html(url), "lxml")
    el = (soup.select_one('[itemprop="description"]') or soup.select_one("#content")
          or soup.select_one(".summary"))
    text = re.sub(r"^\s*About the Show\s*", "", clean(el.get_text(" "))) if el else ""
    cut = _ADDRESS.search(text) or _TICKET_TABLE.search(text)
    if cut:
        text = text[:cut.start()]
    return text[:2000], "", _artwork(url, soup), []


def fetch(today: date | None = None) -> list[dict]:
    today = today or local_today("New York")
    shows: list[dict] = []
    for year, month in _months(today, MONTHS_AHEAD):
        # Any failed month raises: a silently truncated horizon would publish
        # as fresh and wipe that month's carried shows. The aggregator keeps
        # last-good data instead, and fetch_html's own retries absorb blips.
        html = fetch_html(CAL % (year, month))
        shows.extend(_parse_month(html, year, month))
    return shows


# MARK: Classes

def _class_discipline(ctype: str) -> str:
    """Drop a trailing level indicator ('Level Two', 'L1', '… Level Two
    Intensive') so sections group by discipline (Improv, Musical Improv,
    Sketch Writing, …). Only a numbered level counts, so 'Next Level Improv'
    is left alone."""
    return re.sub(r"\s*(?:\bLevel\s+(?:one|two|three|four|five|six|\d+|[ivx]+)\b.*|\bL\d.*)$",
                  "", ctype, flags=re.I).strip() or ctype


_STALE_DAYS = 240   # same-year date further back than this → it's next year's


def _infer_date(txt: str, today: date):
    """Parse 'June 28th' (no year) so we can tell whether a section has already
    ended. The same-year reading wins unless it is ~8 months stale (a January
    date seen in December is next year's) or, mirrored, ~4 months ahead (a
    December date seen in January is last year's). Magnet posts sections at
    most a few months out, so a plain nearest-year pick would re-date a card
    left up from last winter into next year instead of letting it age out."""
    if not txt:
        return None
    try:
        base = dateparser.parse(txt, default=datetime(today.year, 1, 1)).date()
    except (ValueError, OverflowError, TypeError):
        return None

    def in_year(y: int):
        try:
            return base.replace(year=y)
        except ValueError:   # Feb 29
            return None

    cand = in_year(today.year) or base
    if (today - cand).days > _STALE_DAYS:
        return in_year(today.year + 1) or cand
    if (cand - today).days > 365 - _STALE_DAYS:
        return in_year(today.year - 1) or cand
    return cand


# Confirmed per-discipline listing slugs, used only if nav discovery finds
# nothing (the nav and this list both change rarely).
_KNOWN_DISCIPLINES = [
    "improv-level-one", "improv-level-two", "improv-level-three",
    "advanced-improv-level-one", "advanced-improv-level-two",
    "musical-improv-one", "musical-improv-two", "musical-improv-three",
    "sketch-writing-one", "sketch-writing-two", "sketch-writing-three",
    "storytelling",
]
_DISCIPLINE_URL = re.compile(r"https://magnettheater\.com/class/([a-z0-9-]+)/?$")
_MAX_DISCIPLINE_PAGES = 20


def _discipline_urls(soup: BeautifulSoup) -> list[str]:
    """Per-discipline listing pages (/class/<slug>/) from the index page's nav.
    These carry upcoming sections open for enrollment, which the in-session
    index never shows."""
    urls: list[str] = []
    seen: set[str] = set()
    for a in soup.select("a[href*='/class/']"):
        href = urljoin(CLASS_INDEX, a.get("href", "")).split("?")[0].split("#")[0]
        m = _DISCIPLINE_URL.match(href.rstrip("/") if href.endswith("/") else href)
        if not m:
            continue
        slug = m.group(1)
        if slug == "all-classes-in-session" or slug in seen:
            continue
        seen.add(slug)
        urls.append(f"https://magnettheater.com/class/{slug}/")
    if not urls:
        urls = [f"https://magnettheater.com/class/{s}/" for s in _KNOWN_DISCIPLINES]
    return urls[:_MAX_DISCIPLINE_PAGES]


def fetch_classes(today: date | None = None) -> list[dict]:
    """Class sections from the 'All Classes In Session' index plus every
    per-discipline /class/<slug>/ page — upcoming sections open for enrollment
    only appear on the latter. All pages share the div.class-holder markup
    (instructor + type + schedule + dates + status); sections dedupe by their
    WordPress id. The listings carry no price, description or location, so
    those stay blank here and come from each section's own page
    (class_detail). Sections whose run has already ended are dropped."""
    today = today or local_today("New York")
    index_soup = BeautifulSoup(fetch_html(CLASS_INDEX), "lxml")
    out: list[dict] = []
    seen_ids: set[str] = set()
    _collect_cards(index_soup, today, out, seen_ids)
    for url in _discipline_urls(index_soup):
        try:
            soup = BeautifulSoup(fetch_html(url), "lxml")
        except NotFound:
            continue    # one dead discipline page must not sink the source
        # Any other failure raises: publishing without that page's sections
        # would drop them, and alert them as new when the page came back.
        _collect_cards(soup, today, out, seen_ids)
    return out


def _collect_cards(soup: BeautifulSoup, today: date,
                   out: list[dict], seen_ids: set[str]) -> None:
    for card in soup.select("div.class-holder"):
        det = card.select_one("div.details")
        type_a = det.select_one("strong a") if det else None
        ctype = clean(type_a.get_text()) if type_a else ""
        if not ctype:
            continue
        href = type_a.get("href", "")
        cid = re.sub(r"\D", "", href) or href
        if not cid:
            continue    # href-less card: no id, no page — would collapse onto "magnet/"
        if cid in seen_ids:
            continue    # same section listed on both the index and its discipline page
        # The href is a bare relative WordPress id; resolve it against the index
        # URL (a fabricated /class/<id> 404s/redirects to a generic page).
        url = urljoin(CLASS_INDEX, href)
        if not url.endswith("/"):
            url += "/"

        names = []
        for a in card.select("div.instructor a"):
            nm = clean(a.get_text())
            if nm and nm not in names:
                names.append(nm)
        instructor = ", ".join(names)

        # clean() each line so the schedule-line lookup is whitespace-insensitive.
        lines = [clean(l) for l in det.get_text("\n").split("\n") if clean(l)]
        def _after(label: str) -> str:
            for j, l in enumerate(lines):
                if l.lower().startswith(label) and j + 1 < len(lines):
                    return lines[j + 1]
            return ""
        # schedule = the line right after the type, before "Starts:"
        sched = ""
        if ctype in lines:
            i = lines.index(ctype)
            if i + 1 < len(lines) and not lines[i + 1].lower().startswith("start"):
                sched = lines[i + 1]
        start_txt, end_txt = _after("start"), _after("end")

        # Drop sections whose run has already ended.
        end_date = _infer_date(end_txt, today)
        if end_date and end_date < today:
            continue

        date_range = " – ".join(x for x in (start_txt, end_txt) if x)
        schedule = f"{sched} · {date_range}" if sched and date_range else (sched or date_range)
        status = lines[-1].lower() if lines else ""
        is_full = any(w in status for w in ("full", "sold", "wait"))

        # Upcoming sections get a real start so the app can sort/filter by it;
        # in-session sections have past starts and stay undated (always shown).
        start_date = _infer_date(start_txt, today)
        start = start_date.isoformat() if start_date and start_date >= today else None

        seen_ids.add(cid)
        out.append(make_class(
            id=f"magnet/{cid}",
            title=ctype,
            url=safe_url(url),
            instructor=instructor,
            schedule=schedule,
            start=start,
            price="",
            level=_class_discipline(ctype),
            description="",
            is_full=is_full,
            source="magnet", org="Magnet Theater", city="New York",
        ))


# A session line's venue: "at Ripley Grier (520 8th Ave, 16th fl)" then
# "(btw 36th & 37th Sts)", or "at Magnet Theater" then "(254 W. 29th Street)".
# The street address is the parenthetical that opens with a house number;
# cross streets and "studio space TBA …" notes are not one.
_PAREN = re.compile(r"\(([^()]*)\)")


def _session_location(li) -> str:
    """One session's '<venue>, <street address>, New York' ('Online' for an
    online session, '' while the room is still TBA)."""
    strong = li.find("strong")
    if strong:
        strong.extract()
    text = clean(li.get_text(" "))
    venue = clean(re.sub(r"^at\b", "", _PAREN.sub("", text), flags=re.I)).strip(" ,-")
    if re.search(r"\b(?:online|zoom|virtual)\b", text, re.I):
        return "Online"
    if not venue or re.match(r"(?:TBA|TBD)\b", venue, re.I):
        return ""
    address = next((clean(m) for m in _PAREN.findall(text) if re.match(r"\s*\d", m)), "")
    return ", ".join(x for x in (venue, address, "New York") if x)


# Application-only sections carry this "Applications CLOSED" sign in the
# artwork slot (one reused upload, nothing in the markup tells it apart): it
# is an enrollment notice, not class artwork.
_STATUS_SIGNS = ("/2026/02/Screenshot-2026-02-09-at-11.09.54-AM.png",)


def class_detail(url: str) -> dict | None:
    """Fetch one class section's page → the fields the listing cards lack:
    description (the 'Class Description' copy, never the instructor bio),
    price (shown only while the section is open for enrollment, so in-session
    sections have none), location (where most of its sessions meet, from the
    full session schedule; the class-show venue is not the classroom) and the
    class artwork, plus the instructor names. None when the fetch fails or
    the page is not a class page, so it is retried next run."""
    try:
        soup = BeautifulSoup(fetch_html(url), "lxml")
    except RuntimeError:
        return None
    root = soup.select_one("#class-details")
    if not root or not root.select_one(".class-title"):
        return None
    out: dict = {}

    body = root.select_one(".description-container .panel-body")
    if body:
        for el in body.select(".panel-header, hr"):
            el.decompose()
        out["description"] = block_text(body)

    price = root.select_one(".class-register-container .price")
    if price:
        out["price"] = clean(price.get_text())

    sessions = root.select_one("#class-schedule ol.schedule")   # first list = class sessions
    places = [_session_location(li) for li in sessions.select("li")] if sessions else []
    places = [p for p in places if p]
    if places:
        out["location"] = max(places, key=places.count)   # ties → the earliest

    names: list[str] = []
    for a in root.select(".instructor-title a"):
        nm = clean(a.get_text())
        if nm and nm not in names:
            names.append(nm)
    if names:
        out["instructor"] = ", ".join(names)

    img = root.select_one(".basic-info img")
    image = safe_url(urljoin(url, img.get("src") or "")) if img else ""
    if image and not image.endswith(_STATUS_SIGNS):
        out["image"] = image
    return out
