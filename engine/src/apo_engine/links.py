"""Typed link extraction — the one parser behind the ``backlinks`` table.

A note links out three ways:

* ``[[wikilinks]]`` in the body (alias and heading kept),
* relative markdown links ``[text](path.md#heading)`` in the body,
* frontmatter fields the OKF contract declares as link fields (``related``,
  ``supersedes``, ``sources.resource``, ``resource`` by default).

A GitHub ``blob``/``tree`` URL to a note in a registered vault (``remotes``) is a
cross-repo link: ``foreign`` with ``target_vault``, or a local path link when it
points at the note's own vault (``self_vault``). The ref is ignored.

Extraction is pure: it returns :class:`Link` rows and never touches the index.
Resolution to a real vault path happens later, set-based, in
``core.resolve_links`` — so a target created after its source still resolves.

Keys are ASCII-lowercased (:func:`link_key`) to match SQLite's ``lower()``,
which the ``files.link_*`` generated columns use on the other side of the join.
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import unquote

from apo_engine import fm_path

# Bump when extraction semantics change; ``core`` re-extracts every indexed note
# (links only, no re-embed) when the stored version differs.
LINKS_SCHEMA_VERSION = "2"

# Default link fields when the vault's OKF contract declares none (or has no contract).
DEFAULT_LINK_FIELDS: tuple[tuple[str, str], ...] = (
    ("related", "related"),
    ("supersedes", "supersedes"),
    ("sources.resource", "source"),
    ("resource", "resource"),
)

# Per-source cap — the v0.28.1 runaway class (see core.BACKLINKS_PER_FILE_WARN).
MAX_LINKS_PER_FILE = 2000

NOTE_SUFFIXES = (".md", ".yaml", ".yml", ".mmd")

_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
_FRONTMATTER_OPEN = re.compile(r"^---\n")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1")
_WIKILINK = re.compile(r"!?\[\[([^\[\]\n]+?)\]\]")
# [text](href "title") / [text](<href with spaces>) — images (![..](..)) are skipped.
_MD_LINK = re.compile(r"(?<![!\]\\])\[(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]\(\s*(<[^>\n]+>|[^)\s]+)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
# vault:path — no space or slash after the colon, so "[[Note: title]]" stays a name.
# https://github.com/<owner>/<repo>/(blob|tree)/<ref>/<path>
_GITHUB_URL = re.compile(
    r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s]+)/(?:blob|tree)/[^/\s]+/(.+)$", re.IGNORECASE
)
# {"owner/repo": ((path_prefix, vault_id), ...)} — longest prefix first.
Remotes = dict[str, tuple[tuple[str, str], ...]]
_VAULT_PREFIX = re.compile(r"^([a-zA-Z0-9][a-zA-Z0-9_-]{0,63}):(?![/\s])(.+)$")
_KIND_SLUG = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
# ![[embed]] targets that are attachments, not notes.
_MEDIA_SUFFIXES = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".pdf",
    ".mp3", ".mp4", ".mov", ".webm", ".wav", ".m4a", ".canvas", ".excalidraw",
)


def link_key(value: str) -> str:
    """ASCII-lowercase (SQLite ``lower()`` parity), strip one ``.md`` suffix."""
    out = value.strip().translate(_ASCII_LOWER)
    return out[:-3] if out.endswith(".md") else out


@dataclass(frozen=True)
class Link:
    kind: str  # wikilink | md_link | <contract kind>
    target_key: str  # link_key() of a vault path or name; raw value when external
    mode: str  # path (exact vault path) | name (wikilink-style stem/title/path) | scoped (id under a folder)
    line: int
    text: str
    status: str = "unresolved"  # unresolved | external | foreign
    alias: str | None = None
    heading: str | None = None
    target_vault: str | None = None
    scope: str | None = None  # mode=scoped: lowercase ``dir/`` prefix
    scope_note: str | None = None  # mode=scoped: folder-note stem (``<id>/<stem>``)

    @property
    def target_stem(self) -> str:
        return self.target_key.rsplit("/", 1)[-1]


def is_kind_slug(kind: str) -> bool:
    return bool(_KIND_SLUG.match(kind))


def extract_links(
    rel: str,
    text: str,
    frontmatter: dict | None,
    *,
    link_fields: Iterable[tuple[str, str]] = DEFAULT_LINK_FIELDS,
    body: bool = True,
    known_vaults: frozenset[str] | None = None,
    remotes: Remotes | None = None,
    self_vault: str | None = None,
    link_scopes: dict[str, tuple[str, str | None]] | None = None,
) -> list[Link]:
    """All outbound links of one note. ``body=False`` for YAML notes (fields only).

    ``remotes`` maps ``owner/repo`` to registered vaults so GitHub URLs to their notes
    become cross-repo links; ``self_vault`` is the note's own vault id. ``link_scopes``
    maps a folder-scoped link field to its ``(scope, folder_note)``.
    """
    spans = extract_link_spans(
        rel, text, frontmatter, link_fields=link_fields, body=body, known_vaults=known_vaults,
        remotes=remotes, self_vault=self_vault, link_scopes=link_scopes,
    )
    return [link for link, _ in spans][:MAX_LINKS_PER_FILE]


@dataclass(frozen=True)
class LinkSpan:
    """Where a link's target text sits, so a rewriter can replace exactly it.

    Body links: ``line_index`` (0-based, ``str.splitlines`` numbering) and the
    ``start``/``end`` columns of the wikilink inner text or the markdown href.
    Field links: ``field`` and the ``raw`` string value as written in YAML.
    """

    form: str  # wikilink | md_link | field
    line_index: int = -1
    start: int = -1
    end: int = -1
    field: str = ""
    raw: str = ""
    embed: bool = False


def extract_link_spans(
    rel: str,
    text: str,
    frontmatter: dict | None,
    *,
    link_fields: Iterable[tuple[str, str]] = DEFAULT_LINK_FIELDS,
    body: bool = True,
    known_vaults: frozenset[str] | None = None,
    remotes: Remotes | None = None,
    self_vault: str | None = None,
    link_scopes: dict[str, tuple[str, str | None]] | None = None,
) -> list[tuple[Link, LinkSpan]]:
    """:func:`extract_links` plus each link's location (same links, same order)."""
    src_dir = posixpath.dirname(rel.replace("\\", "/"))
    gh = _GithubCtx(remotes, self_vault) if remotes else None
    out: list[tuple[Link, LinkSpan]] = []
    if body:
        lines = text.splitlines()
        fm_end = _frontmatter_end(lines)
        out.extend(_body_links(lines, fm_end, src_dir, known_vaults, gh))
    if frontmatter:
        out.extend(_field_links(text, frontmatter, link_fields, src_dir, known_vaults, gh,
                                link_scopes or {}))
    return out


