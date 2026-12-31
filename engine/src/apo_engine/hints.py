"""``hints[]``: the one place a reply tells the agent what the vault needs next (D25).

Mission: Apo notices; the agent decides; the files stay the truth. A hint names
its evidence (``why``) and, when there is one, a ready-to-run call
(``suggested_op``). It can always be ignored.

Shape (every key but ``code``/``why`` optional)::

    {"code": "archive.eligible", "why": "status: done for 94 days ...",
     "confidence": "high", "suggested_op": {...}, "source": "lint",
     "path": "areas/x.md", "status": "fixed", "matches": [...]}

``confidence`` defaults to ``medium`` and ``source`` to ``core``; a reply omits
either when it has its default value.

Engine code keeps producing its working vocabulary (``tip``, ``flaws``,
``suggestions``, ``hint``); :func:`finalize` turns it into ``hints`` at the reply
boundary (every MCP tool and ``apo-local``), adds each loaded extension's
``hints(ctx)``, ranks, de-duplicates and caps, and removes the old keys.

Cap: ``APO_HINTS_MAX`` actionable hints per reply (default 3; ``0`` = no cap),
with ``hints_more`` counting the rest. Hints Apo already applied (``status:
fixed``) do not count against the cap and are never dropped. List replies
(``vault(action=lint)``) are not capped: they page.
"""

from __future__ import annotations

import os
from typing import Any

from apo_engine import extensions as apo_extensions
from apo_engine import flaws as apo_flaws

LEGACY_KEYS = ("tip", "flaws", "flaws_total", "suggestions", "hint")
_CONFIDENCE = {"high": 0, "medium": 1, "low": 2}
# Omitted on the wire when equal (H3 reply-byte budget): absent confidence = medium, absent source = core.
_DEFAULTS = {"confidence": "medium", "source": "core"}
_NO = object()
_SEVERITY_CONFIDENCE = {"error": "high", "warn": "high", "info": "medium"}
# Flaw code prefix -> the extension that reports it (flaws were lint's vocabulary).
_FLAW_SOURCE = (
    ("okf.", "okf"),
    ("type.", "okf"),
    ("field.computed", "okf"),
    ("history.", "history"),
    ("mermaid.", "mermaid"),
)


def cap() -> int:
    raw = (os.environ.get("APO_HINTS_MAX") or "").strip()
    try:
        return max(0, int(raw)) if raw else 3
    except ValueError:
        return 3


def _flaw_source(code: str) -> str:
    for prefix, source in _FLAW_SOURCE:
        if code.startswith(prefix):
            return source
    return "lint"


def from_flaw(flaw: dict[str, Any]) -> dict[str, Any]:
    code = str(flaw.get("code") or "flaw")
    h: dict[str, Any] = {
        "code": code,
        "why": str(flaw.get("message") or code),
        "confidence": _SEVERITY_CONFIDENCE.get(str(flaw.get("severity") or ""), "medium"),
        "source": _flaw_source(code),
    }
    if flaw.get("path"):
        h["path"] = flaw["path"]
    if flaw.get("status"):
        h["status"] = flaw["status"]
    elif flaw.get("suggested_op"):
        h["suggested_op"] = flaw["suggested_op"]
    return h


def _did_you_mean(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Near matches inside a note (headings, table columns): one hint per kind, so the cap
    never drops a candidate. ``matches`` keeps the producer's fields, best first."""
    kinds: dict[str, list[dict[str, Any]]] = {}
    for m in matches:
        kinds.setdefault("heading" if "heading" in m else "column" if "candidates" in m else "match", []).append(m)
    why = {"heading": "close headings in this note", "column": "existing columns closest to each incoming one",
           "match": "close matches in this note"}
    return [{"code": f"{kind}.did_you_mean", "why": why[kind], "confidence": "high", "source": "core", "matches": ms}
            for kind, ms in kinds.items()]


def _from_legacy(reply: dict[str, Any], tool: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for f in reply.get("flaws") or []:
        if isinstance(f, dict):
            out.append(from_flaw(f))
    suggestions = reply.get("suggestions") or []
    out.extend(_did_you_mean([s for s in suggestions if isinstance(s, dict)]))
    for s in suggestions:
        if not isinstance(s, str):
            continue
        out.append({
            "code": "path.did_you_mean",
            "why": f"a note matching the name exists: {s}",
            "confidence": "high",
            "suggested_op": {"tool": "read_note", "path": s},
            "source": "core",
        })
    if reply.get("hint"):
        out.append({"code": "query.hint", "why": str(reply["hint"]), "confidence": "high", "source": "core"})
    if reply.get("tip"):
        out.append({"code": "core.tip", "why": str(reply["tip"]), "confidence": "medium", "source": "core"})
    return out


def _rank_key(h: dict[str, Any], order: dict[str, int]) -> tuple:
    return (_CONFIDENCE.get(str(h.get("confidence")), 3), order.get(str(h.get("source")), 99), str(h.get("code")))


def _compact(h: dict[str, Any]) -> dict[str, Any]:
    """Drop fields at their default (confidence medium, source core): reply bytes, not meaning."""
    return {k: v for k, v in h.items() if _DEFAULTS.get(k, _NO) != v}


def finalize(reply: Any, *, tool: str, capped: bool = True) -> Any:
    """Turn a reply's working keys into ranked, capped ``hints``; add extension hints."""
    if not isinstance(reply, dict):
        return reply
    hints = _from_legacy(reply, tool)
    apo_flaws.record_flaws_metrics(reply)  # before the cap and the merge with other hints
    total = reply.get("flaws_total")
    ctx = {"tool": tool, "reply": reply, "path": reply.get("path"), "vault": reply.get("vault")}
    for ext in apo_extensions.registry():
        try:
            hints.extend(ext.hints(ctx) or [])
        except Exception:  # noqa: BLE001 - a hint must never break the reply it rides on
            apo_extensions.logger.exception("extension %s failed to build hints", ext.name)
    for k in LEGACY_KEYS:
        reply.pop(k, None)
    if not hints:
        return reply
    seen: set[tuple] = set()
    unique = []
    own = reply.get("path")
    for h in hints:
        if own and h.get("path") == own:
            h = {k: v for k, v in h.items() if k != "path"}  # the reply already names it
        key = (h.get("code"), h.get("path"), h.get("why"))
        if key not in seen:
            seen.add(key)
            unique.append(h)
    order = {"core": 0, **{name: i + 1 for i, name in enumerate(apo_extensions.registry().names())}}
    fixed = [h for h in unique if h.get("status") == "fixed"]
    open_ = sorted((h for h in unique if h.get("status") != "fixed"), key=lambda h: _rank_key(h, order))
    limit = cap() if capped else 0
    if limit and len(open_) > limit:
        reply["hints_more"] = len(open_) - limit
        open_ = open_[:limit]
    reply["hints"] = [_compact(h) for h in open_ + fixed]
    if total is not None and not capped:
        reply["hints_total"] = total
    return reply
