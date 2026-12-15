"""Corpus lint detectors — structured ``flaws[]`` for library-scribe.

Channel split (normative): ``tip`` = habits · ``warning`` = ops · ``flaws`` = corpus quality.
See docs/library-scribe.md.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Literal

from . import vaults as vault_reg
from .atomic_io import atomic_write_text, rewrite_note_locked
from .links import split_wikilink

Remediation = Literal["auto", "llm", "human"]
Severity = Literal["info", "warn", "error"]

_CALLOUT_RE = re.compile(r"^>\s*\[!", re.M)
_WIKILINK_RE = re.compile(r"\[\[([^\]]+?)\]\]")
_VAULT_PREFIX_RE = re.compile(r"^([a-zA-Z0-9][a-zA-Z0-9_-]{0,63}):(?!/)(.+)$")
# Prose mentions of a skill by name — either backticked ("`foo` skill") or bare
# ("the foo skill") — the two shapes actually used across this vault's skills
# and Hermes skill docs. Deliberately narrow to avoid false positives on
# ordinary sentences containing the word "skill".
_SKILL_MENTION_RE = re.compile(
    r"`([a-z0-9][a-z0-9._-]{1,63})`\s+skill\b"
    r"|\bthe\s+([A-Za-z][A-Za-z0-9._-]{1,63})\s+skill\b",
)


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


def flaws_from_okf(
    okf_result: Any,
    *,
    path: str,
    vault: str = "",
) -> list[dict[str, Any]]:
    """Map soft OKF violations / leftover soft warnings into structured flaws.

    Hard rejects stay ``ok: false`` — callers should not invoke this on hard fail.
    Dual-emit: keep prose ``warnings`` on the response; also emit ``flaws``.
    """
    if not getattr(okf_result, "ok", True):
        return []
    enf = getattr(okf_result, "enforcement", "off") or "off"
    flaws: list[Flaw] = []
    violations = list(getattr(okf_result, "violations", None) or [])
    # Compat: recover from prose warnings when soft path cleared violations.
    if not violations:
        for w in getattr(okf_result, "warnings", None) or []:
            m = re.match(r"missing (\S+)", str(w))
            if m:
                violations.append({"field": m.group(1), "expected": "non-empty"})
    for v in violations:
        if not isinstance(v, dict):
            continue
        fld = str(v.get("field") or "").strip()
        if not fld:
            continue
        expected = str(v.get("expected") or "non-empty")
        is_type_mismatch = (
            fld in ("okf_type", "type")
            and expected not in ("non-empty", "")
            and not expected.startswith("ISO")
        )
        code = "okf.type_mismatch" if is_type_mismatch else "okf.missing_field"
        rem: Remediation = "human" if is_type_mismatch and enf == "hard" else "llm"
        suggested = {
            "tool": "patch_note",
            "ops": [{"op": "set_field", "field": fld, "value": None}],
        }
        msg = (
            f"okf_type mismatch (expected {expected})"
            if is_type_mismatch
            else f"missing {fld} (expected {expected})"
        )
        flaws.append(
            Flaw(
                code=code,
                severity="warn",
                path=path,
                vault=vault or None,
                evidence={"field": fld, "expected": expected},
                remediation=rem,
                suggested_op=suggested,
                message=msg,
            )
        )
    return [f.as_dict() for f in flaws]


def flaws_from_okf_report(
    report: Any,
    *,
    path: str,
    vault: str = "",
) -> list[dict[str, Any]]:
    """Map a read-only ``okf.validate_concept`` report into structured flaws.

    Same codes as the write path (``okf.missing_field``) so an agent remediates
    lint findings and post-write findings with one habit; structural clauses
    that the write path stamps away get their own codes (``okf.missing_frontmatter``,
    ``okf.reserved_frontmatter``).
    """
    flaws: list[Flaw] = []
    enf = getattr(report, "enforcement", "off") or "off"
    for v in getattr(report, "violations", None) or []:
        if not isinstance(v, dict):
            continue
        fld = str(v.get("field") or "").strip()
        expected = str(v.get("expected") or "non-empty")
        if not fld:
            continue
        if fld == "frontmatter":
            if expected == "absent":
                flaws.append(
                    Flaw(
                        code="okf.reserved_frontmatter",
                        severity="warn",
                        path=path,
                        vault=vault or None,
                        evidence={"enforcement": enf},
                        remediation="human",
                        message="reserved path carries concept frontmatter (expected none)",
                    )
                )
            else:
                flaws.append(
                    Flaw(
                        code="okf.missing_frontmatter",
                        severity="warn",
                        path=path,
                        vault=vault or None,
                        evidence={"enforcement": enf},
                        remediation="llm",
                        suggested_op={
                            "tool": "patch_note",
                            "ops": [{"op": "set_field", "field": "okf_type", "value": None}],
                        },
                        message="no frontmatter; any Apo write stamps the concept fields",
                    )
                )
            continue
        flaws.append(
            Flaw(
                code="okf.missing_field",
                severity="error" if enf == "hard" else "warn",
                path=path,
                vault=vault or None,
                evidence={"field": fld, "expected": expected, "enforcement": enf},
                remediation="llm",
                suggested_op={
                    "tool": "patch_note",
                    "ops": [{"op": "set_field", "field": fld, "value": None}],
                },
                message=f"missing {fld} (expected {expected})",
            )
        )
    return [f.as_dict() for f in flaws]


def detect_okf(
    content: str,
    *,
    path: str,
    vault_root: Path,
    vault: str = "",
) -> list[dict[str, Any]]:
    """Producer-profile OKF conformance for one note (read-only; no stamping).

    No-op when the vault has no OKF contract, the path is not a note, or the
    path is a contract schema. Mirrors ``apo-engine okf validate`` so MCP
    ``vault(lint)`` and the CLI report the same corpus.
    """
    from apo_engine import okf
    from apo_engine.note_format import is_contract_schema_path, is_json_catalog, is_note_path

    rel = (path or "").replace("\\", "/").lstrip("/")
    if not rel or not is_note_path(rel) or is_json_catalog(rel) or is_contract_schema_path(rel):
        return []
    if okf.get_contract(vault_root) is None:
        return []
    report = okf.validate_concept(
        vault_root=vault_root, rel_path=rel, content=content, profile="apo"
    )
    return flaws_from_okf_report(report, path=rel, vault=vault)


def contract_flaws(vault_root: Path, *, vault: str = "") -> list[Flaw]:
    """Contract-file findings: unreadable YAML and shape drift the engine ignores."""
    from apo_engine import vault_contracts

    out: list[Flaw] = []
    for cid, entry in vault_contracts.discover_contracts(vault_root).items():
        rel = str(entry.get("path") or "")
        if entry.get("legacy_name"):
            out.append(Flaw(code="contract.legacy_name", severity="info", path=rel, vault=vault or None,
                            evidence={"contract": cid}, remediation="human",
                            message=f"{cid}: the file is a contract, not a schema; 0.45 reads {cid}.yaml first. "
                                    "Rename with: apo-engine contracts migrate --apply"))
        if entry.get("duplicate"):
            out.append(Flaw(code="contract.duplicate", severity="warn", path=rel, vault=vault or None,
                            evidence={"contract": cid, "ignored": entry["duplicate"]}, remediation="human",
                            message=f"{cid}: {rel} is used and {entry['duplicate']} is ignored; delete one"))
        if not entry.get("ok", True):
            out.append(
                Flaw(
                    code="contract.unreadable",
                    severity="error",
                    path=rel,
                    vault=vault or None,
                    evidence={"contract": cid, "error": str(entry.get("error") or "")},
                    remediation="human",
                    message=f"{cid}: {entry.get('error')}; engine treats this contract as absent",
                )
            )
            continue
        for w in entry.get("warnings") or []:
            out.append(
                Flaw(
                    code=str(w.get("code") or "contract.invalid_shape"),
                    severity="warn",
                    path=rel,
                    vault=vault or None,
                    evidence={"contract": cid, "field": str(w.get("field") or "")},
                    remediation="human",
                    message=f"{cid}: {w.get('message')}",
                )
            )
    return out


_HTML_BLOCK_RE = re.compile(
    r"^ {0,3}</?(address|article|aside|blockquote|center|details|div|dl|fieldset|figcaption|figure|"
    r"footer|form|h[1-6]|header|hr|iframe|li|main|nav|ol|p|section|summary|table|tbody|td|tfoot|th|"
    r"thead|tr|ul)(?:[\s/>]|$)",
    re.IGNORECASE,
)
_HTML_RAW_RE = re.compile(r"^ {0,3}<(pre|script|style|textarea)(?:[\s>]|$)", re.IGNORECASE)


def verbatim_regions(lines: list[str]) -> list[int]:
    """Per line: 0 = Markdown, else an id shared by the lines of one verbatim block.

    Verbatim blocks are content whose whitespace and ``#`` lines are not Markdown
    structure: fenced code, HTML comments, CommonMark HTML blocks (a block-level
    tag up to the next blank line; ``<pre>``/``<script>``/``<style>`` up to their
    closing tag), and ``$$`` display math. Write-time fixers leave them alone.
    """
    out = [0] * len(lines)
    rid = 0
    i = 0
    n = len(lines)
    while i < n:
        ln = lines[i]
        s = ln.strip()
        end: int | None = None
        m = _FENCE_OPEN_RE.match(ln)
        if m:
            fence = m.group(1)
            j = i + 1
            while j < n:
                c = lines[j].strip()
                if c and set(c) == {fence[0]} and len(c) >= len(fence):
                    break
                j += 1
            end = min(j, n - 1)
        elif s.startswith("<!--"):
            j = i
            while j < n and "-->" not in (lines[j][lines[j].find("<!--") + 4:] if j == i else lines[j]):
                j += 1
            end = min(j, n - 1)
        elif _HTML_RAW_RE.match(ln):
            tag = _HTML_RAW_RE.match(ln).group(1).lower()
            j = i
            while j < n and f"</{tag}" not in lines[j].lower():
                j += 1
            end = min(j, n - 1)
        elif _HTML_BLOCK_RE.match(ln):
            # Up to the next blank line; inside a list item, also up to the first
            # line indented less than the tag (the item ends there).
            indent = len(ln) - len(ln.lstrip(" "))
            j = i
            while j + 1 < n and lines[j + 1].strip() and (
                indent == 0 or len(lines[j + 1]) - len(lines[j + 1].lstrip(" ")) >= indent
            ):
                j += 1
            end = j
        elif s.startswith("$$") and (s == "$$" or "$$" not in s[2:]):
            # Display math opens on a line with no second $$ ("$$x$$ text" is inline).
            # It runs to the line ending in $$; with no closer, to the next blank line.
            j = i + 1
            while j < n and lines[j].strip() and not lines[j].strip().endswith("$$"):
                j += 1
            if j >= n or not lines[j].strip():
                j -= 1
            end = min(j, n - 1)
        if end is None:
            i += 1
            continue
        rid += 1
        for k in range(i, end + 1):
            out[k] = rid
        i = end + 1
    return out


def _is_hard_break(lines: list[str], i: int) -> bool:
    """Two or more trailing spaces before more paragraph text: a CommonMark hard break."""
    ln = lines[i]
    body = ln.rstrip(" ")
    if not body.strip() or len(ln) - len(body) < 2 or body != body.rstrip(" \t"):
        return False
    if _ATX_HEADING_RE.match(ln) or body.lstrip().startswith("|"):
        return False  # headings and table rows have no hard breaks
    if i + 1 >= len(lines):
        return False
    nxt = lines[i + 1]
    # Only a following paragraph line continues the break: a heading, fence, list
    # item, table row or HTML/math block starts a new block (and block_spacing may
    # put a blank line there, which would leave these spaces dangling).
    return bool(nxt.strip()) and not (
        _ATX_HEADING_RE.match(nxt)
        or _FENCE_OPEN_RE.match(nxt)
        or _LIST_ITEM_START_RE.match(nxt)
        or nxt.lstrip().startswith(("|", "<", "$$"))
    )


_LIST_ITEM_START_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")


def _trailing_ws_keep(lines: list[str]) -> list[bool]:
    regions = verbatim_regions(lines)
    fm_end = _frontmatter_end(lines)  # frontmatter is YAML: no hard breaks there
    return [bool(regions[i]) or (i >= fm_end and _is_hard_break(lines, i)) for i in range(len(lines))]


def _trailing_ws_lines(content: str) -> list[int]:
    bad: list[int] = []
    lines = content.splitlines()
    keep = _trailing_ws_keep(lines)
    for i, line in enumerate(lines, 1):
        if line != line.rstrip(" \t") and not keep[i - 1]:
            bad.append(i)
    if content and not content.endswith("\n"):
        bad.append(len(lines) or 1)
    return bad


def detect_trailing_ws(
    content: str,
    *,
    path: str,
    vault: str = "",
) -> list[Flaw]:
    lines = _trailing_ws_lines(content)
    if not lines:
        return []
    return [
        Flaw(
            code="format.trailing_ws",
            severity="info",
            path=path,
            vault=vault or None,
            evidence={"lines": lines[:20], "line_count": len(lines)},
            remediation="auto",
            message="trailing whitespace or missing final newline",
        )
    ]


def apply_trailing_ws_fix(content: str) -> str:
    """Strip trailing spaces/tabs per line; ensure a final newline when non-empty.

    Lines in verbatim blocks (fenced code, HTML, ``$$`` math) and two-space hard
    line breaks are kept: stripping them changes what the note renders.
    """
    if not content:
        return content
    lines = content.splitlines()
    keep = _trailing_ws_keep(lines)
    # Verbatim blocks (code, HTML, math) and hard line breaks keep their spaces.
    fixed = "\n".join(line if keep[i] else line.rstrip(" \t") for i, line in enumerate(lines))
    if content.endswith("\n") or lines:
        fixed += "\n"
    return fixed


_ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")


def _frontmatter_end(lines: list[str]) -> int:
    """Index of the first line after a leading ``---`` frontmatter block (0 if none)."""
    if not lines or lines[0].strip() != "---":
        return 0
    for j in range(1, len(lines)):
        if lines[j].strip() in ("---", "..."):
            return j + 1
    return 0


def _is_indented_code(line: str) -> bool:
    return line.startswith("    ") or line.startswith("\t")


def apply_block_spacing_fix(content: str) -> str:
    """One blank line around ATX headings, no runs of blank lines, none at EOF.

    Purely cosmetic in CommonMark: blank lines around a heading and the length
    of a blank run never change the rendered output. Fenced code, HTML comments
    and blocks, ``$$`` math, frontmatter, and blank runs inside indented code
    blocks are left exactly as they are (a ``#`` line there is not a heading).
    Paragraph/list boundaries are not touched (a list may legitimately follow a
    paragraph directly).
    """
    if not content:
        return content
    had_nl = content.endswith("\n")
    lines = content.split("\n")
    if had_nl:
        lines.pop()
    start = _frontmatter_end(lines)
    out = lines[:start]

    body = lines[start:]
    regions = verbatim_regions(body)
    pending: list[str] = []  # blank lines waiting for the next block
    prev: str | None = None  # last emitted non-blank line in the body
    prev_heading = False
    for i, ln in enumerate(body):
        rid = regions[i]
        if rid and i > 0 and regions[i - 1] == rid:
            # Inside a verbatim block (code, HTML, math): every line as written.
            out.extend(pending)
            pending = []
            out.append(ln)
            prev, prev_heading = ln, False
            continue
        if not ln.strip():
            pending.append(ln)
            continue
        heading = not rid and bool(_ATX_HEADING_RE.match(ln))
        if prev is None:
            gap = pending[:1]
        elif pending and len(pending) > 1 and _is_indented_code(prev) and _is_indented_code(ln):
            gap = pending  # blank lines inside an indented code block are content
        elif heading or prev_heading:
            gap = pending[:1] or [""]
        else:
            gap = pending[:1]
        out.extend(gap)
        pending = []
        out.append(ln)
        prev, prev_heading = ln, heading
    # Blank lines at EOF are dropped; an unclosed verbatim block keeps them as content.
    if body and regions[-1] and pending:
        out.extend(pending)
    fixed = "\n".join(out)
    return fixed + "\n" if had_nl else fixed  # the final newline is trailing_ws's job


def detect_block_spacing(
    content: str,
    *,
    path: str,
    vault: str = "",
) -> list[Flaw]:
    if not path.lower().endswith(".md"):
        return []
    if apply_block_spacing_fix(content) == content:
        return []
    return [
        Flaw(
            code="format.block_spacing",
            severity="info",
            path=path,
            vault=vault or None,
            remediation="auto",
            message="headings need one blank line before and after; runs of blank lines collapse to one",
        )
    ]


def _outside_fences(lines: list[str]):
    """Yield (index, line) for lines outside fenced code blocks."""
    fence = None
    for i, ln in enumerate(lines):
        m = _FENCE_OPEN_RE.match(ln)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        yield i, ln


_DOUBLE_PIPE_RE = re.compile(r"^(\s*)\|\|")


def _double_pipe_tables(lines: list[str]) -> list[tuple[int, int]]:
    """(start, end) index spans of tables whose every row starts with ``||``."""
    spans, i, outside = [], 0, dict(_outside_fences(lines))
    while i < len(lines):
        if i in outside and lines[i].lstrip().startswith("|"):
            j = i
            while j < len(lines) and j in outside and lines[j].lstrip().startswith("|"):
                j += 1
            rows = lines[i:j]
            if len(rows) >= 2 and all(_DOUBLE_PIPE_RE.match(r) for r in rows):
                spans.append((i, j))
            i = j
        else:
            i += 1
    return spans


def detect_double_pipe(content: str, *, path: str, vault: str = "") -> list[Flaw]:
    if not path.lower().endswith(".md"):
        return []
    spans = _double_pipe_tables(content.split("\n"))
    if not spans:
        return []
    return [Flaw(code="table.double_pipe", severity="info", path=path, vault=vault or None,
                 evidence={"lines": [a + 1 for a, _ in spans][:20]}, remediation="auto",
                 message="table rows start with '||', which adds an empty first column")]


def apply_double_pipe_fix(content: str) -> str:
    lines = content.split("\n")
    for a, b in _double_pipe_tables(lines):
        for k in range(a, b):
            lines[k] = _DOUBLE_PIPE_RE.sub(r"\1|", lines[k], count=1)
    return "\n".join(lines)


_WIKI_MD_RE = re.compile(r"\[\[([^\]\[|#:]+?)\.md((?:#[^\]|]*)?(?:\|[^\]]*)?)\]\]")
_CODE_SPAN_RE = re.compile(r"(`+)(?:(?!\1).)+?\1")


def _fix_wiki_md_line(line: str) -> str:
    out, pos = [], 0
    for m in _CODE_SPAN_RE.finditer(line):
        out.append(_WIKI_MD_RE.sub(r"[[\1\2]]", line[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_WIKI_MD_RE.sub(r"[[\1\2]]", line[pos:]))
    return "".join(out)


def apply_wikilink_md_fix(content: str) -> str:
    lines = content.split("\n")
    for i, ln in list(_outside_fences(lines)):
        if "[[" in ln and ".md" in ln:
            lines[i] = _fix_wiki_md_line(ln)
    return "\n".join(lines)


def detect_wikilink_md(content: str, *, path: str, vault: str = "") -> list[Flaw]:
    if not path.lower().endswith(".md") or "[[" not in content:
        return []
    lines = content.split("\n")
    bad = [i + 1 for i, ln in _outside_fences(lines) if "[[" in ln and _fix_wiki_md_line(ln) != ln]
    if not bad:
        return []
    return [Flaw(code="link.wikilink_md_suffix", severity="info", path=path, vault=vault or None,
                 evidence={"lines": bad[:20]}, remediation="auto",
                 message="wikilinks name notes without '.md': [[a/b]] not [[a/b.md]]")]


def detect_dated_lists(content: str, *, path: str, vault: str = "") -> list[Flaw]:
    """Dated lists with items out of order, or with dates written two ways (flag only)."""
    if not path.lower().endswith(".md"):
        return []
    from apo_engine.list_items import date_style, dated_lists, iter_lists

    lines = content.split("\n")
    flaws = []
    for d in dated_lists(lines):
        if d["out_of_order"]:
            order = d["order"].replace("_", " ")
            flaws.append(Flaw(code="list.dated_order", severity="warn", path=path, vault=vault or None,
                              evidence={"lines": [d["first"], d["last"]], "order": d["order"],
                                        "out_of_order": d["out_of_order"]},
                              message=f"dated {d['kind']} at lines {d['first']}-{d['last']} runs {order}, "
                                      f"but line(s) {', '.join(map(str, d['out_of_order']))} are out of order"))
    for kind, first, last, items, _ in iter_lists(lines, 1, len(lines)):
        styles = {st for st in (date_style("\n".join(it)) for it in items) if st}
        if len(styles) > 1:
            flaws.append(Flaw(code="list.date_format_mixed", severity="info", path=path, vault=vault or None,
                              evidence={"lines": [first, last], "styles": sorted(styles)},
                              message=f"{kind} at lines {first}-{last} writes dates more than one way "
                                      f"({', '.join(sorted(styles))})"))
    return flaws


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


def detect_invalid_yaml(content: str, *, path: str, vault: str = "") -> list[Flaw]:
    if not path.lower().endswith(".md"):
        return []
    span = _fm_block(content)
    if not span:
        return []
    lines = content.split("\n")
    if _fm_parses("\n".join(lines[span[0]:span[1]])):
        return []
    fixable = apply_invalid_yaml_fix(content) != content
    return [Flaw(code="frontmatter.invalid_yaml", severity="warn" if not fixable else "info", path=path,
                 vault=vault or None, remediation="auto" if fixable else "human",
                 message="frontmatter is not valid YAML" + (
                     " (a plain value holds ': '; quoting it fixes this)" if fixable else
                     "; fix it by hand, the auto-fix only quotes values holding ': '"))]


# (detector, fixer) pairs applied in order by apply_auto_fixes.
_AUTO_FIXES = (
    (detect_invalid_yaml, apply_invalid_yaml_fix),
    (detect_trailing_ws, apply_trailing_ws_fix),
    (detect_double_pipe, apply_double_pipe_fix),
    (detect_wikilink_md, apply_wikilink_md_fix),
    (detect_block_spacing, apply_block_spacing_fix),
)


def detect_format(content: str, *, path: str, vault: str = "") -> list[Flaw]:
    return [f for detect, _ in _AUTO_FIXES for f in detect(content, path=path, vault=vault)]


def apply_auto_fixes(
    content: str,
    *,
    path: str,
    vault: str = "",
    enabled: bool = True,
) -> tuple[str, list[dict[str, Any]]]:
    """Apply mechanical auto remediations before write_text.

    Returns (possibly rewritten content, flaws with status=fixed when applied).
    """
    if not enabled:
        return content, [f.as_dict() for f in detect_format(content, path=path, vault=vault)]
    text = content
    out_flaws: list[dict[str, Any]] = []
    for detect, fix in _AUTO_FIXES:
        found = detect(text, path=path, vault=vault)
        if not found:
            continue
        fixed = fix(text)
        for f in found:
            d = f.as_dict()
            if fixed != text:
                d["status"] = "fixed"
            out_flaws.append(d)
        text = fixed
    return text, out_flaws


def _parse_fm_scalars(content: str, rel: str) -> dict[str, Any]:
    try:
        from . import okf as apo_okf

        return apo_okf._parse_scalars(content, rel)  # noqa: SLF001
    except Exception:
        return {}


def detect_usage_frontmatter_floor(
    content: str,
    *,
    path: str,
    vault_root: Path,
    vault: str = "",
) -> list[Flaw]:
    usage = vault_reg._read_usage_data(vault_root)  # noqa: SLF001
    if not usage:
        return []
    floor = usage.get("frontmatter_floor")
    if not isinstance(floor, list) or not floor:
        return []
    # Skip reserved listing files (non-root index.md / log.md)
    name = Path(path).name
    parent = Path(path).parent.as_posix()
    if name in ("index.md", "log.md") and parent not in (".", ""):
        return []
    scalars = _parse_fm_scalars(content, path)
    flaws: list[Flaw] = []
    for key in floor:
        k = str(key).strip()
        if not k:
            continue
        val = scalars.get(k)
        if val is None or (isinstance(val, str) and not val.strip()):
            flaws.append(
                Flaw(
                    code="usage.frontmatter_floor",
                    severity="warn",
                    path=path,
                    vault=vault or None,
                    evidence={"field": k, "expected": "non-empty"},
                    remediation="llm",
                    suggested_op={
                        "tool": "patch_note",
                        "ops": [{"op": "set_field", "field": k, "value": None}],
                    },
                    message=f"usage frontmatter_floor missing {k}",
                )
            )
    return flaws


def detect_usage_dialect(
    content: str,
    *,
    path: str,
    vault_root: Path,
    vault: str = "",
) -> list[Flaw]:
    usage = vault_reg._read_usage_data(vault_root)  # noqa: SLF001
    if not usage:
        return []
    contrib = usage.get("contribution")
    if not isinstance(contrib, dict):
        return []
    features = contrib.get("features")
    if not isinstance(features, dict):
        return []
    flaws: list[Flaw] = []
    callouts = str(features.get("callouts") or "").strip().lower()
    if callouts == "never" and _CALLOUT_RE.search(content):
        flaws.append(
            Flaw(
                code="usage.dialect_feature",
                severity="warn",
                path=path,
                vault=vault or None,
                evidence={"feature": "callouts", "rule": "never"},
                remediation="llm",
                message="callout used but contribution.features.callouts is never",
            )
        )
    wikilinks = str(features.get("wikilinks") or "").strip().lower()
    if wikilinks == "required" and "[[" not in content and path.endswith(".md"):
        # only flag concept-ish notes with a body
        body = content
        if body.lstrip().startswith("---"):
            parts = body.split("---", 2)
            body = parts[2] if len(parts) >= 3 else body
        if len(body.strip()) > 80:
            flaws.append(
                Flaw(
                    code="usage.dialect_feature",
                    severity="info",
                    path=path,
                    vault=vault or None,
                    evidence={"feature": "wikilinks", "rule": "required"},
                    remediation="llm",
                    message="wikilinks required by usage contribution but none found",
                )
            )
    return flaws


def detect_layout_folder(
    *,
    path: str,
    vault_root: Path,
    vault: str = "",
) -> list[Flaw]:
    usage = vault_reg._read_usage_data(vault_root)  # noqa: SLF001
    if not usage:
        return []
    layout = usage.get("layout")
    if not isinstance(layout, dict) or not layout:
        return []
    rel = path.replace("\\", "/").strip("/")
    if not rel or "/" not in rel:
        return []
    top = rel.split("/", 1)[0]
    allowed = {str(k).strip() for k in layout if str(k).strip()}
    # Always allow system / archives common roots even if omitted
    allowed |= {"system", "archives", ".apo"}
    if top in allowed:
        return []
    return [
        Flaw(
            code="layout.unexpected_folder",
            severity="info",
            path=path,
            vault=vault or None,
            evidence={"folder": top, "layout_keys": sorted(allowed)},
            remediation="llm",
            message=f"path top-level {top!r} not in usage layout",
        )
    ]


def _wiki_targets(content: str) -> list[tuple[str, int]]:
    """Return (raw target, line) for each [[wiki-link]]."""
    out: list[tuple[str, int]] = []
    for lineno, line in enumerate(content.splitlines(), 1):
        for m in _WIKILINK_RE.finditer(line):
            raw = split_wikilink(m.group(1))[0].strip()
            raw = raw.split("#", 1)[0].strip().removesuffix(".md")
            if raw:
                out.append((raw, lineno))
    return out


_wiki_index_cache: dict[str, tuple[float, dict[str, list[str]]]] = {}
_wiki_index_cache_lock = threading.Lock()
WIKI_INDEX_CACHE_TTL = 120.0


def get_wiki_index(vault_root: Path) -> dict[str, list[str]]:
    """Cached wiki link index for a vault root (lint sweeps + read_note lint)."""
    key = str(vault_root.expanduser().resolve())
    now = time.monotonic()
    with _wiki_index_cache_lock:
        hit = _wiki_index_cache.get(key)
        if hit is not None and now - hit[0] < WIKI_INDEX_CACHE_TTL:
            return hit[1]
    idx = _build_wiki_index(vault_root)
    with _wiki_index_cache_lock:
        _wiki_index_cache[key] = (now, idx)
    return idx


def _build_wiki_index(vault_root: Path) -> dict[str, list[str]]:
    """Map lowercased stem / relative key → list of vault-relative paths."""
    index: dict[str, list[str]] = {}
    for p in vault_root.rglob("*.md"):
        if not p.is_file():
            continue
        try:
            rel = str(p.relative_to(vault_root)).replace("\\", "/")
        except ValueError:
            continue
        if any(part.startswith(".") for part in Path(rel).parts):
            continue
        key = rel[:-3].lower() if rel.endswith(".md") else rel.lower()
        stem = Path(rel).stem.lower()
        index.setdefault(key, []).append(rel)
        index.setdefault(stem, []).append(rel)
        # also basename without path
        if "/" in key:
            index.setdefault(key.rsplit("/", 1)[-1], []).append(rel)
    return index


def _wikilink_candidates(
    target: str,
    idx: dict[str, list[str]],
    root: Path,
    *,
    exclude_path: str | None = None,
) -> list[str]:
    """Resolve a wikilink target against one vault's wiki index."""
    key = target.replace("\\", "/").strip().lower()
    candidates = idx.get(key) or idx.get(key.rsplit("/", 1)[-1]) or []
    uniq = sorted(set(candidates))
    if exclude_path:
        uniq = [c for c in uniq if c != exclude_path]
    if not uniq:
        root_res = root.resolve()
        for rel in (
            f"{target}.md" if not target.endswith(".md") else target,
            target,
        ):
            rel_n = rel.replace("\\", "/")
            try:
                p = (root / rel_n).resolve()
                p.relative_to(root_res)
            except (ValueError, OSError):
                continue
            if p.is_file():
                return [rel_n]
    return uniq


def resolve_foreign_wikilink(
    raw_target: str,
    *,
    current_vault: str,
    vault_roots: dict[str, Path],
    foreign_idx_cache: dict[str, dict[str, list[str]]] | None = None,
) -> tuple[str, str] | None:
    """Return ``(vault_id, rel_path)`` when *raw_target* resolves uniquely in a sibling vault."""
    if _VAULT_PREFIX_RE.match(raw_target):
        return None
    if foreign_idx_cache is None:
        foreign_idx_cache = {}
    key = raw_target.replace("\\", "/").strip().lower()
    is_system = key.startswith("system/")
    vault_ids = sorted(vault_roots.keys())
    if is_system and "atlas" in vault_roots and "atlas" != current_vault:
        vault_ids = ["atlas"] + [v for v in vault_ids if v != "atlas"]
    matches: list[tuple[str, str]] = []
    for vid in vault_ids:
        if vid == current_vault:
            continue
        root = vault_roots[vid]
        if vid not in foreign_idx_cache:
            foreign_idx_cache[vid] = _build_wiki_index(root)
        uniq = _wikilink_candidates(raw_target, foreign_idx_cache[vid], root)
        if len(uniq) == 1:
            matches.append((vid, uniq[0]))
    if len(matches) == 1:
        return matches[0]
    return None


def detect_broken_links(
    content: str,
    *,
    path: str,
    vault_root: Path,
    vault: str = "",
    wiki_index: dict[str, list[str]] | None = None,
    vault_roots: dict[str, Path] | None = None,
    foreign_idx_cache: dict[str, dict[str, list[str]]] | None = None,
) -> list[Flaw]:
    """Broken/ambiguous [[wikilink]] detection.

    A target may carry a ``vault_id:rel`` prefix (the qualified_path form used
    throughout search/read/write hits). When ``vault_roots`` is supplied
    (vault_id -> root), a prefixed target resolves against *that* vault's own
    index instead of the local one; an unknown vault_id is its own flaw
    (``link.unknown_vault``) rather than a silent no-match.

    ``foreign_idx_cache`` lets a batch caller (:func:`lint_folder`) share one
    per-foreign-vault index across every note in the sweep — building it here
    (the default, a fresh dict) is correct for a single note but means a full
    :func:`_build_wiki_index` walk of the *foreign* vault on every call in a
    sweep where many notes link into the same foreign vault.
    """
    idx = wiki_index if wiki_index is not None else get_wiki_index(vault_root)
    if foreign_idx_cache is None:
        foreign_idx_cache = {}
    flaws: list[Flaw] = []
    seen: set[str] = set()
    for raw_target, lineno in _wiki_targets(content):
        dedupe_key = raw_target.replace("\\", "/").strip().lower()
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)

        target_vault: str | None = None
        target = raw_target
        m = _VAULT_PREFIX_RE.match(raw_target)
        if m:
            target_vault, target = m.group(1), m.group(2)

        if target_vault is not None:
            if not vault_roots or target_vault not in vault_roots:
                flaws.append(
                    Flaw(
                        code="link.unknown_vault",
                        severity="warn",
                        path=path,
                        vault=vault or None,
                        evidence={"target": raw_target, "line": lineno, "unknown_vault": target_vault},
                        remediation="llm",
                        message=f"wikilink [[{raw_target}]] references unknown vault {target_vault!r}",
                    )
                )
                continue
            foreign_root = vault_roots[target_vault]
            if target_vault not in foreign_idx_cache:
                foreign_idx_cache[target_vault] = _build_wiki_index(foreign_root)
            use_idx = foreign_idx_cache[target_vault]
            use_root = foreign_root
        else:
            use_idx = idx
            use_root = vault_root

        exclude = path if target_vault is None else None
        uniq = _wikilink_candidates(target, use_idx, use_root, exclude_path=exclude)
        if not uniq:
            foreign = None
            if target_vault is None and vault_roots:
                foreign = resolve_foreign_wikilink(
                    raw_target,
                    current_vault=vault or "",
                    vault_roots=vault_roots,
                    foreign_idx_cache=foreign_idx_cache,
                )
            if foreign is not None:
                vid, rel = foreign
                new_target = f"{vid}:{raw_target}"
                flaws.append(
                    Flaw(
                        code="link.broken",
                        severity="warn",
                        path=path,
                        vault=vault or None,
                        evidence={
                            "target": raw_target,
                            "line": lineno,
                            "candidates": [rel],
                            "resolved_vault": vid,
                            "suggested_target": new_target,
                        },
                        remediation="auto",
                        suggested_op={
                            "ops": [
                                {
                                    "op": "replace_wikilink",
                                    "from": raw_target,
                                    "to": new_target,
                                }
                            ]
                        },
                        message=f"orphan wikilink [[{raw_target}]] → prefix [[{new_target}]]",
                    )
                )
                continue
            flaws.append(
                Flaw(
                    code="link.broken",
                    severity="warn",
                    path=path,
                    vault=vault or None,
                    evidence={
                        "target": raw_target,
                        "line": lineno,
                        "candidates": [],
                        **({"resolved_vault": target_vault} if target_vault else {}),
                    },
                    remediation="llm",
                    message=f"broken wikilink [[{raw_target}]]",
                )
            )
        elif len(uniq) > 1:
            flaws.append(
                Flaw(
                    code="link.ambiguous",
                    severity="warn",
                    path=path,
                    vault=vault or None,
                    evidence={
                        "target": raw_target,
                        "line": lineno,
                        "candidates": uniq[:10],
                        **({"resolved_vault": target_vault} if target_vault else {}),
                    },
                    remediation="llm",
                    message=f"ambiguous wikilink [[{raw_target}]] ({len(uniq)} targets)",
                )
            )
    return flaws


