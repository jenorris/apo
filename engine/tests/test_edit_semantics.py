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


@pytest.mark.parametrize("patch, meta", [
    ({"b.c": None}, {"a": 1, "due-date": "x", 2024: "y"}),
    ({"due-date": None, "a": None}, {"b.c": 1, 2024: "y"}),
    ({"2024": None}, {"a": 1, "b.c": 1, "due-date": "x"}),
    ({"b.c": {"d": 1, "e": None}}, {"a": 1, "b.c": {"d": 1}, "due-date": "x", 2024: "y"}),
    ({"no.pe": None}, {"a": 1, "b.c": 1, "due-date": "x", 2024: "y"}),
])
def test_a_merge_patch_reaches_keys_that_have_no_field_path(edit, vault, patch, meta):  # noqa: F811
    from apo_engine.content import _parse_frontmatter

    (vault / "l.md").write_text(LOGS.replace("  a: 1\n", "  a: 1\n  b.c: 1\n  due-date: x\n  2024: y\n"),
                                encoding="utf-8")
    out, text = edit(frontmatter_patch={"meta": patch})
    assert out["ok"], out
    assert _parse_frontmatter(text)["meta"] == meta


@pytest.mark.parametrize("key", ["a", "due-date", "b.c", "2024"])
@pytest.mark.parametrize("old, new, shown", [("1", True, "true"), ("true", 1, "1"), ("1", 1.0, "1.0"), ("0", False, "false")])
def test_a_change_of_type_alone_is_written(edit, vault, key, old, new, shown):  # noqa: F811
    (vault / "l.md").write_text(f"---\nmeta:\n  {key}: {old}\n  z-z: 1\n---\n# L\n", encoding="utf-8")
    out, text = edit(frontmatter_patch={"meta": {key: new, "z-z": 1}})
    assert out["ok"], out
    assert f"  {key}: {shown}\n" in text


@pytest.mark.parametrize("line, wire", [
    ("on: x", "true"), ("Yes: x", "true"), ("true: x", "true"), ("no: x", "false"), ("null: x", "None"), ("2024: x", "2024"),
    ("1.5: x", "1.5"), ("2026-01-02: x", "2026-01-02"), ("b.c: x", "b.c"), ("due-date: x", "due-date"), ("a b: x", "a b"),
    ("10:30: x", "630"), ("010: x", "8"), ("0x10: x", "16"), ("1e3: x", "1e3"), ("0o17: x", "0o17"), ("1_000: x", "1000"),
    ('"on": x', "on"), ("2026-01-02 03:04:05: x", "2026-01-02T03:04:05"),
])
@pytest.mark.parametrize("nested", [False, True])
def test_every_key_a_read_shows_can_be_set_and_deleted(edit, vault, line, wire, nested):  # noqa: F811
    from pydantic_core import to_json

    from apo_engine.content import _parse_frontmatter

    pad = "  " if nested else ""
    text = "---\ntitle: L\n" + ("meta:\n" if nested else "") + f"{pad}keep: 1\n{pad}{line}\n---\n# L\n"
    fm = _parse_frontmatter(text)
    assert f'"{wire}":'.encode() in to_json(fm)  # what a client is shown
    wrap = (lambda v: {"meta": {wire: v}}) if nested else (lambda v: {wire: v})  # noqa: E731

    (vault / "l.md").write_text(text, encoding="utf-8")
    out, after = edit(frontmatter_patch=wrap("new"))
    assert out["ok"], out
    got = _parse_frontmatter(after)
    assert len(got["meta"] if nested else got) == (2 if nested else 3) and ": new\n" in after and ": x\n" not in after

    (vault / "l.md").write_text(text, encoding="utf-8")
    out, after = edit(frontmatter_patch=wrap(None))
    assert out["ok"], out
    assert _parse_frontmatter(after) == ({"title": "L", "meta": {"keep": 1}} if nested else {"title": "L", "keep": 1})


