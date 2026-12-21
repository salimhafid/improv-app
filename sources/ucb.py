"""UCB adapter — New York and Los Angeles share the same WordPress / WP Grid
Builder markup; only the URL (and city tag) differ."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from common import block_text, clean, fetch_html, make_show, parse_datetime, safe_url

REGIONS = {
    "ny": ("ucb_ny", "UCB", "New York", "https://ucbcomedy.com/shows/new-york/"),
    "la": ("ucb_la", "UCB", "Los Angeles", "https://ucbcomedy.com/shows/los-angeles/"),
}


def _parse_cards(html: str, source: str, org: str, city: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    shows: list[dict] = []
    for card in soup.select("article.wpgb-card"):
        title_el = card.select_one(".ucb-event-post-title a")
        if not title_el:
            continue
        title = clean(title_el.get_text())
        url = title_el.get("href")

        date_el = card.select_one(".event-post-date")
        date_raw = clean(date_el.get_text()) if date_el else ""

        venue_terms = [clean(t.get_text()) for t in card.select(
            ".ucb-event-post-location .wpgb-block-term")]
        is_livestream = any(v.lower() == "livestream" for v in venue_terms)
        physical = [v for v in venue_terms if v.lower() != "livestream"]
        venue = physical[0] if physical else ("Livestream" if is_livestream else "")

        type_terms = [clean(t.get_text()) for t in card.select(
            ".ucb-event-post-comedy-types .wpgb-block-term")]
        if not type_terms:
            type_el = card.select_one(".ucb-event-post-comedy-types")
            if type_el and clean(type_el.get_text()):
                type_terms = [clean(type_el.get_text())]

        img_el = card.select_one("img[data-src]") or card.select_one("img[src]")
        image = safe_url((img_el.get("data-src") or img_el.get("src")) if img_el else None) or None
        # The grid serves a 500x250 thumbnail; WordPress keeps the full-size
        # original at the same URL without the -WxH suffix.
        if image:
            image = _WP_SIZE_SUFFIX.sub("", image)

        excerpt_el = card.select_one(".ucb-event-post-excerpt")
        excerpt = clean(excerpt_el.get_text()) if excerpt_el else ""

        post_id = None
        for cls in card.get("class", []):
            mm = re.match(r"wpgb-post-(\d+)", cls)
            if mm:
                post_id = int(mm.group(1))
                break

        slug = ""
        if url:
            ms = re.search(r"/show/([^/]+)/?", url)
            slug = ms.group(1) if ms else ""
        is_free = bool(_FREE_WORD.search(f"{slug} {title}"))

        start_iso, end_iso, has_time = parse_datetime(date_raw)

        shows.append(make_show(
            post_id=post_id, title=title, url=safe_url(url), slug=slug,
            date_raw=date_raw, start=start_iso, end=end_iso, has_time=has_time,
            venue=venue, venues=venue_terms, is_livestream=is_livestream,
            comedy_types=type_terms, image=image, excerpt=excerpt, is_free=is_free,
            source=source, org=org, city=city,
        ))
    return shows


# The WP Grid Builder listing paginates via server-rendered ?_page=N (the grid
# runs with history=1), so the "Load more" tail is plain GETs away. LA
# regularly runs to 3 pages (~185 shows). Out-of-range pages re-serve page 1,
# so the walk ends when a page contributes nothing new — deliberately NOT on a
# page-size heuristic, which would silently truncate if UCB shrank the grid's
# page length. Costs one extra request per region per run.
_MAX_PAGES = 8


def fetch(region: str) -> list[dict]:
    source, org, city, url = REGIONS[region]
    shows: list[dict] = []
    seen: set[tuple] = set()
    for page in range(1, _MAX_PAGES + 1):
        page_url = url if page == 1 else f"{url}?_page={page}"
        cards = _parse_cards(fetch_html(page_url), source, org, city)
        if page == 1 and not cards:
            # The UCB grid is never legitimately empty — zero cards means the
            # markup moved. Raise so the aggregator carries last-good data.
            raise RuntimeError(f"ucb {region}: page 1 parsed no show cards")
        added = 0
        for s in cards:
            key = (s["url"], s["start"], s["title"])
            if key not in seen:
                seen.add(key)
                shows.append(s)
                added += 1
        if not cards or added == 0:
            break
    # Undated shows always count as upcoming, so a changed date format would
    # otherwise publish the whole calendar as "TBA" without an error.
    dated = [s for s in shows if s["date_raw"]]
    unparsed = [s["date_raw"] for s in dated if not s["start"]]
    if len(unparsed) * 2 > len(dated):
        raise RuntimeError(f"ucb {region}: {len(unparsed)} of {len(dated)} show dates did not parse, "
                           f"e.g. {unparsed[0]!r}")
    return shows


# The label must start a word: "Podcast:" / "Broadcast:" contain "cast:".
_CAST_LABEL = re.compile(r"(?<![A-Za-z])(?:Featuring|Cast|Line\s*-?up)\s*:\s*", re.I)
_CAST_SEPARATOR = re.compile(r"^\s*[—–-]+\s*$")
_CAST_STOP_WORDS = ("ticket", "$", "http", "livestream", "doors", "advance",
                    "in-person", "buyers")
_WP_SIZE_SUFFIX = re.compile(r"-\d+x\d+(?=\.(?:jpe?g|png|webp|gif)$)", re.I)
_FREE_WORD = re.compile(r"\bfree\b", re.I)   # not "Freestyle" / "Carefree"
_CAST_MAX = 400
_DESCRIPTION_MAX = 2000


def _truncate(text: str, limit: int) -> str:
    """Cap at a word boundary with an ellipsis instead of mid-word."""
    if len(text) <= limit:
        return text
    cut = text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut or text[:limit - 1]}\u2026"


def _extract_cast(text: str) -> str:
    """Cast list after a Featuring:/Cast:/Lineup: label. UCB pages usually put
    one performer per line, ending at an em-dash separator or the ticket-info
    block, so we walk lines instead of capturing a single one. A comma-
    separated list of short name-like parts on the label's own line is taken
    whole, however long."""
    m = _CAST_LABEL.search(text)
    if not m:
        return ""
    names: list[str] = []
    for i, raw in enumerate(text[m.end():].split("\n")[:14]):
        line = clean(raw)
        if not line or _CAST_SEPARATOR.match(line):
            if names:
                break
            continue    # blank right after the label — keep looking
        low = line.lower()
        label_line_list = (i == 0 and "," in line
                           and all(len(part.split()) <= 4 for part in line.split(",")))
        if (len(line) > 80 and not label_line_list) or any(w in low for w in _CAST_STOP_WORDS):
            break
        if line[-1] in ".!?" and len(line.split()) > 5:
            break       # reads like a sentence, not a name
        names.append(line)
        if len(names) >= 12:
            break
    return _truncate(clean(", ".join(names)), _CAST_MAX)


def og_image(soup: BeautifulSoup) -> str | None:
    """The page's og:image — usually the full-size hero/poster upload."""
    el = soup.select_one('meta[property="og:image"]')
    return safe_url(el.get("content")) if el else None