def detect_skill_references(
    content: str,
    *,
    path: str,
    vault: str = "",
    known_skills: Iterable[str] | None = None,
) -> list[Flaw]:
    """Flag prose that names a skill (`` `foo` skill `` / "the foo skill") not
    present in ``known_skills``.

    Opt-in: when ``known_skills`` is None (caller has no skill inventory to
    check against), this is a no-op — never guesses at what skills exist.
    Catches the class of bug where a skill/note tells the agent to "see the X
    skill" after X was renamed or removed, and nothing ever re-checks it.
    """
    if known_skills is None:
        return []
    known = {str(s).strip().lower() for s in known_skills if str(s).strip()}
    flaws: list[Flaw] = []
    seen: set[str] = set()
    for lineno, line in enumerate(content.splitlines(), 1):
        for m in _SKILL_MENTION_RE.finditer(line):
            name = (m.group(1) or m.group(2) or "").strip()
            if not name:
                continue
            key = name.lower()
            if key in known or key in seen:
                continue
            seen.add(key)
            flaws.append(
                Flaw(
                    code="link.unknown_skill",
                    severity="warn",
                    path=path,
                    vault=vault or None,
                    evidence={"name": name, "line": lineno},
                    remediation="llm",
                    message=f"references {name!r} skill, not found in known_skills",
                )
            )
    return flaws


