"""write_note: properties in the wrong place are repaired or refused, never stored as body text.

Each shape is one a small model sent when asked for "a thread note with title,
status and type, plus a summary". Runs with and without a soft OKF contract: the
contract's stamp used to put a fresh fence on top and hide the mistake.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from apo_engine import config, core, ops
from apo_engine.ext import okf
from apo_engine import embeddings

_DIM = 32
_CONTRACT = """
okf_version: "0.2"
type_field: okf_type
legacy_type_field: type
core_required: [okf_type, description, timestamp]
core_soft: [title, resource]
default_enforcement: soft
default_okf_type: Note
path_rules:
  - match: "areas/threads/**/*.md"
    enforcement: soft
    okf_type: Thread
"""
FM = {"title": "Cache outage", "status": "open", "type": "Thread"}
BODY = "The shared cache ran out of memory on 2026-12-06."
FENCE = "---\ntitle: Cache outage\nstatus: open\ntype: Thread\n---\n"


def _fake_embed(texts: list[str], **kwargs) -> list[list[float]]:
    out = []
    for t in texts:
        v = [0.0] * _DIM
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % _DIM] += 1.0
        n = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / n for x in v])
    return out


def _split(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    return (yaml.safe_load(m.group(1)) or {}, m.group(2)) if m else ({}, text)


class _Base(unittest.TestCase):
    contract = False

    def setUp(self):
        okf.clear_contract_cache()
        self._env = {k: os.environ.pop(k, None) for k in ("APO_OKF_CONTRACT", "APO_OKF_ENFORCEMENT")}
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        (self.vault / "areas/threads").mkdir(parents=True)
        if self.contract:
            c = self.vault / "system/contracts/okf-contract.yaml"
            c.parent.mkdir(parents=True)
            c.write_text(_CONTRACT, encoding="utf-8")
        self._patches = [
            mock.patch.object(config, "NOTES_ROOT", self.vault),
            mock.patch.object(config, "INDEX_PATH", self.tmp / "index.db"),
            mock.patch.object(config, "COLLECTION", "write_shapes_test"),
            mock.patch.object(embeddings, "embed", _fake_embed),
            mock.patch.object(embeddings, "query_embed", lambda q: _fake_embed([q])[0]),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        core.writer_close()
        core.reader_close()
        okf.clear_contract_cache()
        shutil.rmtree(self.tmp, ignore_errors=True)
        for k, v in self._env.items():
            if v is not None:
                os.environ[k] = v

    def write(self, **kw):
        return ops.write_note("areas/threads/cache-outage.md", **kw)

    def note(self) -> tuple[dict, str]:
        p = self.vault / "areas/threads/cache-outage.md"
        return _split(p.read_text(encoding="utf-8")) if p.exists() else ({}, "")

    def assert_good(self, out, fixed: str | None = None):
        self.assertTrue(out["ok"], out)
        fm, body = self.note()
        for k, v in FM.items():
            self.assertEqual(fm.get(k), v, (fm, body))
        self.assertEqual(body.strip(), BODY)
        self.assertNotIn("---", body)
        self.assertIn("title", out["frontmatter_keys"])
        if fixed:
            self.assertTrue(any(fixed in f for f in out.get("normalized", [])), out)

    def assert_refused(self, out, code: str):
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["error"], code)
        self.assertIn("frontmatter=", out["message"])
        self.assertFalse((self.vault / "areas/threads/cache-outage.md").exists())


class _Shapes:
    def test_fenced_content(self):
        self.assert_good(self.write(content=f"{FENCE}\n{BODY}\n"))

    def test_frontmatter_and_content(self):
        self.assert_good(self.write(frontmatter=FM, content=BODY))

    def test_fence_in_content_beside_frontmatter_is_merged(self):
        self.assert_good(self.write(frontmatter=FM, content=f"{FENCE}\n{BODY}"), "merged")

    def test_fence_in_content_conflicting_with_frontmatter_is_refused(self):
        out = self.write(frontmatter={**FM, "status": "closed"}, content=f"{FENCE}\n{BODY}")
        self.assert_refused(out, "frontmatter_conflict")
        self.assertEqual(out["conflicting_keys"], ["status"])

    def test_unfenced_property_lines_are_refused_with_retry_args(self):
        out = self.write(content=f"title: Cache outage\nstatus: open\ntype: Thread\n\n{BODY}")
        self.assert_refused(out, "frontmatter_unfenced")
        self.assertEqual(out["suggested_frontmatter"], FM)
        self.assertEqual(out["suggested_content"], BODY)
        self.assert_good(self.write(frontmatter=out["suggested_frontmatter"], content=out["suggested_content"]))

    def test_unclosed_fence_is_refused(self):
        self.assert_refused(self.write(content=f"---\ntitle: Cache outage\nstatus: open\n\n{BODY}"),
                            "frontmatter_unclosed")

    def test_yaml_code_block_becomes_fence(self):
        out = self.write(content=f"```yaml\ntitle: Cache outage\nstatus: open\ntype: Thread\n```\n\n{BODY}")
        self.assert_good(out, "```yaml")

    def test_literal_newline_escapes_are_decoded(self):
        self.assert_good(self.write(content=FENCE.replace("\n", "\\n") + "\\n" + BODY), "escapes")

    def test_blank_lines_before_fence_are_dropped(self):
        self.assert_good(self.write(content=f"\n\n{FENCE}\n{BODY}"), "blank lines")

    def test_properties_wrapper_is_unwrapped(self):
        self.assert_good(self.write(frontmatter={"properties": FM}, content=BODY), "unwrapped")

    def test_frontmatter_yaml_string_is_parsed(self):
        self.assert_good(self.write(frontmatter="title: Cache outage\nstatus: open\ntype: Thread", content=BODY))

    def test_colon_in_value_is_quoted(self):
        out = self.write(content=f"---\ntitle: Outage: cache\nstatus: open\ntype: Thread\n---\n\n{BODY}")
        self.assertTrue(out["ok"], out)
        self.assertEqual(self.note()[0]["title"], "Outage: cache")

    def test_body_that_merely_opens_with_labels_is_left_alone(self):
        text = "Date: 2026-12-06\nAttendees: Ayo, Lena\n\nNotes follow."
        out = self.write(content=text)
        self.assertTrue(out["ok"], out)
        self.assertIn("Attendees: Ayo, Lena", self.note()[1])


class ShapesNoContractTest(_Shapes, _Base):
    contract = False


class ShapesSoftContractTest(_Shapes, _Base):
    contract = True

    def test_stamped_fields_reported(self):
        out = self.write(frontmatter=FM, content=BODY)
        self.assertTrue({"okf_type", "timestamp"} <= set(out["frontmatter_keys"]), out)


if __name__ == "__main__":
    unittest.main()
