"""What core may call from the Mermaid extension (``extensions.service("mermaid")``)."""

from apo_engine.ext.mermaid.mermaid_index import chunk_mermaid_rows, merge_frontmatter_for_mmd, node_relations
from apo_engine.ext.mermaid.mermaid_markdown import find_mermaid_fences
from apo_engine.ext.mermaid.mermaid_parse import parse_mermaid
from apo_engine.ext.mermaid.mermaid_validate import should_block_write

__all__ = [
    "chunk_mermaid_rows",
    "find_mermaid_fences",
    "merge_frontmatter_for_mmd",
    "node_relations",
    "parse_mermaid",
    "should_block_write",
]
