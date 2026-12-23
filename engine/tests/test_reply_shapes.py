"""Golden reply shapes: the key set and value types of every tool reply.

A reply-shape change is an interface change for agents. This test fails on any
added, removed or retyped key until the fixture is regenerated on purpose:

    APO_UPDATE_REPLY_SHAPES=1 just test tests/test_reply_shapes.py

and the change gets an UPGRADING.md / CHANGELOG line (docs/release-1.0.md, Gates).
Values are not compared, only shapes: dict keys (three levels deep, so list items show), the shape of a
list's first item, and the JSON type of scalars.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from apo_engine import config, core, ops
from apo_engine import ops_guard
from apo_engine import ops_admin
from apo_engine import embeddings

FIXTURE = Path(__file__).parent / "fixtures" / "reply_shapes.json"
_DIM = 16

NOTE = """---
title: Acme renewal thread
status: active
okf_type: Thread
---

# Acme renewal thread

## Status

Waiting on the signed order form. See [[other1]].

## Status history

- 2026-12-01 redlines cleared
- 2026-11-20 sent order form

## Table

| k | v |
|---|---|
| a | 1 |
"""


def _fake_embed(texts: list[str], **kwargs) -> list[list[float]]:
    out = []
    for t in texts:
        v = [0.0] * _DIM
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % _DIM] += 1.0
        n = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / n for x in v])
    return out


def shape(v, depth: int = 0):
    if isinstance(v, dict):
        if depth >= 3:
            return "object"
        return {k: shape(x, depth + 1) for k, x in sorted(v.items())}
    if isinstance(v, list):
        return [shape(v[0], depth + 1)] if v else []
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, (int, float)):
        return "number"
    return "string"


class ReplyShapesTest(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        vault = self.tmp / "vault"
        (vault / "areas").mkdir(parents=True)
        (vault / "areas" / "note.md").write_text(NOTE, encoding="utf-8")
        for i in range(3):
            (vault / "areas" / f"other{i}.md").write_text(
                f"---\ntitle: Other {i}\n---\n\n# Other {i}\n\n## Status\n\nRenewal procurement redlines item {i}\n",
                encoding="utf-8",
            )
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", vault),
            mock.patch.object(config, "INDEX_PATH", self.tmp / "index.db"),
            mock.patch.object(config, "COLLECTION", "reply_shapes"),
            mock.patch.object(embeddings, "embed", _fake_embed),
            mock.patch.object(embeddings, "query_embed", lambda q: _fake_embed([q])[0]),
            mock.patch.object(ops_admin, "watcher_status", lambda: {"running": True}),
        ]
        for p in self._patches:
            p.start()
        ops_guard._recent_touches.clear()
        core.index_vault(rebuild=True, verbose=False)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        core.writer_close()
        core.reader_close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _replies(self) -> dict:
        p = "areas/note.md"
        out: dict = {}
        r = ops.read_note(p)
        out["read_note"] = r
        mt = r["modified"]
        out["read_note.toc"] = ops.read_note(p, mode="toc")
        out["read_note.heading"] = ops.read_note(p, heading="Status")
        out["read_note.missing"] = ops.read_note("areas/nope.md")
        out["search_notes"] = ops.search("procurement redlines")
        out["filter_notes"] = ops.filter_notes({}, folder="areas", limit=2)
        out["graph_neighbors.in"] = ops.graph_neighbors("areas/other1.md", direction="in")
        out["graph_neighbors"] = ops.graph_neighbors(p)
        out["history.browse"] = ops.history(limit=2)
        a = ops.append_note(p, "more", heading="Status", expected_modified=mt)
        out["append_note"] = a
        out["patch_note.ok"] = ops.patch_entry(
            path=p, ops=[{"op": "set_field", "field": "status", "value": "waiting"}], expected_modified=a["modified"]
        )
        out["patch_note.partial"] = ops.patch_entry(
            path=p,
            ops=[
                {"op": "set_field", "field": "status", "value": "x"},
                {"op": "replace_section", "heading": "Nope", "text": "z"},
            ],
            strict=False,
        )
        out["patch_note.rolled_back"] = ops.patch_entry(
            path=p,
            ops=[
                {"op": "set_field", "field": "status", "value": "y"},
                {"op": "replace_section", "heading": "Nope", "text": "z"},
            ],
        )
        out["patch_note.failed"] = ops.patch_entry(
            path=p, ops=[{"op": "replace_section", "heading": "Nope", "text": "z"}]
        )
        out["patch_note.stale"] = ops.patch_entry(
            path=p, ops=[{"op": "set_field", "field": "status", "value": "y"}], expected_modified=1.0
        )
        out["patch_table"] = ops.patch_note(p, [{"op": "append_row", "row": {"k": "b", "v": "2"}}])
        out["write_note.create"] = ops.write_note("areas/new.md", "# New\n")
        out["write_note.overwrite_unconfirmed"] = ops.write_note("areas/new.md", "# New\n\nmore\n")
        out["write_note.overwrite"] = ops.write_note("areas/new.md", "# New\n\nmore\n", overwrite=True)
        out["vault.list"] = ops.vault_op("list")
        log = "# Log\n" + "".join(f"\n## Entry {i}\n\n- item {i}\n" for i in range(80))
        ops.write_note("areas/log.md", log)
        core.index_vault(verbose=False)
        out["read_note.toc_long"] = ops.read_note("areas/log.md", mode="toc")
        out["read_note.toc_page"] = ops.read_note("areas/log.md", mode="toc", start_line=1, end_line=40)
        big = "# Big\n" + "".join(f"\n## 2026-01-{1 + i % 28:02d} e{i}\n\n- " + "word " * 120 + "\n" for i in range(80))
        ops.write_note("areas/big.md", big)
        out["read_note.big_preview"] = ops.read_note("areas/big.md")

        # History sidecars (docs/contracts/history-sidecar.md): a note with milestones.
        from apo_engine.ext.history import history_sidecar as hs

        root = config.NOTES_ROOT
        (root / "areas/living.md").write_text("---\ntitle: Living\n---\n# Living\n\nOwner is B.\n", encoding="utf-8")
        doc = hs.empty("areas/living.md")
        doc["milestones"].append({"id": "apo-1", "source": "apo", "version": 1, "date": "2026-12-01T10:00:00Z",
                                  "author": "cli", "reviewer": "", "summary": "owner: A \u2192 B", "git_anchor": None})
        (root / "areas/living.history.yaml").write_text(hs.dump(doc), encoding="utf-8")
        out["read_note.history_tip"] = ops.read_note("areas/living.md")
        out["history.file"] = ops.history(path="areas/living.md")
        out["move_note"] = ops.move_note("areas/living.md", "areas/moved.md")
        out["delete_note"] = ops.delete_note("areas/moved.md")
        return out

    def test_reply_shapes_match_fixture(self):
        got = {name: shape(reply) for name, reply in self._replies().items()}
        if os.environ.get("APO_UPDATE_REPLY_SHAPES") == "1" or not FIXTURE.exists():
            FIXTURE.parent.mkdir(parents=True, exist_ok=True)
            FIXTURE.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n", encoding="utf-8")
            if os.environ.get("APO_UPDATE_REPLY_SHAPES") != "1":
                self.fail(f"wrote missing fixture {FIXTURE}; re-run")
            return
        want = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(
            want,
            got,
            "reply shape changed: if intended, regenerate with APO_UPDATE_REPLY_SHAPES=1 "
            "and record it in CHANGELOG/UPGRADING",
        )


if __name__ == "__main__":
    unittest.main()
