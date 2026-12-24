"""Skill and Upstream catalog lint.

Vaults can record two kinds of catalog note:

* ``okf_type: Skill`` — one agent skill installed on a host: ``name``,
  ``hosts``, ``installs: [{host, path, sha, …}]``, ``upstream`` (a link to an
  Upstream note, a URL, or ``local``), and ``status``.
* ``okf_type: Upstream`` — one external source something depends on: ``url``,
  ``kind``, ``pin``, ``checked_at`` and ``cadence``.

This module reads those records and reports what has gone stale. It never
touches the network or host paths outside the vault. Scanning hosts and
comparing pins with upstream is a scheduler's job (Cecil); Apo only validates
what was recorded.

Opt-in ``skill-contract`` (``system/contracts/skill-contract.schema.yaml``)::

    derive_known_skills: true      # feed Skill names into link.unknown_skill
    known_skill_vaults: [grid]     # vaults whose Skill records count (default: this one)
    also_known: [code-review]      # built-in / plugin skills with no Skill record

Without that contract, ``link.unknown_skill`` stays a no-op unless the caller
passes ``known_skills`` explicitly, exactly as before.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Callable, Iterable

import yaml

from apo_engine.flaws import Flaw, suggest_fields

SKILL_CONTRACT_ID = "skill-contract"

CADENCE_DAYS = {"daily": 1, "weekly": 7, "monthly": 30, "quarterly": 91}

_NO_UPSTREAM = {"", "unknown", "none", "?"}


def _frontmatter(path: Path) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    if not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end < 0:
        return None
    try:
        data = yaml.safe_load(text[3:end])
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def iter_records(
    vault_root: Path, okf_type: str, *, folder: str = ""
) -> Iterable[tuple[str, dict[str, Any]]]:
    """Yield ``(rel_path, frontmatter)`` for every note stamped ``okf_type``."""
    from apo_engine.ext.okf.okf_cli import iter_notes

    root = vault_root.resolve()
    marker = f"okf_type: {okf_type}"
    prefix = folder.strip("/")
    for note in iter_notes(root):
        if note.suffix != ".md":
            continue
        rel = note.resolve().relative_to(root).as_posix()
        if prefix and not (rel == prefix or rel.startswith(prefix + "/")):
            continue
        try:
            head = note.read_text(encoding="utf-8", errors="replace")[:4096]
        except OSError:
            continue
        if marker not in head:
            continue
        fm = _frontmatter(note)
        if fm and str(fm.get("okf_type") or "").strip() == okf_type:
            yield rel, fm


def _as_date(raw: Any) -> dt.date | None:
    if isinstance(raw, dt.datetime):
        return raw.date()
    if isinstance(raw, dt.date):
        return raw
    text = str(raw or "").strip()[:10]
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def _record_name(rel: str, fm: dict[str, Any]) -> str:
    """``name`` field, else the file stem, else (for ``…/x/SKILL.md``) the dir."""
    name = str(fm.get("name") or "").strip()
    if name:
        return name
    p = Path(rel)
    return p.parent.name if p.stem.upper() == "SKILL" and p.parent.name else p.stem


def _installs(fm: dict[str, Any]) -> list[dict[str, Any]]:
    raw = fm.get("installs")
    if not isinstance(raw, list):
        return []
    return [i for i in raw if isinstance(i, dict)]


def skill_flaws(
    vault_root: Path, *, vault: str = "", folder: str = ""
) -> list[Flaw]:
    """``skill.*`` findings over this vault's Skill records."""
    out: list[Flaw] = []
    by_name: dict[str, list[str]] = {}
    for rel, fm in iter_records(vault_root, "Skill", folder=folder):
        name = _record_name(rel, fm)
        by_name.setdefault(name, []).append(rel)
        installs = _installs(fm)
        status = str(fm.get("status") or "").strip().lower()

        per_host: dict[str, list[dict[str, Any]]] = {}
        for inst in installs:
            per_host.setdefault(str(inst.get("host") or ""), []).append(inst)
        for host, items in per_host.items():
            if len(items) < 2:
                continue
            shas = {str(i.get("sha") or "") for i in items}
            drift = len(shas) > 1
            out.append(
                Flaw(
                    code="skill.duplicate_install",
                    severity="warn" if drift else "info",
                    path=rel,
                    message=(
                        f"{name!r} is installed {len(items)}x for host {host!r}"
                        + (" and the copies differ" if drift else " (identical copies)")
                    ),
                    evidence={
                        "name": name,
                        "host": host,
                        "paths": [i.get("path") for i in items],
                        "shas": sorted(shas),
                    },
                    vault=vault or None,
                )
            )

        if installs and status in {"retired", "deprecated"}:
            out.append(
                Flaw(
                    code=f"skill.{status}_installed",
                    severity="warn" if status == "retired" else "info",
                    path=rel,
                    message=f"{name!r} is {status} but still installed in {len(installs)} place(s)",
                    evidence={"name": name, "paths": [i.get("path") for i in installs]},
                    vault=vault or None,
                )
            )

        upstream = str(fm.get("upstream") or "").strip()
        if upstream.lower() in _NO_UPSTREAM:
            out.append(
                Flaw(
                    code="skill.no_upstream",
                    severity="info",
                    path=rel,
                    message=f"{name!r} has no upstream; link an Upstream note or set `local`",
                    evidence={"name": name, "upstream": upstream or None},
                    suggested_op=suggest_fields(rel, values={"upstream": "local"}),
                    vault=vault or None,
                )
            )

    for name, rels in by_name.items():
        if len(rels) > 1:
            for rel in rels:
                out.append(
                    Flaw(
                        code="skill.duplicate_record",
                        severity="warn",
                        path=rel,
                        message=f"{len(rels)} Skill records claim the name {name!r}",
                        evidence={"name": name, "paths": rels},
                        vault=vault or None,
                    )
                )
    return out