def detect_read_contract_type_mismatches(
    vault_root: Path,
    *,
    vault: str = "",
) -> list[Flaw]:
    """Cross-check ``okf_type`` references between okf-contract and read-contract.

    Vault-level (not per-note): flags read-contract ``type_authority`` /
    ``lifecycle_read`` / ``purposes`` / ``traversals`` entries that name an
    ``okf_type`` absent from okf-contract ``path_rules`` (``warn`` — a dangling
    reference), and the reverse — a ``path_rules`` okf_type with no
    read-contract ``type_authority``/``lifecycle_read`` entry (``info`` — an
    onboarding gap, not a defect). No-op when either contract is missing or
    unparsed, so a vault without a read-contract lints byte-identical to today.
    """
    from . import vault_contracts

    found = vault_contracts.discover_contracts(vault_root)
    read_entry = found.get("read-contract")
    if not read_entry or not read_entry.get("ok", True):
        return []
    read_data = read_entry.get("data") if isinstance(read_entry.get("data"), dict) else {}
    if not read_data:
        return []
    okf_entry = found.get("okf-contract")
    if not okf_entry or not okf_entry.get("ok", True):
        return []
    okf_data = okf_entry.get("data") if isinstance(okf_entry.get("data"), dict) else {}

    okf_types: set[str] = set()
    for rule in okf_data.get("path_rules") or []:
        if isinstance(rule, dict):
            t = str(rule.get("okf_type") or "").strip()
            if t:
                okf_types.add(t)

    read_types: set[str] = set()
    authority = read_data.get("type_authority")
    if isinstance(authority, dict):
        read_types.update(str(k).strip() for k in authority if str(k).strip())
    lifecycle = read_data.get("lifecycle_read")
    if isinstance(lifecycle, dict):
        read_types.update(str(k).strip() for k in lifecycle if str(k).strip())
    purposes = read_data.get("purposes")
    if isinstance(purposes, dict):
        for prow in purposes.values():
            if not isinstance(prow, dict):
                continue
            entry = prow.get("entry")
            if isinstance(entry, dict):
                t = str(entry.get("okf_type") or "").strip()
                if t:
                    read_types.add(t)
            for t in prow.get("read_order") or []:
                if isinstance(t, str) and t.strip():
                    read_types.add(t.strip())
    for edge in read_data.get("traversals") or []:
        if isinstance(edge, dict):
            for key in ("from", "to"):
                t = str(edge.get(key) or "").strip()
                if t:
                    read_types.add(t)

    rc_path = str(read_entry.get("path") or "system/contracts/read-contract.schema.yaml")
    okf_path = str(okf_entry.get("path") or "system/contracts/okf-contract.schema.yaml")

    flaws: list[Flaw] = []
    for t in sorted(read_types - okf_types):
        flaws.append(
            Flaw(
                code="read_contract.unknown_okf_type",
                severity="warn",
                path=rc_path,
                vault=vault or None,
                evidence={"okf_type": t},
                remediation="human",
                message=f"read-contract references okf_type {t!r}, absent from okf-contract path_rules",
            )
        )
    for t in sorted(okf_types - read_types):
        flaws.append(
            Flaw(
                code="read_contract.missing_type_authority",
                severity="info",
                path=okf_path,
                vault=vault or None,
                evidence={"okf_type": t},
                remediation="human",
                message=f"okf_type {t!r} in path_rules has no read-contract type_authority/lifecycle_read entry",
            )
        )
    return flaws


