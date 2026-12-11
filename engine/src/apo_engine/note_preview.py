"""Preview of a large note body: the intro plus the newest top-level sections.

``read_note(path)`` on a note past ``config.FILE_PREVIEW_BYTES`` returns this
instead of the whole body unless the caller passes ``force=true``. A 200 KB
append-only thread was returned whole (and cut by the host, which keeps the
oldest part); the newest sections are what an agent asks about.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from apo_engine.markdown_sections import find_headings

_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2})")
_INTRO_CHARS = 2048


@dataclass
class Preview:
    content: str
    shown: int
    total: int
    newest_first: bool
    titles: list[str]


def _top_level(headings) -> int | None:
    """Shallowest heading level that occurs more than once (the note's section level)."""
    counts: dict[int, int] = {}
    for h in headings:
        counts[h.level] = counts.get(h.level, 0) + 1
    levels = sorted(lv for lv, n in counts.items() if n > 1)
    return levels[0] if levels else None


def _newest_last(titles: list[str]) -> bool:
    """True unless the section titles are dates in descending order (a newest-first log)."""
    dates = [m.group(1) for t in titles if (m := _DATE.match(t))]
    if len(dates) < 2 or len(dates) < len(titles) // 2:
        return True
    return dates[0] <= dates[-1]


def build(body: str, budget_chars: int) -> Preview | None:
    """Intro + the newest sections that fit ``budget_chars``; None when the body has no sections."""
    lines = body.split("\n")
    heads = find_headings(lines)
    level = _top_level(heads)
    if level is None:
        return None
    tops = [h for h in heads if h.level == level]
    starts = [h.line for h in tops] + [len(lines)]
    secs = ["\n".join(lines[starts[i] : starts[i + 1]]).rstrip() for i in range(len(tops))]
    titles = [h.title for h in tops]
    intro = "\n".join(lines[: starts[0]]).strip()[:_INTRO_CHARS]
    newest_last = _newest_last(titles)
    order = range(len(secs) - 1, -1, -1) if newest_last else range(len(secs))
    picked, used = [], len(intro)
    for i in order:
        if picked and used + len(secs[i]) > budget_chars:
            break
        picked.append(i)
        used += len(secs[i]) + 2
    picked.sort()
    parts = ([intro] if intro else []) + [secs[i] for i in picked]
    return Preview(content="\n\n".join(parts) + "\n", shown=len(picked), total=len(secs),
                   newest_first=not newest_last, titles=[titles[i] for i in picked])
