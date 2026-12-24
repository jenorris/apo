"""edit_note and edit_notes: validation, merge-patch rules, and where an edit lands."""

from __future__ import annotations

import pytest

from apo_engine import ops_edit, ops_edit_batch

from test_edit_tools import _etag, _text, vault  # noqa: F401 - fixture

LOGS = "---\ntitle: L\nmeta:\n  a: 1\n---\n\n# L\n\nIntro.\n\n## One\n\n- same\n\n## Two\n\n- same\n"


@pytest.fixture(params=["edit_note", "edit_notes"])
def edit(request, vault):  # noqa: F811
    """The same change through the single and the batch tool; returns (reply, text after)."""
    (vault / "l.md").write_text(LOGS, encoding="utf-8")

    def run(**kw):
        if request.param == "edit_note":
            out = ops_edit.edit_note("l.md", if_match=_etag("l.md"), **kw)
        else:
            out = ops_edit_batch.edit_notes([{"path": "l.md", "if_match": _etag("l.md"), **kw}])
        return out, _text(vault, "l.md")

    return run


@pytest.mark.parametrize("bad", [
    {"old": "Intro."},
    {"old": "Intro.", "new": None},
    {"old": "Intro.", "replacement": "x"},
    {"old": "Intro.", "new": "x", "replace": "y"},
    {"old": "Intro.", "new": 5},
    {"old": "Intro.", "new": "x", "all": "false"},
    {"after": "Intro."},
    {"after": "Intro.", "new": None},
])
def test_a_malformed_edit_is_refused_and_writes_nothing(edit, bad):
    out, text = edit(edits=[bad])
    assert out["ok"] is False, out
    assert text == LOGS


def test_an_empty_new_deletes_on_purpose(edit):
    out, text = edit(edits=[{"old": "Intro.", "new": ""}])
    assert out["ok"], out
    assert "Intro." not in text and "## One" in text


@pytest.mark.parametrize("patch, meta", [
    ({"meta": {}, "title": "M"}, "meta:\n  a: 1\n"),
    ({"gone": None, "title": "M"}, "meta:\n  a: 1\n"),
    ({"meta": {"gone": None}, "title": "M"}, "meta:\n  a: 1\n"),
    ({"meta": {"b": 2}, "title": "M"}, "meta:\n  a: 1\n  b: 2\n"),
    ({"meta": {"a": None, "b": 2}, "title": "M"}, "meta:\n  b: 2\n"),
])
def test_merge_patch_follows_rfc_7386(edit, patch, meta):
    out, text = edit(frontmatter_patch=patch)
    assert out["ok"], out
    assert "title: M\n" in text and meta in text and "gone" not in text


def test_an_object_replaces_a_scalar_and_creates_a_missing_key(edit):
    out, text = edit(frontmatter_patch={"title": {"en": "L", "de": None}, "new": {"x": {"y": 1, "z": None}}})
    assert out["ok"], out
    assert "title:\n  en: L\n" in text and "new:\n  x:\n    y: 1\n" in text
    assert "de" not in text.split("---")[1] and "z:" not in text


def test_a_patch_that_changes_nothing_succeeds_but_still_checks_the_etag(vault):  # noqa: F811
    etag = _etag("vex.md")
    out = ops_edit.edit_note("vex.md", if_match=etag, frontmatter_patch={"nope": None, "meta": {}})
    assert out["ok"] and out["etag"] == etag
    out = ops_edit.edit_note("vex.md", if_match=repr(float(etag) - 10), frontmatter_patch={"nope": None})
    assert out["error"] == "stale_write"
    out = ops_edit.edit_note("missing.md", if_match=etag, frontmatter_patch={"nope": None})
    assert out["ok"] is False


def test_after_edits_stay_in_the_heading(edit):
    out, text = edit(edits=[{"after": "- same", "new": "- added"}], heading="Two")
    assert out["ok"], out
    assert text.endswith("## One\n\n- same\n\n## Two\n\n- same\n- added\n")


def test_after_text_outside_the_heading_is_not_found(edit):
    out, text = edit(edits=[{"after": "Intro.", "new": "x"}], heading="Two")
    assert out["ok"] is False and text == LOGS


def test_position_start_without_a_heading_goes_to_the_top(edit):
    out, text = edit(append="First.", position="start")
    assert out["ok"], out
    assert "---\n\nFirst.\n\n# L\n" in text and text.endswith("- same\n")


def test_append_without_a_position_still_goes_to_the_end(edit):
    out, text = edit(append="Last.")
    assert out["ok"], out
    assert text.rstrip().endswith("Last.")
