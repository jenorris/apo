"""Engine-side history stamper: after a write to a living note, record a milestone.

History-sidecar plan S1b (docs/plans/1.0-history-sidecar.md §4). Writers call
``stamp_after_write`` after the note's atomic write and inside the note's
write lock. The note is written first: a failure here never fails the write,
it only returns a warning. The agent never writes the sidecar.
"""
from __future__ import annotations

import contextvars
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from apo_engine.ext.history import history_sidecar as hs
from apo_engine.atomic_io import atomic_write_text

_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
# Engine-managed frontmatter: moving these is not a change to the note's claims.
_ENGINE_KEYS = ("timestamp", "generated", "source")


# Per-request stamp context (D6/D8, S4a/S4c). The MCP layer sets the caller once per
# tools/call (``caller_middleware``) and a tool sets ``cause`` around its write.
# ContextVars are per task and ``asyncio.to_thread`` copies them, so one request's
# values never reach another's; stdio and the CLI never set them.
_caller: contextvars.ContextVar[str | None] = contextvars.ContextVar("apo_history_caller", default=None)
_cause: contextvars.ContextVar[str | None] = contextvars.ContextVar("apo_history_cause", default=None)
_IDENT_MAX = 120


def _clean_ident(value: str | None) -> str | None:
    text = " ".join(str(value or "").split())
    return text[:_IDENT_MAX] or None


@contextmanager
def stamp_context(*, caller: str | None = None, cause: str | None = None) -> Iterator[None]:
    """Bind the milestone author and/or cause for writes inside the block."""
    tokens = []
    if caller is not None:
        tokens.append((_caller, _caller.set(_clean_ident(caller))))
    if cause is not None:
        tokens.append((_cause, _cause.set((cause or "").strip() or None)))
    try:
        yield
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)


def author() -> str:
    """Who made the change: the MCP caller (token client, persona) when the request
    named one, else the entry point (``mcp`` / ``cli``), else ``apo``."""
    return _caller.get() or (os.environ.get("APO_SURFACE") or "").strip() or "apo"


def current_cause() -> str | None:
    return _cause.get()


class CauseError(ValueError):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


# Note formats a cause may name (Markdown, YAML and JSON notes; the formats the
# resolver has always accepted). The resolved file must have one of them.
_CAUSE_SUFFIXES = (".md", ".yaml", ".yml", ".json")


def _unique_title(base: Path, name: str) -> str | None:
    """Vault-relative path of the one note named ``name`` (a bare title, no folder), else None.

    Agents pass the title they would write as a [[link]]. Two notes with that name give None:
    the caller then refuses and lists them. Symlinked dirs are not followed.
    """
    hits = _title_hits(base, name)
    return hits[0] if len(hits) == 1 else None


def _title_hits(base: Path, name: str, cap: int = 5) -> list[str]:
    """Sorted vault-relative paths (at most ``cap``) of notes named ``name``; hidden folders skipped."""
    if "/" in name or not name:
        return []
    want = (name if name.lower().endswith(_CAUSE_SUFFIXES) else name + ".md").lower()
    hits: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        hits += [(Path(dirpath) / f).relative_to(base).as_posix() for f in filenames if f.lower() == want]
        if len(hits) >= cap:
            break
    return sorted(hits[:cap])


_LEAVE_OUT = "If no record note exists, leave cause out; do not create a note just to cite it."


def _suggest(base: Path, raw: str) -> str | None:
    """The one existing note a path inside free-text ``raw`` names ("Jo's request: requests/x.md"), else None."""
    words = raw.split()[:40]
    for i in range(len(words)):
        for k in range(len(words), i, -1):
            cand = " ".join(words[i:k]).strip(" ,;()[]'\"").lstrip("/")
            if "/" not in cand:
                continue
            if re.match(r"[\w-]+:", cand):
                continue  # vault-qualified: another vault, not this one
            for c in ([cand] if cand.lower().endswith(_CAUSE_SUFFIXES) else [cand + ".md"]):
                full = (base / c).resolve()
                if full.is_relative_to(base) and full.is_file() and not _has_dot(c):
                    rel = full.relative_to(base).as_posix()
                    if not _is_living(base, rel):
                        return rel
    return None


