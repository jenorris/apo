"""Recency order for hits from one note's dated sections (append-only logs).

A thread log restates a fact as it changes ("retention set to 90 days" …
"changed from 90 to 400 days"). Hybrid search scores those sections alike, and
the oldest often ranks first; agents then answer with the superseded value. When
the query names no date, hits from the same note whose section title starts with a
date and whose score is close to that note's best dated hit are put newest first,
in the slots they already hold. Other hits keep their places and scores.
"""

from __future__ import annotations

import re
from typing import Any

_DATE_TITLE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_DATE_IN_QUERY = re.compile(r"\b\d{4}-\d{2}(-\d{2})?\b|\b(19|20)\d{2}\b")
BAND = 0.8  # a dated hit within 80% of its note's best dated hit takes part


def query_names_date(query: str) -> bool:
    return bool(_DATE_IN_QUERY.search(query or ""))


def _section_date(row: dict[str, Any]) -> str:
    title = str(row.get("heading") or "").split(" › ")[-1].strip()
    m = _DATE_TITLE.match(title)
    return m.group(1) if m else ""


def admit_newest_capped(hits: list, texts: list, overflow: list, overflow_texts: list, query: str) -> None:
    """Let a capped note keep its newest dated section in view (in place).

    The result diversity cap gives each note at most N slots; the rest wait in
    overflow. On a short thread the older restatements can fill a note's slots, so
    the section that changed the fact never reaches ``newest_dated_first``. For
    each note holding a dated hit, admit its newest overflow dated hit when it is
    newer than every held one and scores within ``BAND`` of the note's best dated
    hit. It goes right after that best hit, so a page cut drops other notes first.
    Hits are ``index_models.Hit`` objects; ``texts`` lines up with ``hits``.
    """
    if query_names_date(query) or not overflow:
        return
    held: dict[str, list[int]] = {}
    for i, h in enumerate(hits):
        if _section_date({"heading": h.heading}):
            held.setdefault(h.path, []).append(i)
    for path, idxs in held.items():
        newest_held = max(_section_date({"heading": hits[i].heading}) for i in idxs)
        best_i = max(idxs, key=lambda i: hits[i].score)
        cands = [j for j, o in enumerate(overflow)
                 if o.path == path and _section_date({"heading": o.heading}) > newest_held]
        best = max([hits[best_i].score] + [overflow[j].score for j in cands])
        cands = [j for j in cands if overflow[j].score >= best * BAND]
        if not cands:
            continue
        j = max(cands, key=lambda j: _section_date({"heading": overflow[j].heading}))
        at = best_i + 1
        hits.insert(at, overflow.pop(j))
        texts.insert(at, overflow_texts.pop(j))
        # Later notes' indexes moved by one.
        for other in held.values():
            other[:] = [i + 1 if i >= at else i for i in other]


def newest_dated_first(rows: list[dict[str, Any]], query: str, *, window: int = 0) -> list[dict[str, Any]]:
    """``rows`` with each note's close-scoring dated hits newest first.

    ``window``: reorder only inside consecutive runs of that many rows (0: all of them).
    A caller that pages must pass one that does not depend on the page, or a hit can move
    across a page edge and show twice or never.
    """
    if query_names_date(query) or len(rows) < 2:
        return rows
    if window > 0:
        return [r for i in range(0, len(rows), window) for r in _newest_first(rows[i:i + window])]
    return _newest_first(rows)


def _newest_first(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        if _section_date(r):
            groups.setdefault(f"{r.get('vault', '')}:{r.get('path', '')}", []).append(i)
    out = list(rows)
    for idxs in groups.values():
        if len(idxs) < 2:
            continue
        best = max(float(rows[i].get("score") or 0.0) for i in idxs)
        band = [i for i in idxs if float(rows[i].get("score") or 0.0) >= best * BAND]
        if len(band) < 2:
            continue
        ordered = sorted(band, key=lambda i: _section_date(rows[i]), reverse=True)
        for slot, src in zip(band, ordered):
            out[slot] = {**rows[src], "score": rows[slot].get("score")}
    return out
