"""What core may call from the git extension (``extensions.service("git")``)."""

from apo_engine.ext.git.git_catalog import GitCatalogError, ensure_catalog, list_refs, read_blob, resolve_tree
from apo_engine.ext.git.git_contract import git_contract_active, git_file_log
from apo_engine.ext.git.git_heal import health_flags
from apo_engine.ext.git.git_sync import run_action
from apo_engine.ext.git import ref_catalog



def ref_reader_connect():
    """Reader connection to the ref catalog (looked up at call time, so tests can patch it)."""
    return ref_catalog.reader_connect()


__all__ = [
    "GitCatalogError",
    "ensure_catalog",
    "git_contract_active",
    "git_file_log",
    "health_flags",
    "list_refs",
    "read_blob",
    "ref_reader_connect",
    "resolve_tree",
    "run_action",
]
