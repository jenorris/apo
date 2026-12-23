"""Auth extension: bearer tokens, OIDC personas and the token admin routes for the HTTP server."""

from __future__ import annotations

import os
from typing import Any

from apo_engine.extensions import Extension


class AuthExtension(Extension):
    name = "auth"
    summary = "HTTP auth: bearer tokens (APO_MCP_AUTH=token) or OIDC personas, plus /admin/clients."

    def auth_provider(self) -> Any | None:
        from apo_engine.ext.auth.mcp_auth import build_auth_provider_from_env

        return build_auth_provider_from_env()

    def mcp_setup(self, mcp: Any, *, vault_names: Any) -> None:
        from apo_engine.ext.auth.mcp_auth import StaticBearerTokenVerifier

        if isinstance(getattr(mcp, "auth", None), StaticBearerTokenVerifier):
            from apo_engine.ext.auth.token_admin_http import register_admin_routes

            register_admin_routes(mcp, mcp.auth, os.environ["APO_MCP_TOKENS_FILE"], vault_names)
