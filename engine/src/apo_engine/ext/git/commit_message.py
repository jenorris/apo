"""Commit subject and body for vault git sync (``sync.commit_message_template``)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from apo_engine import config

_PATHS_BODY_MAX = 40
_TOP_FOLDERS_MAX = 3


def _folder_key(path: str) -> str:
    """First two path segments (``areas/threads``), or one if shallow."""
    parts = [p for p in path.replace("\\", "/").split("/") if p and p != "."]
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    if len(parts) == 1:
        return parts[0]
    return "."


def paths_summary_bits(paths: list[str] | tuple[str, ...]) -> dict[str, str]:
    """Mechanical folder summary for commit-message templates."""
    counts: Counter[str] = Counter(_folder_key(p) for p in paths)
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    top = ordered[:_TOP_FOLDERS_MAX]
    folders = ", ".join(name for name, _ in top)
    extra = len(ordered) - len(top)
    if extra > 0:
        folders = f"{folders} +{extra} more" if folders else f"+{extra} more"
    n = str(len(paths))
    return {
        "path_count": n,
        "top_folders": folders,
        "paths_summary": folders,
    }


def paths_body(
    paths: list[str] | tuple[str, ...],
    *,
    max_lines: int = _PATHS_BODY_MAX,
) -> str:
    """Commit body trailer listing changed paths (capped)."""
    lines = [f"- {p}" for p in paths]
    if len(lines) > max_lines:
        rest = len(lines) - max_lines
        lines = lines[:max_lines] + [f"… and {rest} more"]
    return "Paths:\n" + "\n".join(lines)


def format_commit_message(
    template: str,
    *,
    now: datetime | None = None,
    paths: list[str] | tuple[str, ...] = (),
) -> str:
    """Expand time + path placeholders in ``sync.commit_message_template``.

    Known tokens: ``{iso_local}``, ``{iso_utc}``, ``{path_count}``,
    ``{top_folders}``, ``{paths_summary}`` (alias of top_folders).
    Unknown ``{…}`` tokens are left literal.
    """
    tz = config.local_tzinfo()
    dt = now or datetime.now(timezone.utc)
    if dt.tzinfo is None and tz is not None:
        dt = dt.replace(tzinfo=tz)
    local = dt.astimezone(tz)
    iso_local = local.strftime("%Y-%m-%d %H:%M %Z").strip()
    iso_utc = dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    bits = paths_summary_bits(paths)
    msg = (
        template.replace("{iso_local}", iso_local)
        .replace("{iso_utc}", iso_utc)
        .replace("{path_count}", bits["path_count"])
        .replace("{top_folders}", bits["top_folders"])
        .replace("{paths_summary}", bits["paths_summary"])
    )
    return msg.strip() or f"apo: sync {iso_local}"


def commit_message_parts(
    template: str,
    *,
    message: str | None = None,
    paths: list[str] | tuple[str, ...] = (),
    now: datetime | None = None,
) -> tuple[str, str]:
    """Subject (agent message or template) + Paths body trailer."""
    agent = (message or "").strip()
    if agent:
        subject = agent
    else:
        subject = format_commit_message(template, now=now, paths=paths)
    return subject, paths_body(paths)
