"""Repair frontmatter whose only problem is an unquoted ``: `` or `` #`` in a value.

Core write correctness, not lint: without it a title such as ``Re: budget`` makes the
YAML invalid and the note's properties are lost. Applied only when the quoted
result parses and reads back exactly as written.
"""

from __future__ import annotations

import re


_FM_PLAIN_KV_RE = re.compile(r"^([A-Za-z_][\w-]*):[ \t]+(.+?)[ \t]*$")


def _fm_block(content: str) -> tuple[int, int] | None:
    """(first, end) line indexes of the frontmatter body, between the --- fences."""
    lines = content.split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            return 1, i
    return None


def _fm_parses(text: str) -> bool:
    import yaml

    try:
        yaml.safe_load(text)
        return True
    except yaml.YAMLError:
        return False


def _quote_plain(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def apply_invalid_yaml_fix(content: str) -> str:
    """Quote top-level plain values that hold ': ' or ' #' when that alone makes the frontmatter valid.

    Applied only if the result parses and each quoted value reads back
    exactly as written; any other YAML error is left for a person.
    """
    import yaml

    span = _fm_block(content)
    if not span:
        return content
    lines = content.split("\n")
    a, b = span
    fm = "\n".join(lines[a:b])
    if _fm_parses(fm):
        return content
    fixed, quoted = list(lines), {}
    for i in range(a, b):
        m = _FM_PLAIN_KV_RE.match(lines[i])
        if not m:
            continue
        key, val = m.group(1), m.group(2)
        if val[0] in "\"'[{|>&*!%@`" or (": " not in val and " #" not in val):
            continue
        fixed[i] = f"{key}: {_quote_plain(val)}"
        quoted[key] = val
    new_fm = "\n".join(fixed[a:b])
    if not quoted or not _fm_parses(new_fm):
        return content
    data = yaml.safe_load(new_fm) or {}
    if any(data.get(k) != v for k, v in quoted.items()):
        return content
    return "\n".join(fixed)
