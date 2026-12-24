"""Move body history from living notes into history sidecars (history-sidecar plan S2b).

``find`` scans one folder of a vault for living notes that keep history in their body:

- a ``## History`` / ``Changes`` / ``Change log`` / ``Revision history`` section (the lint's
  rule): each list item or paragraph becomes a milestone and the section is removed;
- a ``**Correction YYYY-MM-DD:**`` marker (the lint's rule): the line becomes a milestone
  and the marker is removed, the corrected text stays;
- ``~~struck~~`` text: becomes a ``was: …`` milestone and is removed from the body;
- "previously", "formerly", "used to", "as of <year>" lines: flagged for a manual edit,
  never changed.

``write_bundle`` writes a review bundle to a directory the operator names (outside the
vault): per note the proposed note, the proposed sidecar and a unified diff, plus
``manifest.yaml``. Nothing in the vault changes. The operator edits the bundle as needed;
``apply_bundle`` then writes the bundle's note and sidecar files, refusing any note that
changed on disk since the bundle was made. The migration is a reviewed diff, never
automatic. docs/contracts/history-sidecar.md.
"""
from __future__ import annotations

import difflib
import hashlib
import re
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from apo_engine.ext.history import history_sidecar as hs
from apo_engine.atomic_io import atomic_write_text, note_write_lock

BUNDLE_VERSION = 1
AUTHOR = "import"
MANIFEST = "manifest.yaml"

_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")
_HISTORY_TITLE_RE = re.compile(r"^\**(?:history|changes|change ?log|revision history)\**$", re.I)
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_CORRECTION_RE = re.compile(r"\*\*Correction (\d{4}-\d{2}-\d{2})(?::\*\*|\*\*:?)[ \t]*")
_STRIKE_RE = re.compile(r"~~([^~\n]+?)~~[ \t]?")
_ID_RE = re.compile(r"[A-Z][A-Z0-9]{0,9}-\d+")


def _is_status_marker(line: str, m: re.Match) -> bool:
    """A struck bare ID (``~~R-2240~~``) or a struck whole table cell marks something done.

    Only a struck value with a replacement beside it is history; these stay in the body.
    """
    if _ID_RE.fullmatch(m.group(1).strip().strip("[]*_`")):
        return True
    if line.lstrip().startswith("|"):
        before = line[: m.start()].rsplit("|", 1)[-1]
        after = line[m.end():].split("|", 1)[0]
        return not before.strip() and not after.strip()
    return False


_HINT_RE = re.compile(r"\b(previously|formerly|used to|as of (?:\d{4}|[A-Z][a-z]+ \d{4}))\b", re.I)
_DECISION_RE = re.compile(r"\b(decided|decision|agreed|approved)\b", re.I)
_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?")


@dataclass
class Proposal:
    path: str
    original: str
    proposed: str
    milestones: list[dict[str, Any]] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)

    @property
    def sha256(self) -> str:
        return _sha(self.original)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_LEAD_DATE_RE = re.compile(r"^(?:\*\*|__)?(\d{4}-\d{2}-\d{2})(?:\*\*|__)?\s*(?:[:—–-]\s*)?")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def _clean(text: str) -> str:
    t = _ITEM_RE.sub("", text.strip())
    t = _LINK_RE.sub(r"\1", t)
    t = re.sub(r"\*\*|__|`", "", t).strip()
    return t if len(t) <= hs.SUMMARY_MAX else t[: hs.SUMMARY_MAX - 1] + "…"


def _fallback_date(root: Path, rel: str) -> str:
    """The note's last git commit date, else its mtime (ISO 8601 with offset)."""
    try:
        out = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%cI", "--", rel],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    ts = (root / rel).stat().st_mtime
    return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().isoformat(timespec="seconds")


