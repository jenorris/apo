"""S1a: pure stamp logic — ids, load/dump, coalescing, summaries. No disk, no engine."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
import yaml

from apo_engine.ext.history import history_sidecar as hs

EST = timezone(timedelta(hours=-5))
T0 = datetime(2026, 12, 8, 10, 0, 0, tzinfo=EST)


def _ids():
    n = iter(range(1, 1000))
    return lambda: f"apo-{next(n):02d}"


# --- ids --------------------------------------------------------------------- #

def test_ulid_shape_and_order():
    a = hs.new_ulid(1_000, b"\x00" * 10)
    b = hs.new_ulid(2_000, b"\x00" * 10)
    assert len(a) == 26 and set(a) <= set(hs._CROCKFORD)
    assert a < b
    assert hs.new_id().startswith("apo-") and len(hs.new_id()) == 30
    assert hs.new_id() != hs.new_id()


# --- stamp / coalesce --------------------------------------------------------- #

def test_first_stamp_appends_version_1():
    doc, what = hs.stamp(hs.empty("r/a.md"), author="cli", parts=["owner: A → B"], now=T0, new_id_fn=_ids())
    assert what == "appended"
    (m,) = doc["milestones"]
    assert m == {"id": "apo-01", "source": "apo", "version": 1, "date": T0.isoformat(), "author": "cli",
                 "reviewer": "", "summary": "owner: A → B", "git_anchor": None}


def test_same_author_same_day_coalesces():
    ids = _ids()
    doc, _ = hs.stamp(hs.empty("r/a.md"), author="cli", parts=["owner: A → B"], now=T0, new_id_fn=ids)
    later = T0 + timedelta(hours=5)
    doc, what = hs.stamp(doc, author="cli", parts=['section "Scope" rewritten'], now=later, new_id_fn=ids)
    assert what == "coalesced"
    (m,) = doc["milestones"]
    assert m["id"] == "apo-01" and m["version"] == 1 and m["date"] == later.isoformat()
    assert m["summary"] == 'owner: A → B; section "Scope" rewritten'


@pytest.mark.parametrize(
    ("author", "now"),
    [
        ("agent", T0 + timedelta(hours=1)),   # other author
        ("cli", T0 + timedelta(days=1)),      # next day
        ("cli", datetime(2026, 12, 9, 1, 0, tzinfo=EST)),
    ],
)
def test_new_milestone_when_author_or_day_differs(author, now):
    ids = _ids()
    doc, _ = hs.stamp(hs.empty("r/a.md"), author="cli", parts=["x"], now=T0, new_id_fn=ids)
    doc, what = hs.stamp(doc, author=author, parts=["y"], now=now, new_id_fn=ids)
    assert what == "appended"
    assert [m["version"] for m in doc["milestones"]] == [1, 2]
    assert doc["milestones"][1]["id"] == "apo-02"


def test_day_is_local_to_now():
    # 23:30 EST on the 8th is 04:30 UTC on the 9th; a UTC-stamped milestone on the 8th
    # at 20:00 UTC is 15:00 EST on the 8th: same local day.
    doc = hs.empty("r/a.md")
    doc["milestones"].append({"id": "apo-x", "source": "apo", "version": 1, "date": "2026-12-08T20:00:00Z",
                              "author": "cli", "reviewer": "", "summary": "a", "git_anchor": None})
    _, what = hs.stamp(doc, author="cli", parts=["b"], now=datetime(2026, 12, 8, 23, 30, tzinfo=EST))
    assert what == "coalesced"


def test_never_coalesces_into_imported_history():
    doc = hs.empty("r/a.md")
    doc["milestones"].append({"id": "import-1", "source": "git", "version": 3, "date": T0.isoformat(),
                              "author": "cli", "summary": "old"})
    doc, what = hs.stamp(doc, author="cli", parts=["new"], now=T0, new_id_fn=_ids())
    assert what == "appended" and doc["milestones"][-1]["version"] == 4


def test_no_parts_is_noop():
    doc, what = hs.stamp(hs.empty("r/a.md"), author="cli", parts=["", "  "], now=T0)
    assert what == "noop" and doc["milestones"] == []


# --- summaries ---------------------------------------------------------------- #

def test_merge_folds_field_chains_and_dedupes():
    s = hs.merge_summary("owner: A → B; added to \"Notes\"", ["owner: B → C", 'added to "Notes"'])
    assert s == 'owner: A → C; added to "Notes"'


def test_merge_drops_a_chain_back_to_start():
    assert hs.merge_summary("owner: A → B", ["owner: B → A"]) == ""


def test_merge_caps_with_more_count():
    parts = [f'added to "Section number {i:02d}"' for i in range(20)]
    s = hs.merge_summary("", parts)
    assert len(s) <= hs.SUMMARY_MAX
    shown = s.split(" (+")[0].split("; ")
    assert s.endswith(f"(+{20 - len(shown)} more)")
    s2 = hs.merge_summary(s, ['added to "Another one"'])
    assert s2.endswith(f"(+{20 - len(shown) + 1} more)")


@pytest.mark.parametrize(
    ("old", "new", "want"),
    [
        ("A", "B", "owner: A → B"),
        (None, "B", "owner: (none) → B"),
        ("A", None, "owner: A → (none)"),
        ("x" * 60, "y", "owner: " + "x" * 39 + "… → y"),
        (["a", "b"], ["b", "c"], "owner: +c −a"),
        (["a", "b"], ["b", "a"], "owner: reordered"),
        ({"k": 1}, {"k": 2}, 'owner: {"k": 1} → {"k": 2}'),
    ],
)
def test_field_change(old, new, want):
    assert hs.field_change("owner", old, new) == want


def test_diff_frontmatter_fields_and_ignore():
    before = {"owner": "A", "status": "open", "timestamp": "2026-12-01", "note": "x"}
    after = {"owner": "B", "status": "open", "timestamp": "2026-12-08", "note": "y"}
    assert hs.diff_frontmatter(before, after, ignore=["timestamp"]) == ["owner: A → B", "note: x → y"]
    assert hs.diff_frontmatter(before, after, fields=["owner", "status"]) == ["owner: A → B"]
    assert hs.diff_frontmatter(before, dict(before, timestamp="z"), ignore=["timestamp"]) == []


def test_builders():
    assert hs.section_rewritten("Scope") == 'section "Scope" rewritten'
    assert hs.text_changed("Scope") == 'text changed in "Scope"'
    assert hs.added_to("") == "added at the end"
    assert hs.added_after("- item", "Scope") == 'added after "- item" in "Scope"'
    assert hs.table_change("vendors", "acme", "updated") == 'table "vendors": row "acme" updated'
    assert hs.table_change("vendors", None, "replaced") == 'table "vendors" replaced'
    assert hs.rewritten(["A", "B"]) == "rewritten; sections changed: A, B"
    assert hs.rewritten([]) == "rewritten"


# --- load / dump --------------------------------------------------------------- #

def test_dump_round_trips_and_passes_the_lint(tmp_path):
    doc = hs.empty("r/a.md")
    for i, summary in enumerate(['owner: "Q" A → B: x', "tags: +a #b", "multi\nline"]):
        doc, _ = hs.stamp(doc, author=f"a{i}", parts=[summary], now=T0, new_id_fn=_ids() if i == 0 else hs.new_id)
    text = hs.dump(doc)
    back = hs.load(text, document="r/a.md")
    assert back["milestones"] == doc["milestones"]
    assert yaml.safe_load(text)["history_version"] == "0.2"
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "a.md").write_text("# a\n", encoding="utf-8")
    assert hs.check_sidecar(text, rel="r/a.history.yaml", vault_root=tmp_path) == []


def test_dump_empty():
    assert hs.dump(hs.empty("a.md")) == 'history_version: "0.2"\ndocument: "a.md"\nmilestones: []\n'


@pytest.mark.parametrize("text", ["milestones: [", "- a\n", "milestones: {}\n", "milestones:\n  - 1\n"])
def test_load_refuses_bad_shape(text):
    with pytest.raises(hs.SidecarError):
        hs.load(text, document="a.md")


def test_load_keeps_unknown_keys_and_rewrites_document():
    text = 'history_version: "0.1"\ndocument: old/a.md\nmilestones:\n  - id: x\n    source: git\n    version: 1\n    extra: k\n'
    doc = hs.load(text, document="new/a.md")
    assert doc["document"] == "new/a.md"
    assert doc["milestones"][0]["extra"] == "k"
    assert "    extra: \"k\"" in hs.dump(doc)


def test_fast_load_matches_yaml_on_dump_output():
    import yaml as _yaml

    doc = hs.empty("a/b.md")
    for i, summary in enumerate(['owner: "x" → y', "multi\nline: yes", "colon: a: b", "ünïcode → ✓", ""]):
        doc["milestones"].append({"id": f"apo-{i}", "source": "apo", "version": i + 1, "date": "2026-01-01T00:00:00Z",
                                  "author": "cli", "reviewer": "", "summary": summary, "git_anchor": None})
    text = hs.dump(doc)
    assert hs._fast_load(text) == _yaml.safe_load(text)
    assert hs._fast_load(hs.dump(hs.empty("a/b.md"))) == _yaml.safe_load(hs.dump(hs.empty("a/b.md")))
    assert hs.load(text, document="a/b.md")["milestones"][1]["summary"] == "multi\nline: yes"


def test_fast_load_declines_hand_written_yaml():
    hand = "history_version: '0.1'\ndocument: a/b.md\nmilestones:\n- id: x\n  source: apo\n  version: 1\n"
    assert hs._fast_load(hand) is None
    assert hs.load(hand, document="a/b.md")["milestones"][0]["id"] == "x"


@pytest.mark.parametrize("text", [
    "", "\n\n",
    'history_version: "0.1"\ndocument: "a/b.md"\nmilestones:\n',          # truncated after milestones:
    'history_version: "0.1"\ndocument: "a/b.md"\nmilestones:\n  - id: "x"\n    version: 010\n',
    'history_version: "0.1"\ndocument: "a/b.md"\nmilestones:\n  - id: "x"\n    version: 09\n',
    'history_version: "0.1"\ndocument: "a/b.md"\nmilestones:\n  - id: "x"\n    on: 1\n',
    'history_version: "0.1"\ndocument: "a/b.md"\nmilestones:\n  - id: "a\x85b"\n',
])
def test_fast_load_defers_to_yaml(text):
    assert hs._fast_load(text) is None


def test_load_refuses_empty_or_truncated_sidecar():
    for text in ("", 'history_version: "0.1"\ndocument: "a/b.md"\nmilestones:\n'):
        with pytest.raises(hs.SidecarError):
            hs.load(text, document="a/b.md")


def test_dump_escapes_characters_yaml_reads_differently():
    import yaml as _yaml

    doc = hs.empty("a/b.md")
    doc["milestones"].append({"id": "apo-1", "source": "apo", "version": 1, "date": "d", "author": "cli",
                              "reviewer": "", "summary": "a\x85b c\x7fd￾", "git_anchor": None})
    text = hs.dump(doc)
    assert hs._fast_load(text) == _yaml.safe_load(text)
    assert hs.load(text, document="a/b.md")["milestones"][0]["summary"] == "a\x85b c\x7fd￾"