def _frontmatter_end(lines: list[str]) -> int:
    """Index of the first body line (0 when there is no fenced frontmatter)."""
    if not lines or lines[0] != "---":
        return 0
    for i in range(1, len(lines)):
        if lines[i] == "---":
            return i + 1
    return 0


@dataclass(frozen=True)
class _GithubCtx:
    remotes: Remotes
    self_vault: str | None


def _github_link(
    href: str, kind: str, line: int, text: str, gh: _GithubCtx | None
) -> Link | None:
    """A GitHub URL to a note of a registered vault, else None (caller keeps old behavior)."""
    if gh is None:
        return None
    m = _GITHUB_URL.match(href.strip())
    if not m:
        return None
    repo = m.group(2)
    repo = repo[:-4] if repo.lower().endswith(".git") else repo
    entries = gh.remotes.get(f"{m.group(1)}/{repo}".lower())
    if not entries:
        return None
    rest, _, heading = m.group(3).partition("#")
    path = unquote(rest.split("?", 1)[0]).strip().strip("/")
    if not path.lower().endswith(NOTE_SUFFIXES):
        return None
    heading = unquote(heading).strip() or None
    for prefix, vault_id in entries:
        if prefix and not path.startswith(prefix):
            continue
        rel = posixpath.normpath(path[len(prefix):])
        if not rel or rel == "." or rel.startswith("../"):
            continue
        if gh.self_vault and vault_id == gh.self_vault:
            return Link(kind=kind, target_key=link_key(rel), mode="path", line=line, text=text,
                        heading=heading)
        return Link(kind=kind, target_key=link_key(rel), mode="path", line=line, text=text,
                    status="foreign", heading=heading, target_vault=vault_id)
    return None


