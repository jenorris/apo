"""Shape check for markdown notes before ``write_note`` stores them.

Agents (small models above all) often put a note's properties in the wrong place:
key lines with no ``---`` fence, a fence that never closes, a ```yaml block, literal
``\\n`` escapes, or a fence inside ``content=`` next to ``frontmatter=``. Downstream,
OKF stamping then writes a fresh fence on top and the intended properties end up as
body text, behind an ``ok: true`` reply.

:func:`shape_note` repairs the shapes whose intent is unambiguous and raises
:class:`ShapeError` (with the args to retry) for the rest.
"""

from __future__ import annotations

import re
from typing import Any

import yaml

# Keys that mark unfenced top lines as intended frontmatter. Lowercase only, so a
# meeting note that opens with "Date: …" / "Attendees: …" is left alone.
_PROPERTY_KEYS = frozenset(
    {"title", "type", "okf_type", "status", "tags", "description", "timestamp", "aliases"}
)
_KEY_LINE_RE = re.compile(r"^([a-z_][a-z0-9_-]*):(?: |$)")
_YAML_BLOCK_RE = re.compile(r"\A```ya?ml[ \t]*\n(.*?)\n```[ \t]*(?:\n|\Z)", re.S)
_WRAPPER_KEYS = frozenset({"properties", "frontmatter"})
_RETRY = "Retry with frontmatter={...} for the properties and content= for the markdown body only."


class ShapeError(Exception):
    def __init__(self, code: str, message: str, **extra: Any):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra


def _mapping(text: str) -> dict | None:
    from .frontmatter_repair import _fm_parses, apply_invalid_yaml_fix

    if not _fm_parses(text):
        fixed = apply_invalid_yaml_fix(f"---\n{text}\n---\n")
        text = fixed[4:-5] if fixed.startswith("---\n") else text
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def _split_fence(content: str) -> tuple[str, str] | None:
    """``(yaml_text, body)`` for content that opens with a closed ``---`` fence, else None."""
    lines = content.split("\n")
    for i in range(1, len(lines)):
        if lines[i].rstrip() in ("---", "..."):
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1:]).lstrip("\n")
    return None


def _unfenced_properties(content: str) -> dict | None:
    head: list[str] = []
    for line in content.split("\n"):
        if not line.strip():
            break
        head.append(line)
    if len(head) < 2 or not all(_KEY_LINE_RE.match(ln) for ln in head):
        return None
    if not {_KEY_LINE_RE.match(ln).group(1) for ln in head} & _PROPERTY_KEYS:
        return None
    return _mapping("\n".join(head))


def shape_note(
    content: str | None, frontmatter: Any
) -> tuple[str | None, dict | None, list[str]]:
    """Return ``(content, frontmatter, fixes)``; raise :class:`ShapeError` on an unclear shape."""
    fixes: list[str] = []

    if isinstance(frontmatter, str):
        parsed = _mapping(frontmatter)
        if parsed is None:
            raise ShapeError("invalid_frontmatter", f"frontmatter= is not a YAML mapping. {_RETRY}")
        frontmatter = parsed
        fixes.append("parsed frontmatter= string as YAML")
    if isinstance(frontmatter, dict) and len(frontmatter) == 1:
        (key, inner), = frontmatter.items()
        if key in _WRAPPER_KEYS and isinstance(inner, dict):
            frontmatter = inner
            fixes.append(f"unwrapped frontmatter.{key}")

    if content is None:
        return content, frontmatter, fixes

    if "\n" not in content and content.count("\\n") >= 2:
        content = content.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", "\t")
        fixes.append("decoded literal \\n escapes")

    stripped = content.lstrip()
    if stripped != content and stripped.startswith(("---", "```")):
        content = stripped
        fixes.append("removed blank lines before the frontmatter fence")

    m = _YAML_BLOCK_RE.match(content)
    if m and _mapping(m.group(1)) is not None:
        content = f"---\n{m.group(1)}\n---\n\n" + content[m.end():].lstrip("\n")
        fixes.append("converted a ```yaml block to a --- frontmatter fence")

    if content.startswith("---\n") or content == "---":
        split = _split_fence(content)
        if split is None:
            raise ShapeError(
                "frontmatter_unclosed",
                "content opens a frontmatter fence (---) but never closes it, so the "
                f"properties would be stored as body text. {_RETRY}",
            )
        if frontmatter is not None:
            fence_yaml, body = split
            fence = _mapping(fence_yaml)
            if fence is None:
                raise ShapeError(
                    "invalid_frontmatter",
                    f"the --- fence in content= is not a YAML mapping. {_RETRY}",
                )
            clash = sorted(k for k in fence if k in frontmatter and fence[k] != frontmatter[k])
            if clash:
                raise ShapeError(
                    "frontmatter_conflict",
                    f"content= has its own --- fence and it disagrees with frontmatter= on "
                    f"{clash}. {_RETRY}",
                    conflicting_keys=clash,
                )
            frontmatter = {**fence, **frontmatter}
            content = body
            fixes.append("merged the --- fence in content= into frontmatter=")
        return content, frontmatter, fixes

    props = _unfenced_properties(content)
    if props is not None:
        body = content.split("\n\n", 1)[1].lstrip("\n") if "\n\n" in content else ""
        raise ShapeError(
            "frontmatter_unfenced",
            f"the first lines of content= look like properties ({', '.join(props)}) but have "
            f"no --- fence, so they would be stored as body text. {_RETRY}",
            suggested_frontmatter={**props, **(frontmatter or {})},
            suggested_content=body[:400],
        )
    return content, frontmatter, fixes


def frontmatter_keys(text: str) -> list[str]:
    """Top-level keys of the note's frontmatter fence, in file order ([] when none)."""
    if not text.startswith("---\n"):
        return []
    split = _split_fence(text)
    data = _mapping(split[0]) if split else None
    return list(data) if data else []