_PEOPLE_SLUG = re.compile(r"/people/([^/]+)/?")


def _main(soup: BeautifulSoup):
    """The page's content container: <main id="content"> since late 2026,
    #main before."""
    return soup.select_one("#main, main, [role=main]")


def _linked_cast(soup: BeautifulSoup) -> list[dict]:
    """Structured cast from the show page's /people/ profile links (inside
    the main container so the site nav's team links don't leak in). Preserves
    page order (billed teams first, then members), dedupes by slug. No
    container → [] — never scan the whole page."""
    main = _main(soup)
    if main is None:
        return []
    members: list[dict] = []
    seen: set[str] = set()
    for a in main.select("a[href*='/people/']"):
        m = _PEOPLE_SLUG.search(a.get("href", ""))
        name = clean(a.get_text()) or clean(a.get("aria-label", ""))
        if not m or not name or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        members.append({"name": name, "slug": m.group(1)})
    return members[:24]


def detail(url: str) -> tuple[str, str, str | None, list[dict]] | None:
    """Fetch a UCB show page → (full description, cast text, hero image,
    structured cast members), or None when the page has no content container.
    A failed fetch raises. The enrichment retries both next run instead of
    remembering emptiness. The structured list (names + profile slugs) is
    preferred; the text heuristic remains for pages with no people links
    (e.g. unannounced ASSSSCAT guests)."""
    soup = BeautifulSoup(fetch_html(url), "lxml")
    main = _main(soup)
    if main is None:
        # The content container moved (theme change or an interstitial that
        # passed the challenge check): nothing below can be trusted, so do
        # not cache emptiness — None makes the enrichment retry next run.
        return None
    el = main.select_one(".ucb-event-description")
    description = block_text(el) if el else ""
    members = _linked_cast(soup)
    if members:
        cast = _truncate(", ".join(m["name"] for m in members), _CAST_MAX)
    else:
        cast = _extract_cast(main.get_text("\n"))
    return _truncate(description, _DESCRIPTION_MAX), cast, og_image(soup), members
