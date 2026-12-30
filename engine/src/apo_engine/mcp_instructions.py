"""Shared Apo toolset-routing instructions.

Single source of truth for the text handed to every Apo client: the stdio MCP
server passes it as ``FastMCP(..., instructions=...)`` in its handshake; the
same server's HTTP transport (default ``:8878``) hands it over on connect too.
"""

from __future__ import annotations

MCP_INSTRUCTIONS = (
    "Apo: Markdown/YAML notes in vaults; files are the source of truth. "
    "Find: query(sql=) for lists, counts, links and history; search_notes(query=) by meaning. "
    "Read: read_note(path=) or read_note(chunk_hash=) from a search hit. "
    "Reads and writes return etag: pass it as if_match on the next write. "
    "Write: edit_note(frontmatter_patch=, edits=[{old,new}], append=); edit_table(sql=); "
    "write_note creates a note. move_note, delete_note. "
    "Other vaults: vault= or vault_id:path."
)
# Extensions append their own sentence (D24): with every built-in loaded the
# text is unchanged; e.g. the git extension adds "ref= reads a git tip; ...".
