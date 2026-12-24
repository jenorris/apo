"""Telemetry extension: tool-use metrics (SQLite / OTLP), the telemetry contract and `vault(action=stats)`."""

from __future__ import annotations

from typing import Any

from apo_engine.extensions import Extension


class TelemetryExtension(Extension):
    name = "telemetry"
    summary = "Tool-use metrics (APO_TOOL_METRICS, SQLite or OTLP), telemetry contract, vault(action=stats) KPIs."

    def mcp_middleware(self, slot: str, **ctx: Any) -> list[Any]:
        if slot != "observe":
            return []
        from apo_engine.ext.telemetry.tool_metrics_middleware import ToolMetricsMiddleware

        return [ToolMetricsMiddleware(vault_resolver=ctx.get("vault_resolver"))]

    def on_event(self, name: str, payload: dict[str, Any]) -> None:
        if name == "tool_call":
            from apo_engine.ext.telemetry import tool_metrics

            tool_metrics.record_call(**payload)

    def contract_checkers(self) -> dict[str, Any]:
        from apo_engine.ext.telemetry.telemetry_contract import check_contract

        return {"telemetry-contract": check_contract}

    def vault_actions(self) -> dict[str, Any]:
        return {"stats": _vault_stats}


def _vault_stats(*, vault: str = "", days: int | None = 7, **_: Any) -> dict[str, Any]:
    from apo_engine.ext.telemetry import telemetry_ops
    from apo_engine.ops_common import OpsError, _binding, _err

    key = (vault or "").strip()
    try:
        b = _binding(key) if key else _binding("")
    except OpsError as e:
        return _err(error=e.code, message=e.message)
    if days is not None and days < 0:
        return _err(error="bad_request", message="days must be >= 0 or null")
    out = telemetry_ops.vault_stats(
        vault_root=b.resolved().root,
        collection=b.collection,
        days=days,
    )
    out["vault"] = b.name
    return out