def _body_links(
    lines: list[str],
    start: int,
    src_dir: str,
    known_vaults: frozenset[str] | None,
    gh: _GithubCtx | None = None,
) -> Iterable[tuple[Link, LinkSpan]]:
    fence: str | None = None
    for idx in range(start, len(lines)):
        line = lines[idx]
        m = _FENCE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        if "[" not in line:
            continue
        scan = _INLINE_CODE.sub(lambda c: " " * len(c.group(0)), line) if "`" in line else line
        snippet = line.strip()[:200]
        lineno = idx + 1
        for w in _WIKILINK.finditer(scan):
            inner = line[w.start(1):w.end(1)]
            link = _wikilink(inner, "wikilink", lineno, snippet, known_vaults)
            if link is not None:
                yield link, LinkSpan("wikilink", idx, w.start(1), w.end(1), embed=w.group(0).startswith("!"))
        for md in _MD_LINK.finditer(scan):
            href = line[md.start(1):md.end(1)]
            if href.startswith("<") and href.endswith(">"):
                href = href[1:-1]
            link = _github_link(href, "md_link", lineno, snippet, gh) or _href_link(
                href, "md_link", lineno, snippet, src_dir, body=True
            )
            if link is not None:
                yield link, LinkSpan("md_link", idx, md.start(1), md.end(1))


def split_wikilink(inner: str) -> tuple[str, str, str]:
    """Split ``[[inner]]`` into ``(target_with_heading, separator, alias)``.

    Inside a GFM table the alias separator must be escaped (``[[a\\|b]]``) or it
    splits the cell; Obsidian reads ``\\|`` as the separator. The backslash is
    not part of the target. ``separator`` is ``"|"``, ``"\\|"`` or ``""`` so a
    rewriter can keep the author's escaping.
    """
    target, bar, alias = inner.partition("|")
    if bar and target.endswith("\\"):
        return target[:-1], "\\|", alias
    return target, bar, alias


def _wikilink(
    inner: str, kind: str, line: int, text: str, known_vaults: frozenset[str] | None
) -> Link | None:
    target, _, alias = split_wikilink(inner)
    target, _, heading = target.partition("#")
    target = target.strip()
    if not target:
        return None  # [[#heading]] — self-anchor
    if target.lower().endswith(_MEDIA_SUFFIXES):
        return None
    alias = alias.strip() or None
    heading = heading.strip() or None
    vm = _VAULT_PREFIX.match(target)
    if vm and (known_vaults is None or vm.group(1).lower() in known_vaults):
        return Link(
            kind=kind,
            target_key=link_key(vm.group(2)),
            mode="name",
            line=line,
            text=text,
            status="foreign",
            alias=alias,
            heading=heading,
            target_vault=vm.group(1).lower(),
        )
    return Link(kind=kind, target_key=link_key(target), mode="name", line=line, text=text,
                alias=alias, heading=heading)


def _href_link(
    href: str, kind: str, line: int, text: str, src_dir: str, *, body: bool
) -> Link | None:
    """Body links must point at a note file; URLs only count from link fields."""
    href = href.strip()
    if not href or href.startswith("#"):
        return None
    if href.startswith("//") or _SCHEME.match(href):
        if not body and href.lower().startswith(("http://", "https://")):
            return Link(kind=kind, target_key=href, mode="path", line=line, text=text, status="external")
        return None  # mailto:, obsidian://, data: …
    path, _, heading = href.partition("#")
    path = unquote(path.split("?", 1)[0]).strip()
    if not path:
        return None
    if body and not path.lower().endswith(NOTE_SUFFIXES):
        return None  # images, PDFs, directories
    joined = path.lstrip("/") if path.startswith("/") else posixpath.join(src_dir, path)
    norm = posixpath.normpath(joined)
    heading = unquote(heading).strip() or None
    if norm == ".." or norm.startswith("../"):
        return Link(kind=kind, target_key=norm, mode="path", line=line, text=text,
                    status="external", heading=heading)
    return Link(kind=kind, target_key=link_key(norm), mode="path", line=line, text=text, heading=heading)