def _added_in(root: Path, rel: str, probe: str) -> tuple[str | None, str | None]:
    """(commit, author date) of the first commit that added ``probe`` to ``rel``; (None, None) without git.

    ``git log -S`` (pickaxe) over the note's history, oldest first. The import's
    ``git_anchor``: where that line of hand-written history entered the vault.
    """
    probe = probe.strip()[:160]
    if not probe:
        return None, None
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "log", "--reverse", "--format=%H%x00%aI", "-S", probe, "--", rel],
            capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None, None
    first = (out.stdout or "").strip().split("\n", 1)[0] if out.returncode == 0 else ""
    if "\x00" not in first:
        return None, None
    commit, when = first.split("\x00", 1)
    return commit, when


def _milestone(rel: str, summary: str, date: str | None, fallback: str) -> dict[str, Any]:
    d = f"{date}T00:00:00Z" if date else fallback
    mid = hashlib.sha1(f"{rel}\n{d}\n{summary}".encode("utf-8")).hexdigest()[:12]
    return {"id": f"apo-import-{mid}", "source": "apo", "version": 0, "date": d,
            "author": AUTHOR, "reviewer": "", "summary": summary, "git_anchor": None}


def _frontmatter_end(lines: list[str]) -> int:
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() in ("---", "..."):
                return j + 1
    return 0


def _cells(line: str) -> list[str]:
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") and not inner.endswith("\\|") else inner
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", inner)]


def _dated(text: str) -> tuple[str, str | None]:
    """(summary without a leading date, the date): the date lives in the milestone's ``date``."""
    t = _ITEM_RE.sub("", text.strip())
    m = _LEAD_DATE_RE.match(t)
    if m:
        return t[m.end():].strip(), m.group(1)
    d = _DATE_RE.search(t)
    return t, d.group(1) if d else None


def _history_entries(section: list[str]) -> list[tuple[str, str | None, str]]:
    """(summary, date) per entry of a history section.

    Table rows: one entry each; the header row (the row above the ``---`` separator)
    and the separator are skipped; the first cell that is a date becomes the date and
    the other cells join with ``; ``. List items (with continuation lines) and
    paragraphs: one entry each, with a leading date moved out of the summary. The third
    item is the entry's first source line, to find the commit that added it.
    """
    out: list[tuple[str, str | None, str]] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            out.append((*_dated(" ".join(para)), para[0].strip()))
            para.clear()

    for i, ln in enumerate(section):
        if ln.lstrip().startswith("|"):
            flush()
            if _TABLE_SEP_RE.match(ln):
                continue
            nxt = section[i + 1] if i + 1 < len(section) else ""
            if _TABLE_SEP_RE.match(nxt):
                continue  # header row
            cells = [c for c in _cells(ln) if c]
            date = next((c for c in cells if _DATE_RE.fullmatch(c.strip("*_"))), None)
            rest = [c for c in cells if c is not date]
            out.append((*(("; ".join(rest), date.strip("*_")) if date else _dated("; ".join(cells))),
                        ln.strip()))
            continue
        if not ln.strip():
            flush()
            continue
        if _ITEM_RE.match(ln):
            flush()
            para.append(ln)
        else:
            para.append(ln.strip())
    flush()
    return out


