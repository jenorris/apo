"""Shared Apo toolset-routing instructions.

Single source of truth for the text handed to every Apo client: the stdio MCP
server passes it as ``FastMCP(..., instructions=...)`` in its handshake; the
same server's HTTP transport (default ``:8878``) hands it over on connect too.
"""

from __future__ import annotations

MCP_INSTRUCTIONS = (
    "Apo: Markdown/YAML notes in vaults; files are the source of truth. "
    "Find: search_notes(query, folder=) by meaning; filter_notes(where=) by frontmatter. "
    "Read: read_note(path=), or read_note(chunk_hash=) from a search hit; mode=toc lists headings. "
    "Write: append_note(text=) adds prose. patch_note(ops=[…]) edits: set_field, replace_text, "
    "replace_section, add_item (list/log item, date order kept), insert_after. "
    "patch_table edits table rows. write_note(content=) writes a whole note. "
    "move_note, delete_note. apo_admin: engine admin. "
    "Reads and writes return mtime: pass it as expected_modified on the next write; write_note needs it (or overwrite=true) to replace. "
    "Ops that replace text need the exact heading, as read_note or a search hit gives it. "
    "vault(request={action: list|describe|project|…}): vaults and write policy. "
    "Other vaults: vault= or vault_id:path. ref= reads a git tip; never on writes."
)