_BODY_HISTORY_HEADING_RE = re.compile(
    r"^ {0,3}#{2,6}[ \t]+\**(?:history|changes|change ?log|revision history)\**[ \t]*#*[ \t]*$", re.I
)
_BODY_CORRECTION_RE = re.compile(r"\*\*Correction \d{4}-\d{2}-\d{2}")


def detect_history_in_body(
    content: str, *, path: str, vault_root: Path | None, vault: str = ""
) -> list[Flaw]:
    """Warn when a living note keeps its change history in the body (docs/contracts/history-sidecar.md).

    Living = ``type_profiles.class_for``. Records (threads with ``## History`` logs)
    and unclassed notes are never flagged.
    """
    if not path.lower().endswith(".md") or vault_root is None:
        return []
    from apo_engine.type_profiles import class_for

    if class_for(vault_root, path, content) != "living":
        return []
    lines = content.split("\n")
    start = _frontmatter_end(lines)
    headings: list[int] = []
    corrections: list[int] = []
    for i, ln in _outside_fences(lines[start:]):
        if _BODY_HISTORY_HEADING_RE.match(ln):
            headings.append(start + i + 1)
        if _BODY_CORRECTION_RE.search(ln):
            corrections.append(start + i + 1)
    if not headings and not corrections:
        return []
    found = []
    if headings:
        found.append("a History/Changes/Change log heading")
    if corrections:
        found.append(f"{len(corrections)} dated correction note(s)")
    return [Flaw(code="history.in_body", severity="warn", path=path, vault=vault or None,
                 evidence={"heading_lines": headings[:20], "correction_lines": corrections[:20]},
                 remediation="human",
                 message=f"living note keeps history in its body ({', '.join(found)}); "
                         "state the current facts and leave history to the sidecar")]


