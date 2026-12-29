#!/usr/bin/env python3
"""Expand a seed term into long-tail variants via Google autocomplete.

Why this is a script and not a snippet: the two defects this replaces were both
invisible in prose. `hl=` was sent without `gl=`, which silently fills a
Portugal build with Brazilian suggestions; and the documented depth disagreed
with the coded default. Both are now parameters with explicit defaults.

    python autocomplete_expand.py "comparar luz" --hl pt --gl pt --depth 2

`hl` is LANGUAGE, `gl` is COUNTRY. Sending `hl` alone is the single most common
way to build a keyword universe for the wrong market — pt returns Brazil, es
returns Mexico/Argentina, en returns the US. Always set both. The defaults are
`--hl pt --gl pt` (Portuguese, Portugal): change BOTH for any other market.

Output: one suggestion per line on stdout, deduplicated, sorted. Pipe it.
Cost is exponential in --depth: each level queries 27x per surviving term.
Level 2 is almost always enough; use 3 only for genuinely deep verticals.
--max-requests caps the total number of calls (default 10000, above what a
default depth-2 run can make). At the cap, or on Ctrl-C, the run stops and
prints what it has found so far. The exit code is 1 when every request failed.

Needs only the Python standard library.
"""

import argparse
import http.client
import json
import string
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# Windows: piped stdout defaults to cp1252 — a single suggestion with a char outside
# it would crash the run and lose all accumulated output. Force UTF-8.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ENDPOINT = "https://suggestqueries.google.com/complete/search"
USER_AGENT = "autocomplete_expand.py (Python urllib)"
DEFAULT_MAX_REQUESTS = 10000


def warn(msg):
    print(f"warn: {msg}", file=sys.stderr)


def parse_suggestions(payload):
    """The suggestion list from a decoded response, or None when the shape is wrong.

    The expected shape is `[query, [suggestion, ...], ...]`. Anything else (an
    object, a bare string, a list whose second item is not a list) is refused
    here instead of raising KeyError / TypeError in the caller.
    """
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        return None
    return [s for s in payload[1] if isinstance(s, str) and s.strip()]


def expand(seed, hl, gl, timeout=10, status=None):
    """One autocomplete call. Returns [] on any failure rather than dying:
    a single throttled call must not lose an entire run's accumulated work.
    Failures are counted in `status["failed"]`."""
    status = {} if status is None else status
    url = ENDPOINT + "?" + urllib.parse.urlencode({"client": "firefox", "q": seed, "hl": hl, "gl": gl})
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
        try:
            text = raw.decode(charset)
        except (LookupError, UnicodeDecodeError):
            text = raw.decode("utf-8", errors="replace")
        payload = json.loads(text)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError) as e:
        # HTTP errors (429 included), timeouts, broken connections, bad JSON
        warn(f"{seed!r} -> {type(e).__name__}")
        status["failed"] = status.get("failed", 0) + 1
        return []
    suggestions = parse_suggestions(payload)
    if suggestions is None:
        status["failed"] = status.get("failed", 0) + 1
        warn(f"{seed!r} -> unexpected response shape ({type(payload).__name__}); ignored")
        return []
    return suggestions


def deep_expand(seed, hl, gl, depth, delay, max_requests=DEFAULT_MAX_REQUESTS, status=None):
    """Breadth-first expansion. Always returns what was found, also when the
    request cap is reached or the user presses Ctrl-C; `status["stopped"]` then
    says why ("max-requests" or "interrupted")."""
    status = {} if status is None else status
    status.update(requests=0, failed=0, stopped=None)
    found = {seed}
    frontier = [seed]

    try:
        for level in range(depth):
            next_frontier = []
            for term in frontier:
                # '_' is the bare term; the rest append " a" .. " z"
                for letter in "_" + string.ascii_lowercase:
                    if status["requests"] >= max_requests:
                        status["stopped"] = "max-requests"
                        break
                    suffix = "" if letter == "_" else f" {letter}"
                    status["requests"] += 1
                    for sug in expand(term + suffix, hl, gl, status=status):
                        if sug not in found:
                            found.add(sug)
                            next_frontier.append(sug)
                    if delay:
                        time.sleep(delay)
                if status["stopped"]:
                    break
            print(
                f"level {level + 1}: +{len(next_frontier)} new "
                f"({len(found)} total)",
                file=sys.stderr,
            )
            frontier = next_frontier
            if status["stopped"] or not frontier:
                break
    except KeyboardInterrupt:
        status["stopped"] = "interrupted"

    if status["stopped"] == "max-requests":
        warn(f"stopped at --max-requests {max_requests}; the list below is partial")
    elif status["stopped"] == "interrupted":
        warn(f"interrupted after {status['requests']} requests; the list below is partial")
    return found


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("seed")
    p.add_argument("--hl", default="pt", help="LANGUAGE code (default: pt)")
    p.add_argument("--gl", default="pt", help="COUNTRY code (default: pt, Portugal; set it with --hl)")
    p.add_argument("--depth", type=int, default=2, help="expansion levels (default: 2)")
    p.add_argument(
        "--delay",
        type=float,
        default=0.2,
        help="seconds between calls; Google 429-throttles aggressive runs (default: 0.2)",
    )
    p.add_argument(
        "--max-requests",
        type=int,
        default=DEFAULT_MAX_REQUESTS,
        help="stop after this many calls and print what was found "
        f"(default: {DEFAULT_MAX_REQUESTS})",
    )
    args = p.parse_args(argv)

    if args.depth > 3:
        warn(f"--depth {args.depth} costs ~27^{args.depth} calls. Depth 2 is usually enough.")

    status = {}
    found = deep_expand(args.seed, args.hl, args.gl, args.depth, args.delay, args.max_requests, status)
    for s in sorted(found):
        print(s)
    if status["stopped"] == "interrupted":
        return 130
    if status["requests"] and status["failed"] == status["requests"]:
        warn(f"all {status['requests']} requests failed: the output is only the seed, not a result. "
             "Check the connection, or wait if Google is throttling (HTTP 429)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
