"""B2 task family (history-sidecar plan §5): vault styles and checkers, no model needed."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "agent_success"))
import superseded_tasks as S  # noqa: E402
import tasks as T  # noqa: E402

from apo_engine.ext.history import history_sidecar as hs  # noqa: E402


def test_family_shape():
    kinds = [t.tags[1] for t in T.SUPERSEDED]
    assert kinds.count("lookup") == 6 and kinds.count("history") == 3 and kinds.count("edit") == 3
    assert all(t.id in T.BY_ID for t in T.SUPERSEDED)
    assert not {t.id for t in T.SUPERSEDED} & {t.id for t in T.TASKS}  # not in the default run
    assert all(len({f.old, f.new, f.third}) == 3 for f in S.FACTS)


@pytest.mark.parametrize("style", S.STYLES)
def test_build_styles(tmp_path, style):
    S.build(tmp_path, style)
    f = S.FACTS[0]
    body = (tmp_path / f.path).read_text(encoding="utf-8")
    assert f.new in body and ((f.old in body) == (style == "inline"))
    side = tmp_path / f.sidecar
    assert side.exists() == (style == "current")
    if side.exists():
        assert hs.check_sidecar(side.read_text(encoding="utf-8"), rel=f.sidecar, vault_root=tmp_path) == []


def test_lookup_and_history_checkers():
    f = S.FACTS[0]
    assert S.check_lookup(f)(Path("."), f"It is {f.new}.")[0]
    ok, detail = S.check_lookup(f)(Path("."), f"{f.old}, now {f.new}")
    assert not ok and detail.startswith("stale")
    assert S.check_history(f)(Path("."), f.old)[0]


def test_edit_checker_debt_and_stamp(tmp_path):
    S.build(tmp_path, "current")
    f = S.FACTS[9]
    note = tmp_path / f.path
    text = note.read_text(encoding="utf-8")
    note.write_text(text.replace(f"is {f.new}.", f"is {f.third}.").replace(f"{f.attr}: {f.new}", f"{f.attr}: {f.third}"),
                    encoding="utf-8")
    ok, detail = S.check_edit(f)(tmp_path, "")
    assert ok and "stamped=False" in detail
    note.write_text(text.replace(f"is {f.new}.", f"was {f.new}; now {f.third}."), encoding="utf-8")
    ok, detail = S.check_edit(f)(tmp_path, "")
    assert not ok and detail.startswith("debt")


def test_edit_checker_reports_broken_frontmatter(tmp_path):
    S.build(tmp_path, "current")
    f = S.FACTS[9]
    (tmp_path / f.path).write_text("---\nbad: [\n---\nbody\n", encoding="utf-8")
    ok, detail = S.check_edit(f)(tmp_path, "")
    assert not ok and detail.startswith("frontmatter no longer parses")
