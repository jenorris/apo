"""Publish lean tool schemas: drop what ``null`` adds to every optional param.

Pydantic renders ``x: str | None = None`` as
``{"anyOf": [{"type": "string"}, {"type": "null"}], "default": null}`` (55 chars)
where ``{"type": "string"}`` (15) says the same to a model: omit the param for
"none". The published ``tools/list`` schema is rewritten that way; validation
still runs on the function signature, so an explicit ``null`` is accepted.
"""

from __future__ import annotations

import copy
from typing import Any

from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext

_NULL = {"type": "null"}

# 0.45.2: params still accepted (validation runs on the function signature) but
# no longer published, so agents learn the 1.0 name. expected_mtime is
# expected_modified's 0.45 name (forward_compat).
HIDDEN_PARAMS = frozenset({"expected_mtime"})


def hide_params(schema: dict) -> dict:
    """Drop ``HIDDEN_PARAMS`` from a tool's top-level ``properties``."""
    props = schema.get("properties")
    if isinstance(props, dict) and HIDDEN_PARAMS & props.keys():
        schema["properties"] = {k: v for k, v in props.items() if k not in HIDDEN_PARAMS}
        if isinstance(schema.get("required"), list):
            schema["required"] = [r for r in schema["required"] if r not in HIDDEN_PARAMS]
    return schema


def slim_schema(node: Any) -> Any:
    """Return ``node`` with nullable-optional unions collapsed (recursively)."""
    if isinstance(node, list):
        return [slim_schema(x) for x in node]
    if not isinstance(node, dict):
        return node
    node = {k: slim_schema(v) for k, v in node.items()}
    arms = node.get("anyOf")
    if isinstance(arms, list) and len(arms) == 2 and _NULL in arms and node.get("default", 0) is None:
        other = arms[0] if arms[1] == _NULL else arms[1]
        rest = {k: v for k, v in node.items() if k not in ("anyOf", "default")}
        merged = dict(other) if isinstance(other, dict) else {}
        merged.update(rest)  # keep the param's own description
        return merged
    return node


class SchemaSlimMiddleware(Middleware):
    async def on_list_tools(self, context: MiddlewareContext, call_next: CallNext[Any, Any]) -> Any:
        tools = await call_next(context)
        out = []
        for t in tools:
            params = getattr(t, "parameters", None)
            if isinstance(params, dict):
                t = t.model_copy(update={"parameters": hide_params(slim_schema(copy.deepcopy(params)))})
            out.append(t)
        return out
