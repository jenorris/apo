"""``edit_notes``: several ``edit_note`` changes as one all-or-nothing write (P2.5).

Each item has ``edit_note``'s fields (``path``, ``if_match``, ``frontmatter_patch``,
``edits``, ``append``, ``heading``, ``position``) and the same meaning. The batch:

1. checks every item's shape, path and vault (one vault per batch);
2. locks every note, then checks every item's ``if_match`` against the file;
3. computes every new text in memory (the same patch, OKF and format steps
   ``patch_note`` and ``append_note`` run), plus each history-sidecar stamp;
4. commits all notes and sidecars in one :class:`note_txn.NoteTxn`.

Any failure in steps 1–3 writes nothing and the reply lists every failing item.
A failure in step 4 rolls the whole transaction back (or leaves a journal that
:func:`note_txn.recover` rolls back on the next move, batch or watcher start).

One shared ``cause`` reaches every item's milestone through the stamp context the
MCP tool binds (``history_stamp.stamp_context``); the ``cause`` argument here is unused.
"""
from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Any

from apo_engine import ops_edit, refusal_hints

MAX_ITEMS = 500
_ITEM_KEYS = frozenset({"path", "if_match", "frontmatter_patch", "edits", "append", "heading", "position"})


class _ItemError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class _Item:
    __slots__ = ("index", "path", "rel", "full", "em", "fm_patch", "edits", "append", "heading", "position",
                 "ops", "before", "after", "old_title", "partial")

    def __init__(self, index: int, path: str):
        self.index = index
        self.path = path
        self.rel = ""
        self.full: Path | None = None
        self.em: float | None = None
        self.fm_patch: dict[str, Any] | None = None
        self.edits: list[dict[str, Any]] | None = None
        self.append: str | None = None
        self.heading: str | None = None
        self.position: str | None = None
        self.ops: list[dict[str, Any]] = []
        self.before = ""
        self.after = ""
        self.old_title: str | None = None
        self.partial = False


def _fail(index: int, path: Any, error: str, message: str) -> dict[str, Any]:
    return {"index": index, "path": path, "error": error, "message": message}


def _refuse(failed: list[dict[str, Any]], total: int, vault: str | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "ok": False,
        "error": "batch_failed",
        "message": f"{len(failed)} of {total} item(s) failed; nothing was written",
        "failed": failed[:50],
    }
    if len(failed) > 50:
        out["failed_more"] = len(failed) - 50
    if vault:
        out["vault"] = vault
    return out


def _same_file_key(full: Path) -> Any:
    """Identity of the file ``full`` names: (device, inode) when it exists, so case
    aliases on a case-insensitive filesystem (``N/A.md`` vs ``n/a.md``) and hard
    links count as one note; else the casefolded resolved path."""
    try:
        st = full.stat()
        return ("inode", st.st_dev, st.st_ino)
    except OSError:
        return ("path", unicodedata.normalize("NFC", str(full)).casefold())


def edit_notes(items: list[Any], *, vault: str = "", cause: str | None = None) -> dict[str, Any]:
    out = _edit_notes(items, vault=vault, cause=cause)
    # The note locks are free again: looking up near matches must not hold up other writers.
    missing = [f for f in out.get("failed") or [] if f["error"] == "not_found"]
    if missing and out.get("vault"):
        hints = refusal_hints.missing_notes([f["path"] for f in missing], out["vault"])
        for f in missing:
            f.update(hints[f["path"]])
    return out


