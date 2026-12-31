"""``flaws[]``: the structured corpus-quality items any write or read reply may carry.

Core vocabulary shared by every extension that reports flaws (lint, OKF, Mermaid,
skill contract). On the wire they become ``hints[]`` (D25, :mod:`apo_engine.hints`). Channel split: ``tip`` = habits · ``warning`` = ops ·
``flaws`` = corpus quality. See docs/library-scribe.md.
"""

from __future__ import annotations

import contextlib
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from typing import Any, Iterator, Literal

Remediation = Literal["auto", "llm", "human"]
Severity = Literal["info", "warn", "error"]


@dataclass
class Flaw:
    code: str
    severity: Severity
    path: str
    message: str
    evidence: dict[str, Any] = field(default_factory=dict)
    remediation: Remediation = "llm"
    suggested_op: dict[str, Any] | None = None
    vault: str | None = None
    status: str | None = None  # e.g. "fixed"

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        if out.get("suggested_op") is None:
            del out["suggested_op"]
        if out.get("vault") is None:
            del out["vault"]
        if out.get("status") is None:
            del out["status"]
        return out


def suggest_fields(path: str, *, values: dict[str, Any] | None = None, needs: list[str] | None = None) -> dict[str, Any]:
    """``suggested_op`` that sets frontmatter: an ``edit_note`` call without its ``if_match``.

    ``values`` are known and go in ``frontmatter_patch`` as they are. ``needs`` names keys the
    caller must write a value for. They are listed apart because a null in a merge patch
    deletes the key, so an unfilled suggestion must not look like a finished call.
    """
    op: dict[str, Any] = {"tool": "edit_note", "path": path}
    if values:
        op["frontmatter_patch"] = dict(values)
    if needs:
        op["needs"] = {"frontmatter_patch": list(needs)}
    return op


def extract_flaws_metrics(result: Any) -> dict[str, int]:
    """Flags for tool-metrics from a tool result dict."""
    if not isinstance(result, dict):
        return {}
    flaws = result.get("flaws")
    if not isinstance(flaws, list) or not flaws:
        return {}
    emitted = 0
    auto_fixed = 0
    for f in flaws:
        if not isinstance(f, dict):
            continue
        emitted += 1
        if f.get("status") == "fixed":
            auto_fixed += 1
    return {
        "flaws_emitted": emitted,
        "flaws_auto_fixed": auto_fixed,
    }


# Tool metrics count flaws, but a reply leaves its tool with ``hints`` instead (D25: capped,
# and mixed with tips). ``hints.finalize`` therefore counts them into the caller's dict.
_metrics_sink: ContextVar[dict[str, int] | None] = ContextVar("apo_flaws_metrics", default=None)


@contextlib.contextmanager
def collect_flaws_metrics() -> Iterator[dict[str, int]]:
    """Collect the flaw counts of the reply finalized inside this block."""
    sink: dict[str, int] = {}
    token = _metrics_sink.set(sink)
    try:
        yield sink
    finally:
        _metrics_sink.reset(token)


def record_flaws_metrics(reply: Any) -> None:
    """Hand ``reply``'s flaw counts to the enclosing :func:`collect_flaws_metrics`, if any."""
    sink = _metrics_sink.get()
    if sink is not None:
        sink.update(extract_flaws_metrics(reply))