def _field_links(
    text: str,
    frontmatter: dict,
    link_fields: Iterable[tuple[str, str]],
    src_dir: str,
    known_vaults: frozenset[str] | None,
    gh: _GithubCtx | None = None,
    link_scopes: dict[str, tuple[str, str | None]] | None = None,
) -> Iterable[tuple[Link, LinkSpan]]:
    for field, kind in link_fields:
        scope = (link_scopes or {}).get(field)
        values = _flatten(fm_path.resolve_values(frontmatter, field))
        if not values:
            continue
        line = _field_line(text, field)
        for raw in values:
            value = _coerce(raw)
            if not value:
                continue
            snippet = f"{field}: {value}"[:200]
            if value.startswith("[[") and value.endswith("]]"):
                link = _wikilink(value[2:-2], kind, line, snippet, known_vaults)
            elif (
                value.startswith(("./", "../", "/", "//"))
                or _SCHEME.match(value)
                or value.lower().endswith(NOTE_SUFFIXES)
            ):
                link = _github_link(value, kind, line, snippet, gh) or _href_link(
                    value, kind, line, snippet, src_dir, body=False
                )
            elif scope is not None and "/" not in value and ":" not in value:
                # A bare id of a folder-scoped field: resolved under ``scope[0]`` only.
                link = Link(kind=kind, target_key=link_key(value), mode="scoped", line=line,
                            text=snippet, scope=scope[0], scope_note=scope[1])
            else:
                link = _wikilink(value, kind, line, snippet, known_vaults)
            if link is not None:
                yield link, LinkSpan("field", field=field, raw=value)


def _flatten(values: list[Any]) -> list[Any]:
    out: list[Any] = []
    for v in values:
        if isinstance(v, list):
            out.extend(_flatten(v))
        else:
            out.append(v)
    return out


def _coerce(raw: Any) -> str | None:
    """Link field value → candidate string. Dates, numbers and booleans are not links."""
    if isinstance(raw, dict):
        for key in ("path", "href", "resource", "target", "url"):
            v = raw.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
        return None
    if isinstance(raw, str):
        return raw.strip() or None
    return None


def _field_line(text: str, field: str) -> int:
    """1-based line of the field's top-level key inside fenced frontmatter (1 if not found)."""
    top = field.split(".", 1)[0].split("[", 1)[0]
    if not _FRONTMATTER_OPEN.match(text):
        # YAML note — the whole file is the mapping.
        pat = re.compile(rf"^{re.escape(top)}\s*:")
        for i, line in enumerate(text.splitlines(), 1):
            if pat.match(line):
                return i
        return 1
    pat = re.compile(rf"^{re.escape(top)}\s*:")
    for i, line in enumerate(text.splitlines()[1:], 2):
        if line == "---":
            break
        if pat.match(line):
            return i
    return 1


def scoped_candidates(by_name: dict[str, set[str]], link: Link) -> set[str]:
    """Paths a folder-scoped id reaches, from ``by_name`` (stem → paths), as the index resolves
    it: a note under ``link.scope`` whose stem is the id, or ``<id>/<scope_note>`` there."""
    scope, ident, note = link.scope or "", link.target_key, link.scope_note
    out = set()
    for name in (ident, note):
        for p in by_name.get(name or "", ()):
            key = link_key(p)
            if not key.startswith(scope):
                continue
            stem = key.rsplit("/", 1)[-1]
            if stem == ident or (note and stem == note and ("/" + key).endswith(f"/{ident}/{note}")):
                out.add(p)
    return out


def scoped_id(link: Link, desired: str) -> str | None:
    """The id that makes a scoped link reach ``desired``, or None when no id can."""
    key = link_key(desired)
    if not key.startswith(link.scope or ""):
        return None
    stem = desired[:-3] if desired.lower().endswith(".md") else desired
    if link.scope_note and "/" in key and key.rsplit("/", 1)[-1] == link.scope_note:
        return posixpath.basename(posixpath.dirname(stem))
    return posixpath.basename(stem)