def _edit_notes(items: list[Any], *, vault: str, cause: str | None) -> dict[str, Any]:
    from apo_engine import note_txn, txn_recovery
    from apo_engine.atomic_io import note_write_lock
    from apo_engine.ops_common import OpsError, _require_note_path, _resolve_binding_and_rel, _safe_resolve

    del cause  # bound by the caller via history_stamp.stamp_context
    if not isinstance(items, list) or not items:
        return {"ok": False, "error": "bad_request", "message": "items must be a non-empty list"}
    if len(items) > MAX_ITEMS:
        return {"ok": False, "error": "bad_request", "message": f"items holds {len(items)}; the max is {MAX_ITEMS}"}

    # 1. shape, ops, path, vault ------------------------------------------------
    failed: list[dict[str, Any]] = []
    prepared: list[_Item] = []
    binding = None
    seen: dict[Any, int] = {}
    for i, raw in enumerate(items):
        if hasattr(raw, "model_dump"):
            raw = raw.model_dump(mode="python", exclude_none=True)
        if not isinstance(raw, dict):
            failed.append(_fail(i, None, "bad_request", "each item must be an object"))
            continue
        path = raw.get("path")
        if not isinstance(path, str) or not path.strip():
            failed.append(_fail(i, None, "bad_request", "path is required"))
            continue
        it = _Item(i, path.strip())
        extra = sorted(set(raw) - _ITEM_KEYS)
        if extra:
            failed.append(_fail(i, it.path, "bad_request", f"unknown key(s): {', '.join(extra)}"))
            continue
        it.em, bad = ops_edit._precondition(raw.get("if_match"))
        it.partial = ops_edit.is_partial(raw.get("if_match"))
        if bad:
            failed.append(_fail(i, it.path, bad["error"], bad["message"]))
            continue
        it.fm_patch, it.edits, it.append = raw.get("frontmatter_patch"), raw.get("edits"), raw.get("append")
        it.heading, it.position = raw.get("heading"), raw.get("position")
        if it.position not in (None, "start", "end"):
            failed.append(_fail(i, it.path, "bad_request", "position must be start or end"))
            continue
        if not (it.fm_patch or it.edits or it.append):
            failed.append(_fail(i, it.path, "bad_request", "nothing to do: pass frontmatter_patch, edits or append"))
            continue
        if it.fm_patch is not None and not isinstance(it.fm_patch, dict):
            failed.append(_fail(i, it.path, "bad_request", "frontmatter_patch must be an object"))
            continue
        if it.edits is not None and not isinstance(it.edits, list):
            failed.append(_fail(i, it.path, "bad_request", "edits must be a list"))
            continue
        if it.append is not None and not isinstance(it.append, str):
            failed.append(_fail(i, it.path, "bad_request", "append must be a string"))
            continue
        it.ops, bad = ops_edit._edit_ops(it.path, it.edits, it.heading)
        if bad:
            failed.append(_fail(i, it.path, bad["error"], bad["message"]))
            continue
        try:
            b, it.rel = _resolve_binding_and_rel(it.path, vault, write=True)
            root = b.resolved().root
            it.full = _safe_resolve(root, it.rel)
            _require_note_path(it.rel, root=root, full=it.full)
            # One spelling per note from here on (``./n/a.md``, ``n//a.md`` and a
            # symlink all name the resolved file): the sidecar, the reply and the
            # duplicate check below use it.
            it.rel = it.full.relative_to(root.resolve()).as_posix()
        except OpsError as e:
            failed.append(_fail(i, it.path, e.code, e.message))
            continue
        except ValueError as e:
            failed.append(_fail(i, it.path, "bad_path", str(e)))
            continue
        if binding is None:
            binding = b
        elif b.name != binding.name:
            failed.append(_fail(i, it.path, "bad_request",
                                f"one vault per batch: {b.name!r} is not {binding.name!r}"))
            continue
        key = _same_file_key(it.full)
        if key in seen:
            failed.append(_fail(i, it.path, "duplicate_path",
                                f"items[{seen[key]}] already edits {it.rel}; merge them into one item"))
            continue
        seen[key] = i
        prepared.append(it)
    vname = binding.name if binding is not None else None
    if failed or binding is None:
        return _refuse(failed, len(items), vname)

    b = binding
    root = b.resolved().root
    recovered = note_txn.recover()

    # 2–4 under every note's lock ------------------------------------------------
    with note_write_lock(*(it.full for it in prepared)):
        from apo_engine import ops_guard

        for it in prepared:
            assert it.full is not None
            if not it.full.exists():
                failed.append(_fail(it.index, it.rel, "not_found", "note not found"))
                continue
            if (guard := ops_guard._check_mtime(it.full, it.em, it.rel)):
                failed.append(_fail(it.index, it.rel, guard["error"], guard["message"]))
        if failed:
            return _refuse(failed, len(items), b.name)

        for it in prepared:
            try:
                it.before = it.full.read_text(encoding="utf-8")
                if it.fm_patch and "title" in it.fm_patch:
                    it.old_title = ops_edit.current_title(it.rel, b.name)
                it.after = _compute(b, root, it)
            except _ItemError as e:
                failed.append(_fail(it.index, it.rel, e.code, e.message))
            except (OSError, UnicodeDecodeError) as e:
                failed.append(_fail(it.index, it.rel, "io_error", str(e)))
        if failed:
            return _refuse(failed, len(items), b.name)

        from apo_engine import note_history as hs
        from apo_engine.note_history import sidecar_after_write

        txn = note_txn.NoteTxn()
        warnings: list[str] = []
        changed = [it for it in prepared if it.after != it.before]
        for it in changed:
            txn.write(it.full, it.after)
        for it in changed:
            side_text, warn = sidecar_after_write(root, it.rel, it.before, it.after)
            if side_text is not None:
                txn.write(root / hs.sidecar_for(it.rel), side_text)
            if warn:
                warnings.append(f"{it.rel}: {warn}")
        try:
            txn.commit()
        except note_txn.TxnError as e:
            cause_err = e.cause if e.cause is not None else e
            if e.rolled_back:
                return {"ok": False, "error": "io_error", "vault": b.name,
                        "message": f"batch rolled back, nothing was written: {cause_err}"}
            return {"ok": False, "error": "txn_incomplete", "vault": b.name,
                    "message": (f"batch failed and could not be undone yet ({cause_err}); "
                                "the next batch, move or watcher start rolls it back")}

        results: list[dict[str, Any]] = []
        for it in prepared:
            row: dict[str, Any] = {"path": it.rel, "etag": ops_edit.etag(it.full.stat().st_mtime, it.partial)}
            if it.after == it.before:
                row["noop"] = True
            else:
                ops_guard._enqueue_index(b, it.full)
            results.append(row)

    for it, row in zip(prepared, results):
        if it.old_title:
            w = ops_edit.attach_title_warning({"ok": True}, it.rel, b.name, it.old_title)
            if w.get("warning"):
                row["warning"] = w["warning"]
                row["tip"] = w["tip"]
    out: dict[str, Any] = {"ok": True, "written": len(changed), "results": results, "vault": b.name}
    if getattr(ops_guard._enqueue_state, "failed", False):
        ops_guard._enqueue_state.failed = False
        warnings.insert(0, ops_guard._ENQUEUE_FAILED_WARNING)
    n_recovered, kept_warning = txn_recovery.recovery_reply(recovered, root)
    if n_recovered:
        out["recovered_txns"] = n_recovered
    if kept_warning:
        warnings.append(kept_warning)
    if warnings:
        out["warning"] = " | ".join(warnings)
    return out


