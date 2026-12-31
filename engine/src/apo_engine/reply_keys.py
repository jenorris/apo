"""Reply key names: the 1.0 vocabulary and the names it retired.

One place owns the keys 1.0 renamed, so the next rename starts here: change a
constant, add the old name to :data:`RETIRED`, and ``test_reply_keys`` lists
every reply or module that still emits it.

Keys that mean something different in a different reply stay where they are
and are listed in :data:`CONTEXT_KEYS`.
"""

from __future__ import annotations

from typing import Any

# The 1.0 names (UPGRADING "Reply keys (1.0)").
MODIFIED = "modified"  # float epoch of the file on disk; the write guard is expected_modified
BYTES = "bytes"  # file or section size in bytes
TIP = "tip"  # all advice to the caller
WARNING = "warning"  # something happened that the caller should know; joined with " | "
OP_INDEX = "op_index"  # position of an op in a patch request
FLAWS_TOTAL = "flaws_total"
GIT_TIP_MODIFIED = "git_tip_modified"
PARTIAL_READ = "partial_read"  # read_note showed part of the note; over MCP it marks the etag instead
EXPECTED_MODIFIED_SET = "expected_modified_set"

# Retired reply keys -> their 1.0 name. Nothing in a 1.0 reply may carry these.
RETIRED: dict[str, str] = {
    "mtime": MODIFIED,
    "file_bytes": BYTES,
    "size": BYTES,
    "total_flaws": FLAWS_TOTAL,
    "git_tip_mtime": GIT_TIP_MODIFIED,
    "expected_mtime_set": EXPECTED_MODIFIED_SET,
    "anchor": "heading",  # append_note
}

# Same spelling, different concept, by design:
CONTEXT_KEYS: dict[str, str] = {
    "source": (
        "graph export edges (networkx node-link: source/target), history milestones "
        "(sidecar schema: who wrote the entry), vault merge desk metadata. Never a hit's path."
    ),
}


def retired_keys_in(reply: Any, _path: str = "") -> list[str]:
    """Dotted paths of every retired key anywhere in ``reply``."""
    found: list[str] = []
    if isinstance(reply, dict):
        for key, value in reply.items():
            here = f"{_path}.{key}" if _path else str(key)
            if key in RETIRED:
                found.append(here)
            found.extend(retired_keys_in(value, here))
    elif isinstance(reply, list):
        for value in reply:
            found.extend(retired_keys_in(value, f"{_path}[]"))
    return found