def propose(root: Path, rel: str, text: str) -> Proposal | None:
    """The current-state body and milestones for one note, or None when it has no body history."""
    lines = text.split("\n")
    start = _frontmatter_end(lines)
    out = lines[:start]
    found: list[tuple[str, str | None, str]] = []  # (summary, prose date, source text)
    flags: list[str] = []
    fence: str | None = None
    skip_level = 0  # inside a removed history section of this heading level
    section: list[str] = []

    def close_section() -> None:
        for summary, date, probe in _history_entries(section):
            found.append((_clean(summary), date, probe))
        section.clear()

    for i in range(start, len(lines)):
        ln = lines[i]
        fm = _FENCE_RE.match(ln)
        if fence or fm:
            if fence and fm and fm.group(1)[0] == fence[0] and len(fm.group(1)) >= len(fence):
                fence = None
            elif not fence:
                fence = fm.group(1)
            (section if skip_level else out).append(ln)
            continue
        h = _HEADING_RE.match(ln)
        if h and skip_level and len(h.group(1)) <= skip_level:
            close_section()
            skip_level = 0
        if skip_level:
            section.append(ln)
            continue
        if h and len(h.group(1)) >= 2 and _HISTORY_TITLE_RE.match(h.group(2).strip()):
            skip_level = len(h.group(1))
            flags.append(f"line {i + 1}: section {h.group(2).strip()!r} moved to the sidecar")
            continue
        new = ln
        for m in _CORRECTION_RE.finditer(ln):
            rest = _CORRECTION_RE.sub("", ln[m.start():]).strip()
            found.append((_clean(f"correction: {rest}"), m.group(1), ln.strip()))
        new = _CORRECTION_RE.sub("", new)
        markers = 0

        def _strike(m: re.Match) -> str:
            nonlocal markers
            if _is_status_marker(new, m):
                markers += 1
                return m.group(0)  # a done/closed marker, not a replaced value: keep it
            found.append((_clean(f"was: {m.group(1)}"), None, m.group(0).strip()))
            return ""

        new = _STRIKE_RE.sub(_strike, new)
        if markers:
            flags.append(f"line {i + 1}: {markers} struck ID(s) or whole cell(s) kept as status markers")
        if _HINT_RE.search(new):
            flags.append(f"line {i + 1}: {_HINT_RE.search(new).group(1)!r}; edit to the current fact by hand")
        out.append(new)
    if skip_level:
        close_section()
    if not found:
        return None
    # Drop blank runs left by a removed section at the end of the body.
    while len(out) > start + 1 and not out[-1].strip() and not out[-2].strip():
        out.pop()
    proposed = "\n".join(out)
    if text.endswith("\n") and not proposed.endswith("\n"):
        proposed += "\n"
    fallback = _fallback_date(root, rel)
    ms = []
    for summ, date, probe in found:
        if not summ:
            continue
        anchor, added = _added_in(root, rel, probe)
        m = _milestone(rel, summ, date, added or fallback)
        m["git_anchor"] = anchor
        ms.append(m)
    for s, _, _ in found:
        if _DECISION_RE.search(s):
            flags.append(f"dated decision {s[:60]!r}: may belong in a Decision note, not the sidecar")
    ms.sort(key=lambda m: str(m["date"]))  # stable: same-date entries keep body order
    return Proposal(path=rel, original=text, proposed=proposed, milestones=ms, flags=flags)


def _merged_sidecar(root: Path, rel: str, imported: list[dict[str, Any]]) -> tuple[str, list[str]]:
    """Imported milestones first (they predate the stamper), then any existing ones; versions 1..n."""
    side = root / hs.sidecar_for(rel)
    flags: list[str] = []
    doc = hs.empty(rel)
    if side.exists():
        doc = hs.load(side.read_text(encoding="utf-8"), document=rel)
        if doc["milestones"]:
            flags.append(f"{len(doc['milestones'])} existing milestone(s) kept after the imported ones and renumbered")
    seen = {str(m.get("id")) for m in doc["milestones"]}
    new = [m for m in imported if m["id"] not in seen]
    doc["milestones"] = new + doc["milestones"]
    for v, m in enumerate(doc["milestones"], start=1):
        m["version"] = v
    return hs.dump(doc), flags


def find(root: Path, folder: str) -> list[Proposal]:
    """Proposals for every living note under ``folder`` (vault-relative) with body history."""
    from apo_engine.concepts import class_for_fm, get_contract as _contract
    from apo_engine.ext.history.history_stamp import _split

    c = _contract(root)
    if c is None:
        return []
    base = (root / folder.strip("/")) if folder.strip("/") else root
    out: list[Proposal] = []
    for p in sorted(base.rglob("*.md")):
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") for part in Path(rel).parts):
            continue
        text = p.read_text(encoding="utf-8")
        if class_for_fm(c, rel, _split(text)[0]) != "living":
            continue
        prop = propose(root, rel, text)
        if prop:
            out.append(prop)
    return out


