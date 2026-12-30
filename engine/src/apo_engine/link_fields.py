"""Replace the exact YAML scalars a link field's values came from.

A move rewrites link fields (``related``, ``supersedes`` …) in other notes. The value
is found by key path in the composed YAML, not by searching the text, so a longer name
(``Harrow Keep``), a sibling key (``title: The Harrow survey``) and comments are never
touched. Quoting style, flow or block lists, and every other byte stay as written.
"""

from __future__ import annotations

import json

import yaml

from apo_engine import fm_path

_STR = "tag:yaml.org,2002:str"
_LINK_KEYS = ("path", "href", "resource", "target", "url")  # as links._coerce reads a mapping item


def _child(node: yaml.Node, key: str) -> yaml.Node | None:
    """Value node for ``key`` in a mapping (the last one wins, as in a YAML load)."""
    if not isinstance(node, yaml.MappingNode):
        return None
    hits = [v for k, v in node.value if isinstance(k, yaml.ScalarNode) and k.value == key]
    return hits[-1] if hits else None


def _step(node: yaml.Node, seg: fm_path.Segment) -> list[yaml.Node]:
    """One ``fm_path.resolve_values`` step over nodes instead of loaded values."""
    items = node.value if isinstance(node, yaml.SequenceNode) else None
    if isinstance(seg, fm_path.MapKey):
        found = [_child(n, seg.key) for n in (items if items is not None else [node])]
        return [n for n in found if n is not None]
    if items is None:
        return []
    if isinstance(seg, fm_path.ListIndex):
        return [items[seg.index]] if 0 <= seg.index < len(items) else []
    out = []
    for n in items:
        v = _child(n, seg.field)
        if isinstance(v, yaml.ScalarNode) and fm_path.loose_eq(v.value, seg.value):
            out.append(n)
    return out


def _link_scalars(node: yaml.Node) -> list[yaml.ScalarNode]:
    """The string scalars under a link field that can hold a link (lists expand)."""
    if isinstance(node, yaml.SequenceNode):
        return [s for n in node.value for s in _link_scalars(n)]
    if isinstance(node, yaml.MappingNode):
        for key in _LINK_KEYS:
            v = _child(node, key)
            if isinstance(v, yaml.ScalarNode) and v.tag == _STR and v.value.strip():
                return [v]
        return []
    return [node] if isinstance(node, yaml.ScalarNode) and node.tag == _STR else []


def _plain_ok(value: str) -> bool:
    """True when ``value`` reads back unchanged as an unquoted scalar, flow lists included."""
    try:
        return "\n" not in value and yaml.safe_load(f"[{value}]") == [value]
    except (yaml.YAMLError, ValueError, OverflowError):
        return False


def _emit(src: str, style: str | None, value: str) -> str:
    """``value`` written the way ``src`` was."""
    if style == "'":
        return "'" + value.replace("'", "''") + "'"
    if style is None and _plain_ok(value):
        return value
    tail = src[len(src.rstrip()):] if style in ("|", ">") else ""  # a block scalar's span holds its line break
    return json.dumps(value, ensure_ascii=False) + tail


def _region(text: str, rel: str) -> tuple[str, int] | None:
    """``(yaml text, offset)``: the fenced frontmatter, or a whole YAML / JSON note."""
    from apo_engine.content import _FRONTMATTER_YAML
    from apo_engine.note_format import is_json_catalog, is_yaml_note

    if is_yaml_note(rel) or is_json_catalog(rel):
        return text, 0
    m = _FRONTMATTER_YAML.match(text)
    return (m.group(1), m.start(1)) if m else None


def replace_values(text: str, rel: str, edits: dict[tuple[str, str], str]) -> tuple[str, list[tuple[str, str]]]:
    """Apply ``{(field path, old value): new value}``; returns ``(new text, edits not found)``.

    Only a scalar at the field's path whose whole value is the old value changes.
    """
    if not edits:
        return text, []
    region = _region(text, rel)
    root = None
    if region is not None:
        try:
            root = yaml.compose(region[0], Loader=yaml.SafeLoader)
        except yaml.YAMLError:
            root = None
    if region is None or root is None:
        return text, list(edits)
    offset = region[1]
    spans: dict[tuple[int, int], str] = {}
    missing: list[tuple[str, str]] = []
    for (field, raw), new in edits.items():
        try:
            nodes = [root]
            for seg in fm_path.split_path(field):
                nodes = [n for cur in nodes for n in _step(cur, seg)]
        except fm_path.FmPathError:
            nodes = []
        hits = [s for n in nodes for s in _link_scalars(n) if s.value.strip() == raw]
        if not hits:
            missing.append((field, raw))
        for s in hits:
            start, end = offset + s.start_mark.index, offset + s.end_mark.index
            spans[(start, end)] = _emit(text[start:end], s.style, new)
    for (start, end), new in sorted(spans.items(), reverse=True):
        text = text[:start] + new + text[end:]
    return text, missing


__all__ = ["replace_values"]
