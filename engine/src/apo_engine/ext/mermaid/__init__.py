"""Mermaid extension: diagram indexing (fenced blocks and ``.mmd`` notes), node reads, validation."""

from __future__ import annotations

from typing import Any

from apo_engine.extensions import Extension


class MermaidExtension(Extension):
    name = "mermaid"
    summary = "Mermaid diagrams: node/edge chunks for fences and .mmd notes, read_note(format=node), mermaid-contract validation."

    def services(self) -> dict[str, Any]:
        from apo_engine.ext.mermaid import api

        return {"mermaid": api}

    def contract_checkers(self) -> dict[str, Any]:
        from apo_engine.ext.mermaid.mermaid_contract import check_contract

        return {"mermaid-contract": check_contract}