def test_number_keys_written_differently_stay_apart(edit, vault):  # noqa: F811
    (vault / "l.md").write_text("---\nmeta:\n  10: ten\n  010: eight\n  1.50: x\n---\n# L\n", encoding="utf-8")
    out, text = edit(frontmatter_patch={"meta": {"8": None, "1.5": "y"}})
    assert out["ok"], out
    assert "  10: ten\n" in text and "eight" not in text and ": y\n" in text and ": x\n" not in text


@pytest.mark.parametrize("key", ["2026-01-02", "1.50", "0x10", "10:30"])
def test_unusual_keys_are_resolved_once(monkeypatch, key):
    from apo_engine import fm_path, yaml_rt

    fm_path._read_name.cache_clear()
    fm_path._read_number_name.cache_clear()
    data = yaml_rt.load(f"{key}: x\n")
    dumps = []
    real = yaml_rt.dump
    monkeypatch.setattr(yaml_rt, "dump", lambda d: dumps.append(d) or real(d))
    for _ in range(50):
        fm_path.actual_key(data, "absent")
    assert len(dumps) <= 1 and fm_path._read_name.cache_info().misses <= 1


def test_an_edit_leaves_other_bare_words_as_written(edit, vault):  # noqa: F811
    text = "---\npublished: yes\non: x\n10:30: [no, 'no', 1:30]\nmeta:\n  off: Off\n---\n# L\n"
    (vault / "l.md").write_text(text, encoding="utf-8")
    out, after = edit(frontmatter_patch={"title": "T", "word": "yes", "meta": {"true": 1, "on": 2}})
    assert out["ok"], out
    assert after == text.replace("  off: Off\n", "  off: Off\n  'true': 1\n  'on': 2\ntitle: T\nword: 'yes'\n")


def test_a_patch_can_name_an_unusual_key_after_another_edit(edit, vault):  # noqa: F811
    (vault / "l.md").write_text("---\non: {a: 1, b: 2}\n---\n# L\n", encoding="utf-8")
    out, after = edit(frontmatter_patch={"title": "T", "true": {"a": None, "b": 3}})
    assert out["ok"], out
    assert "on: {b: 3}\n" in after and "true" not in after


def test_a_quoted_word_is_not_taken_for_a_boolean(edit, vault):  # noqa: F811
    text = '---\nmeta:\n  "on": x\n---\n# L\n'
    (vault / "l.md").write_text(text, encoding="utf-8")
    out, after = edit(frontmatter_patch={"meta": {"true": None}})
    assert out["ok"] and after == text


def test_a_new_top_level_name_is_a_key_unless_it_is_a_path(edit):
    out, text = edit(frontmatter_patch={"due-date": "x", "2024": 1, "meta.b": 2, 'meta."c.d"': 3})
    assert out["ok"], out
    assert "\ndue-date: x\n" in text and "2024" in text and "  b: 2\n" in text and "  c.d: 3\n" in text


@pytest.mark.parametrize("bad", ["", "a..b", "a.", "todos[id", 'a."x', '"x', '"\\q"'])
def test_a_broken_field_path_is_still_refused(edit, bad):
    out, text = edit(frontmatter_patch={bad: 1})
    assert out["ok"] is False and text == LOGS


def test_an_edit_ignores_a_match_in_the_heading_line(edit, vault):  # noqa: F811
    (vault / "l.md").write_text(LOGS.replace("## Two\n\n- same", "## Two\n\n- Two"), encoding="utf-8")
    out, text = edit(edits=[{"old": "Two", "new": "2"}], heading="Two")
    assert out["ok"], out
    assert text.endswith("## Two\n\n- 2\n")


def test_text_only_in_the_heading_line_is_not_found(edit):
    out, text = edit(edits=[{"old": "Two", "new": "2"}], heading="Two")
    assert out["ok"] is False and "matches 0 times" in str(out)
    assert text == LOGS
