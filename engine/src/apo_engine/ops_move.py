"""``move_note``: move a note inside its vault, links following (D14).

Split from ``ops_place`` when the move grew a link planner (``link_rewrite``)
and a multi-file transaction (``note_txn``). ``ops_place.place_note`` calls in.
"""

from __future__ import annotations

from apo_engine import reply_keys as rk

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from apo_engine import vaults

from apo_engine import deferred as index_deferred
from apo_engine.atomic_io import note_write_lock
from apo_engine.ops_common import (
    _err,
    _io_error,
    _mtime,
    _require_note_path,
    _resolve_binding_and_rel,
    _safe_resolve,
    OpsError,
)
from apo_engine.ops_guard import (
    _finalize_write,
)
from apo_engine import ops_guard  # seams tests patch: call through the module


def move_note(
    src: str,
    dst: str,
    *,
    overwrite: bool = False,
    expected_modified: float | None = None,
    rewrite_links: bool = True,
    vault: str = "",
) -> dict[str, Any]:
    """Move a note inside its vault (D14: links follow the move).

    With ``rewrite_links`` (the default) every in-vault link the move would break
    or retarget is rewritten. The note, its history sidecar and each rewritten
    referrer change in one :class:`note_txn.NoteTxn`: all of them or none.
    """
    try:
        b_src, src = _resolve_binding_and_rel(src, vault)
        b_dst, dst = _resolve_binding_and_rel(dst, vault, write=True)
        if b_src.name != b_dst.name:
            raise OpsError(
                "bad_request",
                f"src vault {b_src.name!r} conflicts with dst vault {b_dst.name!r}",
            )
        b = b_src
        root = b.resolved().root
        src_full = _safe_resolve(root, src)
        dst_full = _safe_resolve(root, dst)
    except OpsError as e:
        return _err(src=src, dst=dst, error=e.code, message=e.message)
    except ValueError as e:
        return _err(src=src, dst=dst, error="bad_path", message=str(e))

    try:
        _require_note_path(src, root=root, full=src_full)
        _require_note_path(dst, root=root, full=dst_full)
    except OpsError as e:
        return _err(src=src, dst=dst, error=e.code, message=e.message)

    from apo_engine import vaults

    # The planner reads the vault's ignore list and link-field contract through
    # the bound vault: bind b, or a move in a non-default vault uses the default's.
    with vaults.bind(b):
        return _move_bound(b, root, src, dst, src_full, dst_full,
                           overwrite=overwrite, expected_modified=expected_modified,
                           rewrite_links=rewrite_links)


def _move_bound(
    b: "vaults.VaultBinding",
    root: Path,
    src: str,
    dst: str,
    src_full: Path,
    dst_full: Path,
    *,
    overwrite: bool,
    expected_modified: float | None,
    rewrite_links: bool,
) -> dict[str, Any]:
    from apo_engine import link_rewrite, note_txn

    recovered = note_txn.recover()

    def _plan() -> link_rewrite.MovePlan:
        return link_rewrite.plan_move(root, src, dst, reader=_index_reader(b))

    lock_rels: set[str] = {src, dst}
    if rewrite_links:
        try:
            lock_rels |= _plan().lock_paths
        except OSError as e:
            return _io_error(e, src_full, src, src=src, dst=dst)
    for _attempt in range(3):
        lock_paths = [src_full, dst_full, *(_safe_resolve(root, r) for r in sorted(lock_rels - {src, dst}))]
        with note_write_lock(*lock_paths):
            out = _move_locked(
                b, root, src, dst, src_full, dst_full,
                overwrite=overwrite, expected_modified=expected_modified,
                plan_fn=_plan if rewrite_links else None, locked=lock_rels,
            )
        if out.get("error") != "_relock":
            break
        lock_rels |= set(out["paths"])
    else:
        return _err(src=src, dst=dst, error="busy",
                    message="notes linking to src kept changing; retry the move")
    done = [r for r in recovered if r.get("action") in ("rolled_back", "finished")]
    if done and out.get("ok"):
        out["recovered_txns"] = len(done)
    return out


def _index_reader(b: "vaults.VaultBinding"):
    """Read-only index connection for ``b``, or None (the planner then scans every note)."""
    import sqlite3

    from apo_engine import vaults
    from apo_engine.index_db import reader_connect

    if not Path(b.resolved().index).exists():
        return None
    try:
        with vaults.bind(b):
            return reader_connect()
    except (sqlite3.Error, OSError):
        return None