def _is_living(root: Path, rel: str) -> bool:
    """True when the contract classes the Markdown note at ``rel`` as living (its facts change)."""
    if not rel.lower().endswith(".md"):
        return False
    from apo_engine.concepts import class_for_fm

    c = _contract_of(root)
    if c is None:
        return False
    fm, _ = _split((root / rel).read_text(encoding="utf-8", errors="replace"))
    return class_for_fm(c, rel, fm) == "living"


def _has_dot(rel: str) -> bool:
    from apo_engine.note_format import has_blocked_dot_segment

    return has_blocked_dot_segment(rel)


def _unresolved_message(base: Path, cause: str, raw: str) -> str:
    """Refusal text for a cause that names no note: what a cause is, and how to recover."""
    head = f"cause {cause!r} is not the path of a note in this vault"
    same = _title_hits(base, raw)
    if len(same) > 1:
        return f"cause {cause!r} matches {len(same)} notes ({', '.join(repr(h) for h in same)}); give its path."
    hint = _suggest(base, raw)
    if hint:
        return f"{head}; did you mean {hint!r}? Pass only the path."
    return (f"{head}. cause takes the path of an existing record note (an event, a decision, a request), "
            f"not a description of the change. {_LEAVE_OUT}")


def resolve_cause(root: Path, cause: str) -> str:
    """Normalize ``cause`` to the vault-relative path of an existing, non-living note.

    Accepts ``a/b.md``, ``a/b``, ``[[a/b]]`` and a bare title (``[[b]]``) when exactly one
    note in the vault has that name. Raises CauseError (before any write)
    when it does not resolve, leaves the vault, or names a living note or a sidecar:
    a cause is a record (an event, a decision), not a fact that changes later.
    """
    raw = (cause or "").strip()
    if raw.startswith("[[") and raw.endswith("]]"):
        raw = raw[2:-2].split("|", 1)[0].split("#", 1)[0].strip()
    rel = raw.replace("\\", "/").lstrip("/")
    if not rel:
        raise CauseError("cause must be a vault-relative note path")
    if hs.is_sidecar(rel):
        raise CauseError(f"cause {cause!r} is a history sidecar; name the note")
    from apo_engine.note_format import has_blocked_dot_segment

    if has_blocked_dot_segment(rel):
        raise CauseError(f"cause {cause!r} names a hidden path; name a note")
    cands = [rel] if rel.lower().endswith(_CAUSE_SUFFIXES) else [rel + ".md", rel]
    base = root.resolve()
    for cand in cands:
        full = (root / cand).resolve()
        if not full.is_relative_to(base):
            raise CauseError(f"cause {cause!r} is outside the vault")
        if full.is_file():
            rel = full.relative_to(base).as_posix()
            break
    else:
        found = _unique_title(base, rel)
        if found is None:
            raise CauseError(_unresolved_message(base, cause, raw))
        full = (base / found).resolve()  # same as the path branch: check the file the link really is
        if not full.is_relative_to(base) or not full.is_file():
            raise CauseError(f"cause {cause!r} is outside the vault")
        rel = full.relative_to(base).as_posix()
    # The checks above saw the typed name; a symlink (``leak.md -> .env``) or a
    # case alias resolves elsewhere. Check the file it really is.
    if hs.is_sidecar(rel):
        raise CauseError(f"cause {cause!r} resolves to a history sidecar; name the note")
    if has_blocked_dot_segment(rel):
        raise CauseError(f"cause {cause!r} resolves to a hidden path; name a note")
    if not rel.lower().endswith(_CAUSE_SUFFIXES):
        raise CauseError(f"cause {cause!r} does not resolve to a note in this vault")
    if _is_living(root, rel):
        raise CauseError(
            f"cause {rel!r} is a living note (its facts change); a cause must be a record note "
            f"(an event, a decision, a request). {_LEAVE_OUT}"
        )
    return rel


def _split(text: str) -> tuple[dict[str, Any], str]:
    """(frontmatter, body). libyaml-backed parse: the stamper runs on every living write."""
    from apo_engine.content import _parse_frontmatter

    fm = _parse_frontmatter(text)
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        for j in range(1, len(lines)):
            if lines[j].strip() in ("---", "..."):
                return fm, "\n".join(lines[j + 1:])
    return fm, text


