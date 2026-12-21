"""Read bottomuplabs.ai timeline entries and pick the ones a profile asks for.

The input is the site's `{ "entries": [...] }` shape: the public file
(https://bottomuplabs.ai/timeline.json) and, for private builds only, the
private file kept in boot-camp. The résumé shows an entry's date, title and
link, nothing else: descriptions are the site's (and agents') words and never
reach the résumé.

An entry marked `"visibility": "private"` is refused unless the caller allows
private entries (build.py's `--private`, which writes only under build/private).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from tunable.loader import ContentError, ID_RE
from tunable.model import TIMELINE_TAGS, TimelineItem, TimelineSpec

# An https link with nothing LaTeX could choke on inside a macro argument.
HREF_RE = re.compile(r"^https://[^\s\\{}]+$")


def _date(raw, where: str, errors: list[str]) -> tuple[str, tuple[int, int, int]]:
    """A site Point ({year, month?, day?, approx?}) as "YYYY" or "YYYY-MM" plus a sort key."""
    if not isinstance(raw, dict):
        errors.append(f"{where}: date must be an object with a year")
        return "", (0, 0, 0)
    year, month, day = raw.get("year"), raw.get("month"), raw.get("day")

    def ok(v, lo, hi):
        return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi

    if not ok(year, 1900, 2100) or (month is not None and not ok(month, 1, 12)) \
            or (day is not None and (month is None or not ok(day, 1, 31))):
        errors.append(f"{where}: date {json.dumps(raw)} is not a year, year-month or day")
        return "", (0, 0, 0)
    text = f"{year:04d}" if month is None else f"{year:04d}-{month:02d}"
    return text, (year, month or 0, day or 0)


def _item(raw, where: str, allow_private: bool, errors: list[str]) -> TimelineItem | None:
    if not isinstance(raw, dict):
        errors.append(f"{where}: entry must be an object")
        return None
    eid = str(raw.get("id", ""))
    where = f"{where} ({eid})"
    before = len(errors)
    if not ID_RE.match(eid):
        errors.append(f"{where}: id must be kebab-case")
    if raw.get("visibility") == "private" and not allow_private:
        errors.append(f"{where}: entry is private; private entries need --private")
    date, key = _date(raw.get("date"), where, errors)
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        errors.append(f"{where}: title must be non-empty")
        title = ""
    href = raw.get("href")
    if href is not None and (not isinstance(href, str) or not HREF_RE.match(href)):
        errors.append(f"{where}: href {href!r} must be an https link without spaces, braces or backslashes")
    tags = raw.get("tags")
    if not isinstance(tags, list) or not tags:
        errors.append(f"{where}: tags must be non-empty")
        tags = []
    for t in tags:
        if t not in TIMELINE_TAGS:
            errors.append(f"{where}: unknown tag '{t}'")
    if len(errors) > before:
        return None
    return TimelineItem(eid, date, title.strip(), href, tuple(tags), key)


def load_timeline(paths: list[Path], allow_private: bool) -> list[TimelineItem]:
    """Every entry in the given files, in file order. Raises ContentError listing every problem."""
    errors: list[str] = []
    items: list[TimelineItem] = []
    for path in paths:
        try:
            data = json.loads(Path(path).read_text())
        except (OSError, ValueError) as e:
            errors.append(f"{path}: cannot read timeline entries: {e}")
            continue
        entries = data.get("entries") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            errors.append(f"{path}: expected an object with an 'entries' list")
            continue
        for n, raw in enumerate(entries):
            item = _item(raw, f"{path} entries[{n}]", allow_private, errors)
            if item is not None:
                items.append(item)
    seen: set[str] = set()
    for i in items:
        if i.id in seen:
            errors.append(f"duplicate timeline id '{i.id}'")
        seen.add(i.id)
    if errors:
        raise ContentError("\n".join(errors))
    return items


def pick_timeline(items: list[TimelineItem], spec: TimelineSpec) -> list[TimelineItem]:
    """Entries sharing any tag with the spec, newest first, cut at the cap."""
    wanted = set(spec.tags)
    kept = [i for i in items if wanted & set(i.tags)]
    return sorted(kept, key=lambda i: i.sort_key, reverse=True)[: spec.cap]
