"""Retitle check (P2.3): links that reached a note by its old title and now dangle.

Same resolution as ``link_index.resolve_links`` (through :class:`link_rewrite.World`):
an exact path key wins; a bare name resolves when exactly one note has that stem or title.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from apo_engine import links
from apo_engine.link_rewrite import World, _spans, index_referrers, load_world


def title_dangling(
    root: Path,
    rel: str,
    old_title: str,
    *,
    reader: sqlite3.Connection | None,
    read_text: Any = None,
) -> int:
    """In-vault links that reached ``rel`` by ``old_title`` and no longer resolve to it.

    Call after the retitle is on disk: the world is read as it is now, and the
    "before" world is the same with ``rel``'s old title. A bare name equal to the
    note's stem still resolves by stem, so it never counts.
    """
    root = root.resolve()
    read_text = read_text or (lambda r: (root / r).read_text(encoding="utf-8"))
    old_key = (old_title or "").strip().lower()
    if not old_key or old_key == links.link_key(rel).rsplit("/", 1)[-1]:
        return 0
    now, stale, _mode = load_world(root, reader=reader)
    if rel not in now.titles or now.titles.get(rel) == old_key:
        return 0
    before = World({**now.titles, rel: old_key})
    refs = index_referrers(reader, rel, {old_key})
    candidates = set(now.titles) if refs is None else (refs & set(now.titles)) | stale
    n = 0
    for c in sorted(candidates):
        try:
            text = read_text(c)
        except (OSError, UnicodeDecodeError):
            continue
        for link, _span in _spans(c, text):
            if before.resolve(link) == ("resolved", rel) and now.resolve(link) != ("resolved", rel):
                n += 1
    return n