def upstream_flaws(
    vault_root: Path,
    *,
    vault: str = "",
    folder: str = "",
    today: dt.date | None = None,
) -> list[Flaw]:
    """``upstream.*`` findings: records whose check is overdue or never ran."""
    today = today or dt.date.today()
    out: list[Flaw] = []
    for rel, fm in iter_records(vault_root, "Upstream", folder=folder):
        cadence = str(fm.get("cadence") or "").strip().lower()
        days = CADENCE_DAYS.get(cadence)
        if days is None:
            continue  # manual / unknown cadence: nothing to enforce
        checked = _as_date(fm.get("checked_at"))
        title = fm.get("title") or rel
        if checked is None:
            out.append(
                Flaw(
                    code="upstream.never_checked",
                    severity="info",
                    path=rel,
                    message=f"{title}: cadence {cadence} but no checked_at",
                    evidence={"url": fm.get("url"), "cadence": cadence},
                    vault=vault or None,
                )
            )
            continue
        due = checked + dt.timedelta(days=days)
        if due < today:
            out.append(
                Flaw(
                    code="upstream.overdue",
                    severity="warn",
                    path=rel,
                    message=f"{title}: {cadence} check was due {due.isoformat()}",
                    evidence={
                        "url": fm.get("url"),
                        "pin": fm.get("pin"),
                        "checked_at": checked.isoformat(),
                        "due": due.isoformat(),
                        "days_overdue": (today - due).days,
                    },
                    vault=vault or None,
                )
            )
    return out


def lint_catalog(
    vault_root: Path, *, vault: str = "", folder: str = ""
) -> list[Flaw]:
    return skill_flaws(vault_root, vault=vault, folder=folder) + upstream_flaws(
        vault_root, vault=vault, folder=folder
    )


def skill_contract(vault_root: Path) -> dict[str, Any] | None:
    from apo_engine import vault_contracts

    entry = vault_contracts.discover_contracts(vault_root).get(SKILL_CONTRACT_ID)
    if not entry or not entry.get("ok"):
        return None
    data = entry.get("data")
    return data if isinstance(data, dict) else None


def derive_known_skills(
    vault_root: Path,
    *,
    vault: str = "",
    resolve_root: Callable[[str], Path | None] | None = None,
) -> list[str] | None:
    """Known skill names for ``link.unknown_skill``, or None when not opted in.

    ``resolve_root`` maps a vault id to its root; ids it cannot resolve are
    skipped, so a missing vault narrows the list rather than failing lint.
    """
    contract = skill_contract(vault_root)
    if not contract or not contract.get("derive_known_skills"):
        return None
    names: set[str] = {
        str(n).strip() for n in (contract.get("also_known") or []) if str(n).strip()
    }
    sources = contract.get("known_skill_vaults") or [vault or ""]
    for vid in sources:
        vid = str(vid or "").strip()
        root: Path | None
        if not vid or vid == vault:
            root = vault_root
        elif resolve_root is not None:
            root = resolve_root(vid)
        else:
            root = None
        if root is None:
            continue
        for rel, fm in iter_records(root, "Skill"):
            names.add(_record_name(rel, fm))
    names.discard("")
    return sorted(names)