def detect_history_sidecar(
    content: str, *, path: str, vault_root: Path | None, vault: str = ""
) -> list[Flaw]:
    """Shape errors for a ``<stem>.history.yaml`` sidecar (history_sidecar.check_sidecar)."""
    from apo_engine.history_sidecar import check_sidecar

    return [Flaw(code=code, severity="error", path=path, vault=vault or None,
                 remediation="human", message=msg)
            for code, msg in check_sidecar(content, rel=path, vault_root=vault_root)]


def lint_note(
    content: str,
    *,
    path: str,
    vault_root: Path,
    vault: str = "",
    include_links: bool = False,
    include_usage: bool = True,
    include_format: bool = True,
    include_okf: bool = True,
    wiki_index: dict[str, list[str]] | None = None,
    vault_roots: dict[str, Path] | None = None,
    foreign_idx_cache: dict[str, dict[str, list[str]]] | None = None,
    known_skills: Iterable[str] | None = None,
    auto_fix: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    """Run detectors for one note. Optionally auto-fix trailing WS.

    Returns (content_after_auto_fix, flaws).
    """
    from apo_engine.history_sidecar import is_sidecar

    if is_sidecar(path):
        # Not a note: only the sidecar shape applies (no OKF, format or link detectors).
        return content, [f.as_dict() for f in detect_history_sidecar(
            content, path=path, vault_root=vault_root, vault=vault)]
    flaws_out: list[dict[str, Any]] = []
    text = content
    if include_okf:
        flaws_out.extend(
            detect_okf(text, path=path, vault_root=vault_root, vault=vault)
        )
        flaws_out.extend(
            f.as_dict()
            for f in detect_history_in_body(text, path=path, vault_root=vault_root, vault=vault)
        )
    if include_format:
        if auto_fix:
            text, fixed = apply_auto_fixes(text, path=path, vault=vault, enabled=True)
            flaws_out.extend(fixed)
        else:
            flaws_out.extend(
                f.as_dict() for f in detect_format(text, path=path, vault=vault)
            )
        flaws_out.extend(f.as_dict() for f in detect_dated_lists(text, path=path, vault=vault))
        from apo_engine.note_format import is_mmd_note

        if is_mmd_note(path) or "```mermaid" in text:
            from apo_engine.mermaid_validate import validate_mermaid_text

            flaws_out.extend(f.as_dict() for f in validate_mermaid_text(text, path))
    if include_usage:
        flaws_out.extend(
            f.as_dict()
            for f in detect_usage_frontmatter_floor(
                text, path=path, vault_root=vault_root, vault=vault
            )
        )
        flaws_out.extend(
            f.as_dict()
            for f in detect_usage_dialect(
                text, path=path, vault_root=vault_root, vault=vault
            )
        )
        flaws_out.extend(
            f.as_dict()
            for f in detect_layout_folder(
                path=path, vault_root=vault_root, vault=vault
            )
        )
    if include_links:
        flaws_out.extend(
            f.as_dict()
            for f in detect_broken_links(
                text,
                path=path,
                vault_root=vault_root,
                vault=vault,
                wiki_index=wiki_index,
                vault_roots=vault_roots,
                foreign_idx_cache=foreign_idx_cache,
            )
        )
        flaws_out.extend(
            f.as_dict()
            for f in detect_skill_references(
                text,
                path=path,
                vault=vault,
                known_skills=known_skills,
            )
        )
    return text, flaws_out


def lint_folder(
    vault_root: Path,
    *,
    folder: str = "",
    limit: int = 50,
    offset: int = 0,
    vault_name: str = "",
    include_links: bool = True,
    known_skills: Iterable[str] | None = None,
    fix: bool = False,
) -> dict[str, Any]:
    """Paginated corpus lint sweep (non-archival detectors)."""
    folder_n = (folder or "").replace("\\", "/").strip().strip("/")
    base = vault_root / folder_n if folder_n else vault_root
    if not base.exists():
        return {
            "ok": True,
            "action": "lint",
            "flaws": [],
            "counts_by_code": {},
            "has_more": False,
            "offset": offset,
            "limit": limit,
            "vault": vault_name,
            "folder": folder_n,
            "warning": f"folder not found: {folder_n}" if folder_n else None,
        }

    wiki_index = get_wiki_index(vault_root) if include_links else None
    # Shared across every note in this sweep — without it, each note linking into the
    # same foreign vault re-walks that vault's entire file tree from scratch.
    foreign_idx_cache: dict[str, dict[str, list[str]]] = {}
    vault_roots: dict[str, Path] | None = None
    if include_links:
        try:
            _, bindings = vault_reg.load_bindings()
            vault_roots = {name: b.resolved().root for name, b in bindings.items()}
        except Exception:
            vault_roots = None
    all_flaws: list[dict[str, Any]] = []
    skipped_busy: list[str] = []
    paths: list[Path] = []
    for pat in ("*.md", "*.yaml", "*.yml"):
        paths.extend(sorted(base.rglob(pat)))
    for p in paths:
        if not p.is_file():
            continue
        try:
            rel = str(p.relative_to(vault_root)).replace("\\", "/")
        except ValueError:
            continue
        if any(part.startswith(".") for part in Path(rel).parts):
            continue
        if rel.startswith("system/contracts/") or rel.startswith("system/config/"):
            continue
        try:
            content = p.read_text(encoding="utf-8")
        except OSError:
            continue
        new_content, note_flaws = lint_note(
            content,
            path=rel,
            vault_root=vault_root,
            vault=vault_name,
            include_links=include_links,
            include_usage=True,
            include_format=True,
            wiki_index=wiki_index,
            vault_roots=vault_roots,
            foreign_idx_cache=foreign_idx_cache,
            known_skills=known_skills,
            auto_fix=fix,
        )
        if fix and new_content != content:
            def _refix(fresh: str, rel: str = rel) -> str:
                return lint_note(
                    fresh, path=rel, vault_root=vault_root, vault=vault_name,
                    include_links=include_links, include_usage=True, include_format=True,
                    wiki_index=wiki_index, vault_roots=vault_roots,
                    foreign_idx_cache=foreign_idx_cache, known_skills=known_skills, auto_fix=True,
                )[0]

            try:
                if rewrite_note_locked(p, content, new_content, _refix) == "busy":
                    skipped_busy.append(rel)
            except OSError:
                pass
        all_flaws.extend(note_flaws)

    counts: dict[str, int] = {}
    for f in all_flaws:
        code = str(f.get("code") or "?")
        counts[code] = counts.get(code, 0) + 1

    sliced = all_flaws[offset : offset + limit] if limit else all_flaws[offset:]
    has_more = (offset + len(sliced)) < len(all_flaws)
    out: dict[str, Any] = {
        "ok": True,
        "action": "lint",
        "flaws": sliced,
        "counts_by_code": counts,
        "flaws_total": len(all_flaws),
        "has_more": has_more,
        "offset": offset,
        "limit": limit,
        "vault": vault_name,
        "folder": folder_n,
        "source": "note_lint",
    }
    if skipped_busy:  # an agent held the note past APO_NOTE_LOCK_WAIT_S; re-run to fix it
        out["skipped_busy"] = skipped_busy
    return out


def merge_lint_results(*parts: dict[str, Any]) -> dict[str, Any]:
    """Merge archival + note_lint vault lint payloads."""
    flaws: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    warnings: list[str] = []
    vault = ""
    folder = ""
    for part in parts:
        if not part:
            continue
        vault = vault or str(part.get("vault") or "")
        folder = folder or str(part.get("folder") or "")
        for f in part.get("flaws") or []:
            if isinstance(f, dict):
                flaws.append(f)
                code = str(f.get("code") or "?")
                counts[code] = counts.get(code, 0) + 1
        w = part.get("warning")
        if w:
            warnings.append(str(w))
        for code, n in (part.get("counts_by_code") or {}).items():
            counts[str(code)] = counts.get(str(code), 0) + int(n)
    # Prefer recount from merged flaws if both supplied counts
    if flaws:
        counts = {}
        for f in flaws:
            code = str(f.get("code") or "?")
            counts[code] = counts.get(code, 0) + 1
    out: dict[str, Any] = {
        "ok": True,
        "action": "lint",
        "flaws": flaws,
        "counts_by_code": counts,
        "flaws_total": len(flaws),
        "has_more": any(bool(p.get("has_more")) for p in parts if p),
        "vault": vault,
        "folder": folder,
    }
    if warnings:
        out["warning"] = "; ".join(warnings)
    return out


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