def _move_locked(
    b: "vaults.VaultBinding",
    root: Path,
    src: str,
    dst: str,
    src_full: Path,
    dst_full: Path,
    *,
    overwrite: bool,
    expected_modified: float | None,
    plan_fn: Any,
    locked: set[str],
) -> dict[str, Any]:
    """Body of :func:`move_note` once every path it may touch is locked."""
    from apo_engine import history_sidecar as _hs
    from apo_engine import note_txn
    from apo_engine.history_stamp import stamp_after_write

    if not src_full.exists():
        return _err(src=src, dst=dst, error="not_found", message=f"source note not found: {src}")
    if (guard := ops_guard._check_mtime(src_full, expected_modified, src)):
        return {**guard, "src": src, "dst": dst}
    if dst_full.exists() and not overwrite:
        return _err(src=src, dst=dst, error="destination_exists", message="pass overwrite=true to replace")

    md_move = _hs.has_sidecar(src) and _hs.has_sidecar(dst)
    src_side = root / _hs.sidecar_for(src) if _hs.has_sidecar(src) else None
    dst_side = root / _hs.sidecar_for(dst) if _hs.has_sidecar(dst) else None
    if (
        md_move
        and dst_side is not None and dst_side.exists()
        and not (src_side is not None and src_side.exists())
        and not overwrite
    ):
        return _err(
            src=src,
            dst=dst,
            error="destination_exists",
            message=f"{_hs.sidecar_for(dst)} (a history sidecar) exists; pass overwrite=true to replace",
        )

    plan = None
    if plan_fn is not None:
        try:
            plan = plan_fn()
        except OSError as e:
            return _io_error(e, src_full, src, src=src, dst=dst)
        extra = plan.lock_paths - locked
        if extra:
            return {"ok": False, "error": "_relock", "paths": sorted(extra)}
        if plan.problems:
            return _err(
                src=src, dst=dst, error="link_rewrite_failed",
                message=(
                    "the move would leave links it cannot rewrite safely; nothing was changed. "
                    "Fix the listed links, or pass rewrite_links=false to move without rewriting"
                ),
                problems=plan.problems[:20],
            )

    txn = note_txn.NoteTxn()
    edits = plan.edits if plan is not None else {}
    for rel, edit in edits.items():
        txn.write(root / rel, edit.after)  # src's own edit lands before the rename moves it
    txn.rename(src_full, dst_full)
    hist_warn: str | None = None
    # overwrite=true over a live note keeps that note's history (P2.4): its
    # milestones first, the moved note's after, then one milestone for the merge.
    dst_doc: dict[str, Any] | None = None
    if overwrite and md_move and dst_full.exists() and dst_side is not None and dst_side.exists():
        try:
            dst_doc = _hs.load(dst_side.read_text(encoding="utf-8"), document=dst)
        except ValueError:
            dst_doc = None
            hist_warn = f"{_hs.sidecar_for(dst)} is not a valid sidecar; its history was not merged"
    if src_side is not None and src_side.exists():
        if dst_side is None:
            hist_warn = f"history sidecar left at {_hs.sidecar_for(src)}: {dst} is not a Markdown note"
        else:
            try:
                doc = _hs.load(src_side.read_text(encoding="utf-8"), document=dst)
                if dst_doc is not None:
                    doc = _hs.merge_into(dst_doc, doc, document=dst, src=src, author=_author())
                txn.write(dst_side, _hs.dump(doc))
                txn.delete(src_side)
            except ValueError:  # not ours to rewrite: move the bytes, lint reports the shape
                txn.rename(src_side, dst_side)
                hist_warn = f"history sidecar moved as is: {_hs.sidecar_for(dst)} is not a valid sidecar"
                if dst_doc is not None:
                    hist_warn += f"; the replaced note's history was lost (git has {_hs.sidecar_for(dst)})"
    elif dst_doc is not None and dst_side is not None:
        txn.write(dst_side, _hs.dump(_hs.merge_into(dst_doc, None, document=dst, src=src, author=_author())))
    elif md_move and overwrite and dst_side is not None and dst_side.exists() and not dst_full.exists():
        txn.delete(dst_side)  # an orphan sidecar (no note at dst): nothing to keep it for

    src_abs = str(src_full.resolve())
    try:
        txn.commit()
    except note_txn.TxnError as e:
        cause = e.cause if isinstance(e.cause, OSError) else OSError(str(e.cause or e))
        if e.rolled_back:  # nothing changed on disk
            return _io_error(cause, dst_full, dst, src=src, dst=dst)
        reason = str(cause.strerror or type(cause).__name__)
        return _err(
            src=src, dst=dst, error="txn_incomplete",
            message=(
                f"move to {dst} failed and could not be undone yet ({reason}); "
                "the next move or watcher start rolls it back"
            ),
        )

    warnings: list[str] = []
    rewritten: list[dict[str, Any]] = []
    for rel, edit in edits.items():
        at = dst if rel == src else rel
        rewritten.append({"path": at, "links": edit.links})
        if (w := stamp_after_write(root, at, edit.before, edit.after)):
            warnings.append(w)
        if rel != src:
            ops_guard._enqueue_index(b, root / rel)
    purged = ops_guard._enqueue_purge(b, Path(src_abs))
    index_deferred.requeue_move(b.collection, src_abs, str(dst_full.resolve()))

    out: dict[str, Any] = {
        "ok": True,
        "src": src,
        "dst": dst,
        "index_purged": purged,
        rk.MODIFIED: _mtime(dst_full),
        "vault": b.name,
    }
    if plan is not None:
        if rewritten:  # D6b: omit default-valued keys
            out["links_rewritten"] = rewritten
        if plan.retargeted:
            out["links_retargeted"] = plan.retargeted[:20]
            warnings.append(
                f"{len(plan.retargeted)} link(s) to the replaced {dst} now point at the moved note"
            )
        foreign = _foreign(b, src, dst_full)
        if foreign:
            out["links_not_rewritten"] = foreign
            warnings.append(f"{len(foreign)} link(s) from other vaults still name {src}; edit them there")
    if not purged:
        warnings.insert(0, "purge not queued — watcher may retain stale chunks")
    if hist_warn:
        warnings.append(hist_warn)
    if warnings:
        out["warning"] = " | ".join(warnings)
    return _finalize_write(out, vault=b.name, path=dst, expected_modified=expected_modified)


def _author() -> str:
    from apo_engine.history_stamp import author

    return author()


def _foreign(b: "vaults.VaultBinding", src: str, dst_full: Path) -> list[dict[str, Any]]:
    """Links from other vaults to the old path (reported, never rewritten: D14)."""
    from apo_engine import link_rewrite

    try:
        fm, _ = link_rewrite._parse(src, dst_full.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        fm = None
    return link_rewrite.foreign_referrers(b.name, src, link_rewrite._title_key(fm))