# ---------------------------------------------------------------- per-item text

def _compute(b: Any, root: Path, it: _Item) -> str:
    """The note's new text: ``edit_note``'s steps on ``it.before``, nothing written."""
    if it.edits:
        olds = [e["old"] for e in it.edits if "old" in e and not e.get("all")]
        bad = ops_edit._check_unique(it.rel, b.name, olds, it.heading)
        if bad:
            raise _ItemError(str(bad.get("error") or "bad_request"), str(bad.get("message") or ""))
    text = it.before
    ops = [*ops_edit._merge_ops(it.fm_patch or {}, ops_edit._frontmatter_of(it.rel, text)), *it.ops]
    if ops:
        text = _patch_text(b, root, it.rel, text, ops)
    if it.append and ops_edit._is_list_append(it.append, it.heading):
        pos = {"start": "first", "end": "last"}.get(it.position or "", "auto")
        text = _patch_text(b, root, it.rel, text, [{"op": "add_item", "heading": it.heading,
                                                    "item": it.append.strip("\n"), "position": pos}])
    elif it.append:
        text = _append_text(b, it.rel, text, it.append, it.heading, it.position)
    return text


def _patch_text(b: Any, root: Path, rel: str, text: str, ops: list[dict[str, Any]]) -> str:
    """``patch_note``'s compute path (no chunk hashes, no table ops): text in, text out."""
    from apo_engine import concepts
    from apo_engine.json_patch import apply_json_patch
    from apo_engine.markdown_patch import PatchError, apply_patch
    from apo_engine.note_format import is_json_catalog, is_yaml_note
    from apo_engine.ops_guard import _prepare_write_content
    from apo_engine.validation_hints import flatten_patch_failure_error
    from apo_engine.yaml_patch import apply_yaml_patch

    content = text
    ops = [dict(o) for o in ops]
    if not (is_yaml_note(rel) or is_json_catalog(rel)):
        from apo_engine.list_items import ListItemError
        from apo_engine.frontmatter_repair import apply_invalid_yaml_fix
        from apo_engine.concepts import prepare_ops

        if rel.lower().endswith(".md"):
            content = apply_invalid_yaml_fix(content)
        try:
            ops = prepare_ops(root, content, ops)
        except ListItemError as e:
            raise _ItemError(e.code, str(e)) from e
    try:
        if is_yaml_note(rel):
            result = apply_yaml_patch(content, ops, strict=True)
        elif is_json_catalog(rel):
            result = apply_json_patch(content, ops, strict=True)
        else:
            result = apply_patch(content, ops, strict=True)
    except PatchError as e:
        raise _ItemError(e.code, e.message) from e
    except TypeError as e:
        raise _ItemError("bad_request", str(e)) from e
    if not result.ok:
        err = flatten_patch_failure_error(result.error)
        raise _ItemError(err["error"], err["message"])
    if result.content == content:
        return text  # patch_note leaves an unchanged note alone
    if is_json_catalog(rel):
        return result.content
    okf = concepts.process_concept(vault_root=root, rel_path=rel, content=result.content, bump_timestamp=True)
    if not okf.ok:
        raise _ItemError(okf.error or "okf_validation", okf.message or "OKF validation failed")
    out, _flaws = _prepare_write_content(okf.content, path=rel, vault=b.name, okf_result=okf)
    return out


def _append_text(b: Any, rel: str, text: str, append: str, heading: str | None, position: str | None) -> str:
    """``append_note``'s compute path (path mode, no chunk hash): text in, text out."""
    from apo_engine.markdown_patch import PatchError, apply_append, normalize_lines
    from apo_engine.note_format import is_json_catalog, is_mmd_note, is_yaml_note
    from apo_engine.ops_guard import _prepare_write_content

    if is_yaml_note(rel) or is_mmd_note(rel) or is_json_catalog(rel):
        raise _ItemError("unsupported_format", "append is Markdown-only; use frontmatter_patch or edits")
    heading = (heading or "").strip() or None
    lines = normalize_lines(text)
    try:
        if heading:
            merged, _detail = apply_append(lines, append, heading=heading, position=position or "end")
        else:
            merged, _detail = apply_append(lines, append, heading=None, position=position or "end")
    except PatchError as e:
        raise _ItemError(e.code, e.message) from e
    new = "\n".join(merged)
    if text.endswith("\n") and not new.endswith("\n"):
        new += "\n"
    new, _flaws = _prepare_write_content(new, path=rel, vault=b.name, format_only=True)
    return new
