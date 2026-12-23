"""robots.txt, as RFC 9309 defines it.

The standard library parser stops at the first matching rule and does not
understand `*` or `$`. The standard says the longest matching rule wins, and most
large sites use wildcards, so it would both over- and under-block.
"""

from __future__ import annotations

from collections import OrderedDict
from time import monotonic
from urllib.parse import unquote, urlsplit

CACHE_SECONDS = 3600
CACHE_SITES = 500
MAX_BYTES = 500_000

# (allow, path pattern)
Rules = list[tuple[bool, str]]


def parse(text: str, agent: str) -> Rules:
    """Rules for `agent`, or the `*` group when no group names it."""
    groups: dict[str, Rules] = {}
    names: list[str] = []
    in_rules = True
    for raw in text.splitlines():
        field, separator, value = raw.split("#", 1)[0].partition(":")
        if not separator:
            continue
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if in_rules:
                names, in_rules = [], False
            names.append(value.lower())
            groups.setdefault(value.lower(), [])
        elif field in {"allow", "disallow"}:
            in_rules = True
            if value:  # an empty Disallow permits everything
                for name in names:
                    groups[name].append((field == "allow", value))
    return groups.get(agent.lower(), groups.get("*", []))


def _matches(pattern: str, path: str) -> bool:
    """Match `*` and a trailing `$` by scanning forward once.

    Not a regular expression: the pattern comes from the site, and one with a
    dozen stars makes a backtracking engine take hours to say no.
    """
    anchored = pattern.endswith("$")
    first, *rest = unquote(pattern[:-1] if anchored else pattern).split("*")
    if not path.startswith(first):
        return False
    position = len(first)
    if not rest:
        return not anchored or position == len(path)
    for part in rest[:-1]:
        position = path.find(part, position)
        if position < 0:
            return False
        position += len(part)
    last = rest[-1]
    if anchored:
        return len(path) - len(last) >= position and path.endswith(last)
    return path.find(last, position) >= 0


def allowed(rules: Rules, url: str) -> bool:
    parsed = urlsplit(url)
    path = unquote(parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    if parsed.path == "/robots.txt":
        return True
    matching = [(len(pattern), allow) for allow, pattern in rules if _matches(pattern, path)]
    # Longest rule wins; on a tie, allow does.
    return max(matching)[1] if matching else True


class RobotsCache:
    def __init__(self) -> None:
        self._sites: OrderedDict[str, tuple[float, Rules]] = OrderedDict()

    def get(self, origin: str) -> Rules | None:
        entry = self._sites.get(origin)
        if entry is None or entry[0] < monotonic():
            return None
        return entry[1]

    def put(self, origin: str, rules: Rules) -> None:
        self._sites[origin] = (monotonic() + CACHE_SECONDS, rules)
        self._sites.move_to_end(origin)
        while len(self._sites) > CACHE_SITES:
            self._sites.popitem(last=False)
