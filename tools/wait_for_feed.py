"""Wait until GitHub Pages serves the feed this run just committed.

The class alerts go out after this, so a tap finds the new class in the feed.
It only ever delays them: on a timeout it warns and exits 0, and the alerts
are sent anyway.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request

POLL_SECONDS = 15


def published_stamp(url: str) -> str | None:
    """The served feed's generated_at, or None when it could not be read.
    Pages caches for ten minutes, so each request has an address of its own."""
    try:
        with urllib.request.urlopen(f"{url}?t={time.time_ns()}", timeout=20) as resp:
            return json.load(resp).get("generated_at")
    except Exception as e:  # noqa: BLE001 - a failed poll is just another wait
        print(f"could not read {url}: {e!r}", file=sys.stderr)
        return None


def wait(url: str, expected: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while published_stamp(url) != expected:
        if time.monotonic() + POLL_SECONDS > deadline:
            return False
        time.sleep(POLL_SECONDS)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("feed", help="the local feed file that was committed")
    parser.add_argument("url", help="where it is served")
    parser.add_argument("--timeout", type=float, default=300, help="seconds to wait at most")
    args = parser.parse_args(argv)
    try:
        with open(args.feed, encoding="utf-8") as f:
            expected = json.load(f)["generated_at"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"::warning::could not read {args.feed}: {e!r}; not waiting for the published feed")
        return 0
    if wait(args.url, expected, args.timeout):
        print(f"{args.url} serves the feed generated at {expected}")
    else:
        print(f"::warning::{args.url} did not serve the feed generated at {expected} "
              f"within {args.timeout:.0f} s; sending the class alerts anyway")
    return 0


if __name__ == "__main__":
    sys.exit(main())