def write_bundle(root: Path, folder: str, bundle: Path) -> dict[str, Any]:
    """Dry run: write the review bundle for ``folder`` to ``bundle``. The vault is not touched."""
    root, bundle = root.resolve(), bundle.expanduser().resolve()
    if bundle == root or root in bundle.parents:
        return {"ok": False, "error": "bad_request", "message": "the bundle must be outside the vault"}
    if bundle.exists() and any(bundle.iterdir()):
        return {"ok": False, "error": "bad_request", "message": f"{bundle} is not empty"}
    notes = []
    for prop in find(root, folder):
        side_text, side_flags = _merged_sidecar(root, prop.path, prop.milestones)
        side_rel = hs.sidecar_for(prop.path)
        d = bundle / "notes"
        for rel, body in ((prop.path, prop.proposed), (side_rel, side_text)):
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text(body, encoding="utf-8")
        diff = "".join(difflib.unified_diff(
            prop.original.splitlines(keepends=True), prop.proposed.splitlines(keepends=True),
            fromfile=f"a/{prop.path}", tofile=f"b/{prop.path}"))
        (d / (prop.path + ".diff")).write_text(diff, encoding="utf-8")
        notes.append({"path": prop.path, "sha256": prop.sha256, "milestones": len(prop.milestones),
                      "flags": prop.flags + side_flags})
    manifest = {"bundle_version": BUNDLE_VERSION, "vault_root": str(root), "folder": folder,
                "created": datetime.now().astimezone().isoformat(timespec="seconds"), "notes": notes}
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / MANIFEST).write_text(yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return {"ok": True, "bundle": str(bundle), "folder": folder, "notes": len(notes),
            "milestones": sum(n["milestones"] for n in notes),
            "flagged": sum(1 for n in notes if n["flags"])}


def apply_bundle(root: Path, bundle: Path) -> dict[str, Any]:
    """Write a reviewed bundle's notes and sidecars. Skips (and reports) notes changed since the dry run."""
    root, bundle = root.resolve(), bundle.expanduser().resolve()
    try:
        manifest = yaml.safe_load((bundle / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        return {"ok": False, "error": "bad_request", "message": f"no readable {MANIFEST} in {bundle}: {e}"}
    if not isinstance(manifest, dict) or manifest.get("bundle_version") != BUNDLE_VERSION:
        return {"ok": False, "error": "bad_request", "message": "not a history-migrate bundle"}
    if Path(str(manifest.get("vault_root"))).resolve() != root:
        return {"ok": False, "error": "bad_request",
                "message": f"bundle was made for {manifest.get('vault_root')}, not {root}"}
    applied, skipped = [], []
    for n in manifest.get("notes") or []:
        rel = str(n["path"])
        if not hs.has_sidecar(rel) or root not in (root / rel).resolve().parents:
            skipped.append({"path": rel, "reason": "path is not a Markdown note inside this vault"})
            continue
        side_rel = hs.sidecar_for(rel)
        note_src, side_src = bundle / "notes" / rel, bundle / "notes" / side_rel
        if not note_src.is_file() or not side_src.is_file():
            skipped.append({"path": rel, "reason": "removed from the bundle"})
            continue
        side_text = side_src.read_text(encoding="utf-8")
        errs = [m for code, m in hs.check_sidecar(side_text, rel=side_rel, vault_root=root)
                if code != "history.sidecar_orphan"]
        if errs:
            skipped.append({"path": rel, "reason": f"sidecar invalid: {errs[0]}"})
            continue
        target = root / rel
        with note_write_lock(target):
            if not target.is_file() or _sha(target.read_text(encoding="utf-8")) != n.get("sha256"):
                skipped.append({"path": rel, "reason": "note changed since the dry run; make a new bundle"})
                continue
            atomic_write_text(target, note_src.read_text(encoding="utf-8"))
            atomic_write_text(root / side_rel, side_text)
        applied.append(rel)
    return {"ok": not skipped, "applied": applied, "skipped": skipped}
