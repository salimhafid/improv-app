"""The compact shows feed, docs/shows-v2.json, for app versions that read it.

shows.json repeats a production's title, blurb and artwork on every
performance. Here each distinct set of those fields appears once in
`productions`, and a show holds only what identifies the performance plus `p`,
its production's index:

    {"version": 2, "generated_at", "count", "sources",
     "productions": [{...}], "shows": [{"p": 0, "slug", "start", ...}]}

A full row is productions[p] overlaid with the show's own fields. A field that
is null, "", [] or false is left out, and readers use their default for it.
Rows keep shows.json's order and field names. shows.json itself is unchanged:
older app versions read it, and it is the pipeline's previous-run cache.
"""
from __future__ import annotations

import json

VERSION = 2
# Everything else moves to the production. These feed the app's row identity,
# sorting and time labels.
_PERFORMANCE_FIELDS = ("slug", "start", "end", "has_time", "date_raw", "post_id")
_INTERNAL_FIELDS = {"detail_done", "detail_v"}    # the scraper's own bookkeeping


def _present(value) -> bool:
    return value is not None and value is not False and value != "" and value != []


def build(payload: dict) -> dict:
    """The v2 payload for a shows.json payload. Rows share a production only
    when every moved field is equal, so one that differs in any of them (a
    free night of a paid show) gets a production of its own."""
    productions: list[dict] = []
    index: dict[str, int] = {}
    shows: list[dict] = []
    for row in payload["shows"]:
        fields = {k: v for k, v in row.items() if k not in _INTERNAL_FIELDS and _present(v)}
        production = {k: v for k, v in fields.items() if k not in _PERFORMANCE_FIELDS}
        key = json.dumps(production, sort_keys=True)
        if key not in index:
            index[key] = len(productions)
            productions.append(production)
        shows.append({"p": index[key], **{k: fields[k] for k in _PERFORMANCE_FIELDS if k in fields}})
    return {
        "version": VERSION,
        "generated_at": payload["generated_at"],
        "count": payload["count"],
        "sources": payload["sources"],
        "productions": productions,
        "shows": shows,
    }
