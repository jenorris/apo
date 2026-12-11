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


def newest_dated_first(rows: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    if query_names_date(query) or len(rows) < 2:
        return rows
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
