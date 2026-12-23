"""Core's view of typed notes (D24 S4): what the write path, link index and query views ask
about a note's type, answered by the OKF extension when it is loaded.

Core never imports :mod:`apo_engine.ext.okf`. Without the extension a write is stamped
by nobody (:class:`NoConcept`), there is no contract (``None``), and link indexing uses
the default link fields.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from apo_engine import extensions as apo_extensions


def _okf() -> Any | None:
    return apo_extensions.service("okf")


class NoConcept:
    """The write-path result when no extension stamps or validates typed notes."""

    ok = True
    error: str | None = None
    message: str | None = None
    enforcement = "off"
    okf_type: str | None = None

    def __init__(self, content: str) -> None:
        self.content = content
        self.violations: list[Any] = []
        self.warnings: list[str] = []

    def as_response_fields(self) -> dict[str, Any]:
        return {}


def process_concept(*, vault_root: Path, rel_path: str, content: str, bump_timestamp: bool = False) -> Any:
    """Stamp and validate a note about to be written; the content passes through without OKF."""
    okf = _okf()
    if okf is None:
        return NoConcept(content)
    return okf.process_concept(vault_root=vault_root, rel_path=rel_path, content=content, bump_timestamp=bump_timestamp)


def get_contract(vault_root: Path) -> Any | None:
    """The vault's parsed OKF contract, or None (no OKF extension, or no contract)."""
    okf = _okf()
    return okf.get_contract(vault_root) if okf is not None and vault_root is not None else None


def prepare_ops(root: Path | None, content: str, ops: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Type-profile defaults and guards on patch ops; unchanged without OKF."""
    okf = _okf()
    return okf.prepare_ops(root, content, ops) if okf is not None else ops


def link_scopes_for(contract: Any | None, rel_path: str) -> dict[str, tuple[str, str | None]]:
    okf = _okf()
    return okf.link_scopes_for(contract, rel_path) if okf is not None else {}


def link_fields_for(contract: Any | None, rel_path: str) -> tuple[tuple[str, str], ...]:
    okf = _okf()
    if okf is not None:
        return okf.link_fields_for(contract, rel_path)
    from apo_engine import links

    return links.DEFAULT_LINK_FIELDS


def link_fields_fingerprint(contract: Any | None) -> str:
    """Digest of the link-field declarations; the no-contract value matches OKF's for ``None``."""
    okf = _okf()
    if okf is not None:
        return okf.link_fields_fingerprint(contract)
    return hashlib.blake2b(json.dumps(None, sort_keys=True).encode("utf-8"), digest_size=8).hexdigest()


def registered_types(contract: Any | None) -> set[str]:
    okf = _okf()
    return okf.registered_types(contract) if okf is not None else set()


def class_for_fm(contract: Any | None, rel: str, fm: dict[str, Any]) -> str | None:
    """A note's history class (``living`` / ``record``) from its OKF type profile, or None."""
    okf = _okf()
    return okf.class_for_fm(contract, rel, fm) if okf is not None else None
