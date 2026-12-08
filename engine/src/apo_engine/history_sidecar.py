"""History sidecars: ``<stem>.history.yaml`` beside a living note.

Contract: docs/contracts/history-sidecar.md. This module holds the path rules
and the shape check (S0c). The stamper (load/dump/coalesce) joins it in S1.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

SIDECAR_SUFFIX = ".history.yaml"
HISTORY_VERSION = "0.1"
# ``apo`` = engine stamp; the rest are imported history (same enum as the format reference).
SOURCES = frozenset({"apo", "git", "confluence", "catalog"})


def is_sidecar(rel: str) -> bool:
    return (rel or "").replace("\\", "/").endswith(SIDECAR_SUFFIX)


def sidecar_for(note_rel: str) -> str:
    """``a/b.md`` -> ``a/b.history.yaml``."""
    rel = note_rel.replace("\\", "/")
    stem = rel.rsplit(".", 1)[0] if "." in rel.rsplit("/", 1)[-1] else rel
    return stem + SIDECAR_SUFFIX


def note_for(sidecar_rel: str) -> str:
    """``a/b.history.yaml`` -> ``a/b.md`` (sidecars sit beside Markdown notes)."""
    rel = sidecar_rel.replace("\\", "/")
    return rel[: -len(SIDECAR_SUFFIX)] + ".md"


def check_sidecar(text: str, *, rel: str, vault_root: Path | None) -> list[tuple[str, str]]:
    """Shape errors as (code, message). Empty list = valid.

    Codes: ``history.sidecar_invalid`` (parse, shape, ids, source, version, document)
    and ``history.sidecar_orphan`` (no sibling note).
    """
    errs: list[tuple[str, str]] = []
    bad = "history.sidecar_invalid"
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return [(bad, f"sidecar does not parse as YAML: {str(e).splitlines()[0]}")]
    if not isinstance(data, dict):
        return [(bad, "sidecar must be a mapping with history_version, document and milestones")]

    if str(data.get("history_version") or "") != HISTORY_VERSION:
        errs.append((bad, f"history_version must be {HISTORY_VERSION!r}, got {data.get('history_version')!r}"))
    want_doc = note_for(rel)
    doc = str(data.get("document") or "").replace("\\", "/").lstrip("/")
    if doc != want_doc:
        errs.append((bad, f"document {doc or '(missing)'!r} does not match the sibling note {want_doc!r}"))
    if vault_root is not None and not (vault_root / want_doc).is_file():
        errs.append(("history.sidecar_orphan", f"no sibling note {want_doc!r}; move or delete the sidecar with its note"))

    ms = data.get("milestones")
    if not isinstance(ms, list):
        errs.append((bad, "milestones must be a list (oldest first)"))
        return errs
    seen: set[str] = set()
    last_version = 0
    for i, m in enumerate(ms):
        where = f"milestones[{i}]"
        if not isinstance(m, dict):
            errs.append((bad, f"{where} must be a mapping"))
            continue
        mid = str(m.get("id") or "").strip()
        if not mid:
            errs.append((bad, f"{where} has no id"))
        elif mid in seen:
            errs.append((bad, f"{where} id {mid!r} is a duplicate"))
        seen.add(mid)
        src = m.get("source")
        if src not in SOURCES:
            errs.append((bad, f"{where} source {src!r} not in {'|'.join(sorted(SOURCES))}"))
        v = m.get("version")
        if not isinstance(v, int) or isinstance(v, bool) or v <= last_version:
            errs.append((bad, f"{where} version {v!r} must be an integer above {last_version}"))
        else:
            last_version = v
    return errs