def _sections(body: str) -> dict[str, str]:
    """Heading title -> normalized section text (fences respected; preamble = "")."""
    out: dict[str, list[str]] = {"": []}
    cur, fence = "", None
    for ln in body.split("\n"):
        m = _FENCE_RE.match(ln)
        if fence:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
        elif m:
            fence = m.group(1)
        elif (h := _HEADING_RE.match(ln)) and len(h.group(1)) >= 2:
            cur = h.group(2).strip()
            n, k = cur, 2
            while n in out:  # repeated headings stay distinct
                n, k = f"{cur} ({k})", k + 1
            cur = n
            out[cur] = []
            continue
        out[cur].append(ln.rstrip())
    return {k: "\n".join(v).strip() for k, v in out.items()}


def body_parts(before: str, after: str) -> list[str]:
    """Section-level summary parts for a body change (empty = no claim change in the body)."""
    a, b = _sections(before), _sections(after)
    if a == b:
        return []
    parts: list[str] = []
    for name in b:
        label = name or "top"
        if name not in a:
            parts.append(f'section "{label}" added')
        elif a[name] != b[name]:
            if b[name].startswith(a[name]) and a[name]:
                parts.append(hs.added_to(name))
            elif not a[name]:
                parts.append(hs.added_to(name))
            else:
                parts.append(hs.text_changed(name) if name else "text changed at the top")
    parts += [f'section "{n or "top"}" removed' for n in a if n not in b]
    return parts


def claim_parts(root: Path, rel: str, before: str, after: str) -> list[str]:
    """What changed in the note's claims: frontmatter (per ``history_fields``) and body sections."""
    return _claim_parts(_contract_of(root), _split(before), _split(after))


def _contract_of(root: Path):
    from apo_engine.concepts import get_contract as _contract

    return _contract(root)


def cause_gate(cause: str | None, path: str, vault: str = "") -> tuple[str | None, dict[str, Any] | None]:
    """For a write tool: (normalized cause or None, None), or (None, error reply).

    Runs before the write, so a bad cause leaves the note unchanged.
    """
    if cause is None or not str(cause).strip():
        return None, None
    from apo_engine import ops_common

    try:
        b, _ = ops_common._resolve_binding_and_rel(path, vault)
    except ops_common.OpsError as e:
        return None, {"ok": False, "path": path, "error": e.code, "message": e.message}
    from apo_engine import vaults as vaults_mod

    bindings = _visible(vaults_mod.load_bindings()[1])
    try:
        qualified = _vault_prefixed(str(cause), bindings)
        if qualified is not None:  # vault:path; a prefix naming this vault is plain path
            vid, rel = qualified
            found = resolve_cause(bindings[vid].resolved().root, rel)
            return (found if vid == b.name else f"{vid}:{found}"), None
        return resolve_cause(b.resolved().root, str(cause)), None
    except CauseError as e:
        hint = _suggest_other_vault(str(cause), b.name, bindings)
        msg = f"{e.message} Did you mean {hint!r}? Pass only the path." if hint else e.message
        return None, {"ok": False, "path": path, "error": "bad_cause", "message": msg}


def _visible(bindings: dict[str, Any]) -> dict[str, Any]:
    """The vaults this client may read. ``cause`` treats any other as not registered, so a
    scoped token learns neither its name nor its note paths from the refusal."""
    try:
        from apo_engine.vault_scope import scoped_vault_ids
    except ImportError:  # no fastmcp (the CLI): nobody is scoped
        return bindings
    return {n: bindings[n] for n in scoped_vault_ids(bindings)}


def _vault_prefixed(cause: str, bindings: dict[str, Any]) -> tuple[str, str] | None:
    """(vault_id, rel) when ``cause`` is ``vault_id:rel`` (or ``[[vault_id:rel]]``) for a registered vault."""
    from apo_engine.path_ref import PathRefError, peel_path_ref

    raw = cause.strip()
    if raw.startswith("[[") and raw.endswith("]]"):
        raw = raw[2:-2].split("|", 1)[0].split("#", 1)[0].strip()
    try:
        vid, rel = peel_path_ref(raw, known=set(bindings))
    except PathRefError:
        return None
    return (vid, rel) if vid else None


def _suggest_other_vault(cause: str, here: str, bindings: dict[str, Any]) -> str | None:
    """``vault_id:rel`` of the one record note a ``vault_id:path`` inside free text names, else None."""
    words = cause.split()[:40]
    for i, w in enumerate(words):
        vid = w.strip(" ,;()[]'\"").split(":", 1)[0]
        if ":" not in w or vid == here or vid not in bindings:
            continue
        root = bindings[vid].resolved().root
        for k in range(len(words), i, -1):
            cand = " ".join(words[i:k]).strip(" ,;()[]'\"").split(":", 1)[1]
            if "/" not in cand:
                continue
            try:
                return f"{vid}:{resolve_cause(root, cand)}"
            except CauseError:
                continue
    return None


