"""Shared Apo toolset-routing instructions.

Single source of truth for the text handed to every Apo client: the stdio MCP
server passes it as ``FastMCP(..., instructions=...)`` in its handshake; the
same server's HTTP transport (default ``:8878``) hands it over on connect too.
"""

from __future__ import annotations

MCP_INSTRUCTIONS = (
    "Apo: vault Markdown/YAML notes; sqlite-vec hybrid search; files are SoT. "
    "apo_admin(action=list|describe|invoke): engine ops — confirm=true when destructive. "
    "vault(request={action: list|contracts|describe|merge|project|stats|lint, …}): registry + "
    "contracts; project loads per-vault write policy; types = type discovery (read-only). "
    "Routing: write_note(content=; .json/.yaml paths written raw); append_note(text=, prose); "
    "patch_note(FM/section ops; add_item = list/log item in date order; insert_after = after a line; "
    "place = move/copy a note; set_field on .yaml/.json); delete = apo_admin delete_note; "
    "patch_table(GFM row ops); "
    "search_notes(folder=|folders=[]); filter_notes(where=); "
    "read_note(path|chunk_hash=). ref= = read-only git tip; never on writes. "
    "Thread mtime → expected_mtime. Multi-vault: vault= or search_notes(vaults=[]); "
    "paths vault_id:rel when configured."
)