def _profile(c: Any, fm: dict[str, Any]) -> dict[str, Any]:
    if c is None:
        return {}
    t = fm.get(c.type_field) or fm.get(c.legacy_type_field)
    p = (c.type_profiles or {}).get(t) if isinstance(t, str) else None
    return p if isinstance(p, dict) else {}


def _every_hit(c: Any, a: tuple[dict[str, Any], str], b: tuple[dict[str, Any], str]) -> bool:
    """True when the write changed a ``history_every`` field (D7): no same-day coalescing."""
    raw = _profile(c, b[0]).get("history_every")
    if not isinstance(raw, list):
        return False
    return any(isinstance(f, str) and f.strip() and a[0].get(f) != b[0].get(f) for f in raw)


def _claim_parts(c: Any, a: tuple[dict[str, Any], str], b: tuple[dict[str, Any], str]) -> list[str]:
    (fa, ba), (fb, bb) = a, b
    prof = _profile(c, fb)
    ignore = set(_ENGINE_KEYS) | set((prof.get("computed") or {}).keys())
    if c is not None and c.spec_type_field != c.type_field:
        ignore.add(c.spec_type_field)  # mirrors the type field; would double-report a retype
    raw = prof.get("history_fields")
    fields = [str(x) for x in raw if isinstance(x, str) and x.strip()] if isinstance(raw, list) else None
    return hs.diff_frontmatter(fa, fb, fields=fields, ignore=ignore) + body_parts(ba, bb)


def _normalized(root: Path, rel: str, text: str) -> str:
    """``text`` as the write pipeline would store it (OKF autofill: title, type mirror).

    Writers differ (write_note and patch_note run it, append_note does not) and old
    content may predate it. Without this, an engine-filled field would read as the
    writer's claim change. The pipeline is idempotent.
    """
    try:
        from apo_engine.concepts import process_concept

        r = process_concept(vault_root=root, rel_path=rel, content=text)
        return r.content if r.ok and r.content else text
    except Exception:  # noqa: BLE001 - fall back to the raw text
        return text


def stamp_after_write(root: Path, rel: str, before: str | None, after: str) -> str | None:
    """Stamp ``<stem>.history.yaml`` when a living note's claims changed.

    ``before`` is None for a note this write created (no stamp: the sidecar is
    born on the first change). Returns a warning string, or None.
    """
    text, warn = sidecar_after_write(root, rel, before, after)
    if text is None:
        return warn
    try:
        atomic_write_text(root / hs.sidecar_for(rel), text)
    except Exception as e:  # noqa: BLE001 - a stamp never fails the note write
        return f"history not stamped ({type(e).__name__}: {e})"
    return None


def sidecar_after_write(root: Path, rel: str, before: str | None, after: str) -> tuple[str | None, str | None]:
    """The sidecar text :func:`stamp_after_write` would write, without writing it.

    Returns ``(text or None, warning or None)``. Multi-note transactions
    (``edit_notes``) stage the text in the same :class:`note_txn.NoteTxn` as the notes.
    """
    if before is None or not rel.lower().endswith(".md") or before == after:
        return None, None
    side_rel = hs.sidecar_for(rel)
    try:
        from apo_engine.concepts import class_for_fm

        c = _contract_of(root)
        if c is None:
            return None, None
        a, b = _split(before), _split(after)
        if "living" not in (class_for_fm(c, rel, b[0]), class_for_fm(c, rel, a[0])):
            return None, None
        parts = _claim_parts(c, a, b)
        if any(" (none) \u2192 " in p or p.endswith(" \u2192 (none)") for p in parts):
            # A key appeared or vanished: maybe OKF autofill (title, type mirror), which
            # some writers run and some don't. Compare both sides through the pipeline.
            parts = _claim_parts(c, _split(_normalized(root, rel, before)), _split(_normalized(root, rel, after)))
        if not parts:
            return None, None
        side = root / side_rel
        doc = hs.load(side.read_text(encoding="utf-8"), document=rel) if side.exists() else hs.empty(rel)
        doc, what = hs.stamp(doc, author=author(), parts=parts, cause=current_cause(), every=_every_hit(c, a, b))
        return (hs.dump(doc) if what != "noop" else None), None
    except hs.SidecarError as e:
        return None, f"history not stamped: {side_rel} is not a valid sidecar ({e}); fix or remove it"
    except Exception as e:  # noqa: BLE001 - a stamp never fails the note write
        return None, f"history not stamped ({type(e).__name__}: {e})"


def carry_on_move(root: Path, src: str, dst: str) -> str | None:
    """Move ``src``'s sidecar beside ``dst`` and rewrite ``document``. Call inside the move's lock.

    Sidecars belong to Markdown notes only: ``x.yaml`` and ``x.md`` would share one.
    """
    if not hs.has_sidecar(src):
        return None
    s = root / hs.sidecar_for(src)
    if not s.exists():
        return None
    if not hs.has_sidecar(dst):
        return f"history sidecar left at {hs.sidecar_for(src)}: {dst} is not a Markdown note"
    d = root / hs.sidecar_for(dst)
    try:
        doc = hs.load(s.read_text(encoding="utf-8"), document=dst)
        d.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(d, hs.dump(doc))
        s.unlink()
        return None
    except ValueError:  # SidecarError or undecodable bytes
        try:  # not ours to rewrite: move the bytes, lint reports the shape
            os.replace(s, d)
            return f"history sidecar moved as is: {hs.sidecar_for(dst)} is not a valid sidecar"
        except OSError as e:
            return f"history sidecar not moved ({e}); it is now an orphan at {hs.sidecar_for(src)}"
    except OSError as e:
        return f"history sidecar not moved ({e}); it is now an orphan at {hs.sidecar_for(src)}"


def remove_with_note(root: Path, rel: str) -> str | None:
    """Delete the note's sidecar (git keeps it). Call inside the delete's lock."""
    if not hs.has_sidecar(rel):
        return None
    s = root / hs.sidecar_for(rel)
    try:
        s.unlink(missing_ok=True)
        return None
    except OSError as e:
        return f"history sidecar not removed ({e}); it is now an orphan at {hs.sidecar_for(rel)}"


def stage_move_sidecars(txn: Any, root: Path, src: str, dst: str, *, overwrite: bool, dst_note: bool) -> str | None:
    """Add the history-sidecar ops of ``move_note(src, dst)`` to ``txn``. Returns a warning or None.

    The moved note's sidecar follows it. ``overwrite=true`` over a live note keeps
    that note's history (P2.4): its milestones first, the moved note's after,
    then one milestone for the merge. An orphan sidecar at ``dst`` (no note) is dropped.
    """
    if not (hs.has_sidecar(src) and hs.has_sidecar(dst)):
        s = root / hs.sidecar_for(src) if hs.has_sidecar(src) else None
        if s is not None and s.exists():
            return f"history sidecar left at {hs.sidecar_for(src)}: {dst} is not a Markdown note"
        return None
    src_side, dst_side = root / hs.sidecar_for(src), root / hs.sidecar_for(dst)
    warn: str | None = None
    dst_doc: dict[str, Any] | None = None
    if overwrite and dst_note and dst_side.exists():
        try:
            dst_doc = hs.load(dst_side.read_text(encoding="utf-8"), document=dst)
        except ValueError:
            warn = f"{hs.sidecar_for(dst)} is not a valid sidecar; its history was not merged"
    if src_side.exists():
        try:
            doc = hs.load(src_side.read_text(encoding="utf-8"), document=dst)
            if dst_doc is not None:
                doc = hs.merge_into(dst_doc, doc, document=dst, src=src, author=author())
            txn.write(dst_side, hs.dump(doc))
            txn.delete(src_side)
        except ValueError:  # not ours to rewrite: move the bytes, lint reports the shape
            txn.rename(src_side, dst_side)
            warn = f"history sidecar moved as is: {hs.sidecar_for(dst)} is not a valid sidecar"
            if dst_doc is not None:
                warn += f"; the replaced note's history was lost (git has {hs.sidecar_for(dst)})"
    elif dst_doc is not None:
        txn.write(dst_side, hs.dump(hs.merge_into(dst_doc, None, document=dst, src=src, author=author())))
    elif overwrite and not dst_note and dst_side.exists():
        txn.delete(dst_side)
    return warn
