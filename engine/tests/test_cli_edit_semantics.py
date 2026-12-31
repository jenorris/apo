"""`apo replace` and `apo field` against the real edit_note: what lands in the file."""

from __future__ import annotations

import importlib.util
import json
import random
import re
import sys
from pathlib import Path

import pytest
from pydantic_core import to_json

from apo_engine import ops, ops_edit
from apo_engine.content import _parse_frontmatter

from test_edit_tools import vault  # noqa: F401 - fixture

HEAD = "---\ntitle: N\nmeta:\n  b: 2\n  due-date: x\n  d.o: 1\n  deep:\n    x: 1\n    y: 2\ntodos:\n- id: a\n  s: {p: 1}\n---\n"
BODY = "intro foo foo\n\n## foo sec\n\nfoo one Foo\n\n### sub\n\nfoo\n\n## Last\n\nfoo\n"


@pytest.fixture
def cli(vault, monkeypatch):  # noqa: F811
    spec = importlib.util.spec_from_file_location("apo_cli_edit", Path(__file__).resolve().parents[2] / "cli" / "apo.py")
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)  # its dataclasses look the module up
    spec.loader.exec_module(mod)

    def call(tool, args):
        args = {k: v for k, v in args.items() if k != "vault"}
        if tool == "read_note":
            out = ops_edit.slim(ops.read_note(args.pop("path"), **args), keep_tip=True)
        else:
            assert tool == "edit_note"
            out = ops_edit.edit_note(args.pop("path"), **args)
        if not out.get("ok"):
            raise mod.ApoError(out.get("message") or out["error"])
        return json.loads(to_json(out))  # as the wire: every key is text

    monkeypatch.setattr(mod, "apo_call", call)
    note = vault / "n.md"
    note.write_text(HEAD + BODY, encoding="utf-8")
    ops_ = mod.Ops(mod.Scope("v"))
    ops_.note, ops_.Error, ops_.mod = note, mod.ApoError, mod
    return ops_


def _body(cli) -> str:
    return cli.note.read_text(encoding="utf-8").split("---\n", 2)[2]


@pytest.mark.parametrize("kw, want", [
    ({}, BODY.replace("foo", "bar", 1)),
    ({"heading": "foo sec"}, BODY.replace("foo one", "bar one")),
    ({"heading": "sub"}, BODY.replace("### sub\n\nfoo", "### sub\n\nbar")),
    ({"heading": "Last"}, BODY.replace("## Last\n\nfoo", "## Last\n\nbar")),
    ({"heading": "foo sec", "ignore_case": True}, BODY.replace("foo one", "bar one")),
])
def test_first_replaces_only_the_first_match(cli, kw, want):
    assert "CHANGED" in cli.replace_text("n.md", "foo", "bar", all=False, **kw)
    assert _body(cli) == want


@pytest.mark.parametrize("text", ["aaaa\n", "x\nx\nx\n", "ab-" * 500 + "\n", "ab " * 500 + "ab", "é🙂é🙂é🙂\n",
                                  "ab\r\nab\r\nab\r\n"], ids=["run", "lines", "long", "no-newline", "emoji", "crlf"])
def test_first_works_when_the_text_repeats_itself(cli, text):
    find = text.strip()[:2].strip()
    cli.note.write_bytes(text.encode())
    cli.replace_text("n.md", find, "<new>", all=False)
    text = text.replace("\r\n", "\n")
    assert cli.note.read_text(encoding="utf-8").rstrip("\n") == text.replace(find, "<new>", 1).rstrip("\n")


def test_all_in_a_section_leaves_its_heading_line(cli):
    cli.replace_text("n.md", "foo", "bar", heading="foo sec", ignore_case=True)
    assert _body(cli) == BODY.replace("foo one Foo", "bar one bar").replace("### sub\n\nfoo", "### sub\n\nbar")


def test_text_only_in_the_heading_line_is_not_found(cli):
    with pytest.raises(cli.Error, match="not found"):
        cli.replace_text("n.md", "Last", "x", heading="Last")


@pytest.mark.parametrize("name, value, meta", [
    ("meta", {"a": 1}, {"a": 1}),
    ("meta", {}, {}),
    ("meta", {"deep": {"y": 3}, "due-date": "z"}, {"deep": {"y": 3}, "due-date": "z"}),
    ("meta", 5, 5),
    ("meta.deep", {"z": 1}, {"b": 2, "due-date": "x", "d.o": 1, "deep": {"z": 1}}),
])
def test_set_replaces_an_object(cli, name, value, meta):
    assert f"field '{name}': " in cli.set_field("n.md", name, value)
    assert _parse_frontmatter(cli.note.read_text(encoding="utf-8"))["meta"] == meta


def test_set_replaces_an_object_inside_a_list_item(cli):
    out = cli.set_field("n.md", "todos[id=a].s", {"q": 2})
    assert '{"p": 1} → {"q": 2}' in out
    assert _parse_frontmatter(cli.note.read_text(encoding="utf-8"))["todos"] == [{"id": "a", "s": {"q": 2}}]


def test_set_reports_a_nested_field_as_it_is(cli):
    assert "field 'meta.deep.x': 1 → 9" in cli.set_field("n.md", "meta.deep.x", 9)
    assert "NO CHANGE" in cli.set_field("n.md", "meta.deep.x", 9)
    assert "NO CHANGE" in cli.set_field("n.md", "meta.deep", {"x": 9, "y": 2})
    assert "added field 'meta.deep.n': 1" in cli.set_field("n.md", "meta.deep.n", 1)
    assert "removed field 'meta.deep.x' (was 9)" in cli.set_field("n.md", "meta.deep.x", action="remove")
    assert "has no field" in cli.set_field("n.md", "meta.deep.x", action="remove")


@pytest.mark.parametrize("old, new", [("1", True), ("true", 1), ("1", 1.0)])
def test_a_change_of_type_is_reported(cli, old, new):
    cli.note.write_text(f"---\nmeta:\n  b: {old}\n---\n# N\n", encoding="utf-8")
    assert f"{old} → {json.dumps(new)}" in cli.set_field("n.md", "meta.b", new)
    assert f"  b: {json.dumps(new)}\n" in cli.note.read_text(encoding="utf-8")


def test_set_replaces_an_object_with_boolean_and_number_keys(cli):
    cli.note.write_text("---\nmeta:\n  on: x\n  null: y\n  2024: z\n---\n# N\n", encoding="utf-8")
    cli.set_field("n.md", "meta", {"a": 1})
    assert _parse_frontmatter(cli.note.read_text(encoding="utf-8"))["meta"] == {"a": 1}


def test_keys_with_dots_and_dashes_are_reached(cli):
    cli.note.write_text("---\ndotted.key: 1\nmeta:\n  due-date: x\n  2024: y\n---\n# N\n", encoding="utf-8")
    assert "field 'meta.due-date': \"x\" → \"q\"" in cli.set_field("n.md", "meta.due-date", "q")
    assert "removed field 'meta.2024'" in cli.set_field("n.md", "meta.2024", action="remove")
    assert "added field 'meta.new-key': 1" in cli.set_field("n.md", "meta.new-key", 1)
    assert "field 'dotted.key': 1 → 2" in cli.set_field("n.md", "dotted.key", 2)
    assert "removed field 'dotted.key' (was 2)" in cli.set_field("n.md", "dotted.key", action="remove")
    assert _parse_frontmatter(cli.note.read_text(encoding="utf-8")) == {"meta": {"due-date": "q", "new-key": 1}}


def test_a_selected_item_that_changes_its_id_shows_the_new_value(cli):
    assert '→ {"id": "b"}' in cli.set_field("n.md", "todos[id=a]", {"id": "b"})


def test_a_quoted_top_level_name_is_the_field_it_names(cli):
    cli.note.write_text("---\ntags: [a]\nmeta: {b: 2}\ndue-date: x\n---\n# N\n", encoding="utf-8")
    assert "field '\"tags\"': [\"a\"] → [\"a\", \"b\"]" in cli.set_field("n.md", '"tags"', "b", action="add")
    assert '{"b": 2} → {"a": 1}' in cli.set_field("n.md", '"meta"', {"a": 1})
    assert "NO CHANGE" in cli.set_field("n.md", '"due-date"', "x")
    assert "removed field" in cli.set_field("n.md", '"due-date"', action="remove")
    assert _parse_frontmatter(cli.note.read_text(encoding="utf-8")) == {"tags": ["a", "b"], "meta": {"a": 1}}


@pytest.mark.parametrize("name", ['"tags', '"t\\qgs"', "a..b", "tags.", "[id=a]", "meta .b", "meta. b"])
def test_a_malformed_name_writes_nothing(cli, name):
    with pytest.raises(cli.Error):
        cli.set_field("n.md", name, 1)
    assert cli.note.read_text(encoding="utf-8") == HEAD + BODY


LOCKED = "---\ndotted.key: 1\ndotted: {key: 2, other: 3}\nmeta: {b: 2, c: 3}\ntodos:\n- {id: a, s: 1}\n- {id: b, s: 2}\n---\n# N\n"


@pytest.mark.parametrize("lock, name, value, blocked", [
    ("dotted.key", "dotted.key", 9, True), ("dotted.key", '"dotted.key"', 9, True), ('"dotted.key"', "dotted.key", 9, True),
    ('"dotted.key"', "dotted.other", 9, False), ("dotted.key", "dotted.other", 9, False),
    ("meta.b", "meta", {"z": 1}, True), ("meta.b", '"meta"."b"', 9, True), ("meta.b", "meta.c", 9, False),
    ("meta.new", "meta.new", 9, True), ("meta.new", "meta", {"new": 1}, True), ("absent.key", '"absent.key"', 9, True),
    ("todos[id=a]", "todos.0", {}, True), ("todos[id=a]", "todos.0.s", 9, True), ("todos[id=a]", "todos[id=b].s", 9, False),
    ("todos.0", "todos[id=a].s", 9, True), ("todos[id=a]", "todos", [], True), ("meta", "metadata", 9, False),
])
def test_a_lock_covers_the_field_what_is_in_it_and_what_holds_it(cli, lock, name, value, blocked):
    cli.note.write_text(LOCKED, encoding="utf-8")
    cli.s.locked_fields = [lock]
    if blocked:
        with pytest.raises(cli.Error, match="locked"):
            cli.set_field("n.md", name, value)
        assert cli.note.read_text(encoding="utf-8") == LOCKED
    else:
        assert "CHANGED" in cli.set_field("n.md", name, value)


@pytest.mark.parametrize("key, shown", [("on", "true"), ("Off", "false"), ("10:30", "630"), ("1:2.5", "62.5"), ("-1:30", "-90")])
@pytest.mark.parametrize("nested", [False, True])
def test_a_lock_covers_both_names_of_a_key(cli, key, shown, nested):
    text = f"---\nmeta:\n  {key}: x\n---\n# N\n" if nested else f"---\n{key}: x\n---\n# N\n"
    names = [f"meta.{json.dumps(n)}" if nested else n for n in (key, shown)] + ([] if nested else [json.dumps(key)])
    for lock in names:
        for name in names:
            cli.note.write_text(text, encoding="utf-8")
            cli.s.locked_fields = [lock]
            with pytest.raises(cli.Error, match="locked"):
                cli.set_field("n.md", name, "y")
            assert cli.note.read_text(encoding="utf-8") == text
    cli.s.locked_fields = []
    for name in names:
        cli.note.write_text(text, encoding="utf-8")
        assert '"x" → "y"' in cli.set_field("n.md", name, "y")
        got = _parse_frontmatter(cli.note.read_text(encoding="utf-8"))
        assert list((got["meta"] if nested else got).values()) == ["y"]


@pytest.mark.parametrize("lock, name, value, action", [
    ("todos[id=a]", "todos", {"id": "a"}, "add"),  # would make the lock ambiguous
    ("todos[id=a]", "todos[id=b].id", "a", "set"),
    ("todos[id=new]", "todos", {"id": "new"}, "add"),
    ("todos.1", "todos.0", None, "remove"),  # would move the locked position
    ("todos.1.s", "todos[id=a]", None, "remove"),
    ("todos.2", "todos", {"id": "c"}, "add"),
    ("todos[id=a]", "todos.2", {"id": "a"}, "set"),
    ("todos[id=a]", "todos.3.id", "a", "set"),
    ("todos[id=new]", "todos.2", {"id": "new"}, "set"),
])
def test_an_edit_elsewhere_cannot_change_what_a_lock_points_at(cli, lock, name, value, action):
    cli.note.write_text(LOCKED, encoding="utf-8")
    cli.s.locked_fields = [lock]
    with pytest.raises(cli.Error, match="locked"):
        cli.set_field("n.md", name, value, action=action)
    assert cli.note.read_text(encoding="utf-8") == LOCKED


@pytest.mark.parametrize("name, value, action", [("todos.0.s", 9, "set"), ("todos", {"id": "z"}, "add"), ("todos.1", None, "remove")])
def test_an_ambiguous_lock_covers_the_whole_list(cli, name, value, action):
    text = LOCKED.replace("id: b", "id: a")
    cli.note.write_text(text, encoding="utf-8")
    cli.s.locked_fields = ["todos[id=a].s"]
    with pytest.raises(cli.Error, match="locked"):
        cli.set_field("n.md", name, value, action=action)
    assert cli.note.read_text(encoding="utf-8") == text


def test_removing_another_item_leaves_a_lock_by_id_alone(cli):
    cli.note.write_text(LOCKED, encoding="utf-8")
    cli.s.locked_fields = ["todos[id=b].s"]
    assert "CHANGED" in cli.set_field("n.md", "todos[id=a]", action="remove")


def test_adding_to_a_list_does_not_touch_a_locked_item_in_it(cli):
    cli.note.write_text(LOCKED, encoding="utf-8")
    cli.s.locked_fields = ["todos[id=a]"]
    assert "CHANGED" in cli.set_field("n.md", "todos", {"id": "c"}, action="add")
    cli.s.locked_fields = ["todos"]
    with pytest.raises(cli.Error, match="locked"):
        cli.set_field("n.md", "todos", {"id": "d"}, action="add")


@pytest.mark.parametrize("name", ["meta", '"meta"', "meta.b", '"meta".b', '"m\\u0065ta"'])
def test_a_locked_field_is_locked_however_it_is_named(cli, name):
    cli.s.locked_fields = ["meta"]
    with pytest.raises(cli.Error, match="locked"):
        cli.set_field("n.md", name, 1)
    assert cli.note.read_text(encoding="utf-8") == HEAD + BODY


def test_a_null_inside_an_object_is_refused_and_writes_nothing(cli):
    with pytest.raises(cli.Error, match="cannot hold null"):
        cli.set_field("n.md", "meta", {"b": 3, "deep": {"x": None}})
    assert cli.note.read_text(encoding="utf-8") == HEAD + BODY


@pytest.mark.parametrize("name", ["3.11", "1.5", "2026.3"])
def test_a_new_decimal_name_is_one_key(cli, name):
    assert f"added field '{name}': \"v\"" in cli.set_field("n.md", name, "v")
    assert json.loads(to_json(_parse_frontmatter(cli.note.read_text(encoding="utf-8"))))[name] == "v"


def test_a_quoted_step_reaches_past_a_key_written_like_the_path(cli):
    cli.note.write_text("---\nmeta.b: 1\nmeta: {b: 2}\n---\n# N\n", encoding="utf-8")
    assert "2 → 3" in cli.set_field("n.md", 'meta."b"', 3)
    assert "1 → 4" in cli.set_field("n.md", "meta.b", 4)
    assert _parse_frontmatter(cli.note.read_text(encoding="utf-8")) == {"meta.b": 4, "meta": {"b": 3}}


def test_removing_one_of_two_equal_items_is_a_change(cli):
    cli.note.write_text("---\ntags: [a, a]\n---\n# N\n", encoding="utf-8")
    assert "removed field 'tags.0'" in cli.set_field("n.md", "tags.0", action="remove")


def test_replacing_an_object_under_a_bare_clock_key_keeps_one_key(cli):
    cli.note.write_text("---\n10:30: [7, {id: b, s: 1}]\n---\n# N\n", encoding="utf-8")
    cli.set_field("n.md", '"630".1', {"id": "a"})
    assert _parse_frontmatter(cli.note.read_text(encoding="utf-8")) == {630: [7, {"id": "a"}]}


def test_a_number_after_a_missing_number_is_refused(cli):
    with pytest.raises(cli.Error):
        cli.set_field("n.md", "meta.3.1", "v")
    assert cli.note.read_text(encoding="utf-8") == HEAD + BODY


def test_ids_that_differ_in_case_are_different_items(cli):
    cli.note.write_text("---\ntodos:\n- {id: a, l: [p]}\n- {id: A, l: [q]}\n---\n# N\n", encoding="utf-8")
    cli.set_field("n.md", "todos[id=a].l", "k", action="add")
    cli.set_field("n.md", "todos[id=A]", {"id": "A"})
    assert _parse_frontmatter(cli.note.read_text(encoding="utf-8"))["todos"] == [{"id": "a", "l": ["p", "k"]}, {"id": "A"}]


STEPS = ["meta", "todos", "tags", "b", "id", "s", "new", "due-date", "b.c", "on", "true", "10:30", "630", "2024", "0", "1", "3", "nil"]
VALUES = ["v", "a", 7, 1.5, True, [], ["v", 7], [{"id": "a"}], {}, {"id": "a"}, {"id": "b", "s": 1}, {"b": {"z": 1}}, {"b.c": 1, "on": 2}]


def _random_name(rng) -> str:
    name = ""
    for i in range(rng.choice([1, 1, 2, 2, 3])):
        if i and rng.random() < 0.3:
            name += f"[id={rng.choice(['a', 'A', 'b', '1', 'zz'])}]"
        else:
            step = rng.choice(STEPS)
            name += ("." if i else "") + (json.dumps(step) if rng.random() < 0.25 else step)
    return name


def _random_note(rng) -> str:
    def item():
        return rng.choice(["{id: a, s: 1}", "{id: A}", "{id: b, s: [x]}", "{id: 1, b: {b: 1}}", "7", "[1, 2]"])

    def value(deep=True):
        flat = ["1", "true", "x", "null", "[v, 7]", "{b: 1, b.c: 2}", "[" + ", ".join(item() for _ in range(rng.randint(0, 3))) + "]"]
        return rng.choice(flat)

    keys = rng.sample(["meta", "todos", "tags", "due-date", "b.c", "on", "10:30", "2024", "nil", "meta.b", "3"], rng.randint(2, 6))
    text = "---\n" + "".join(f"{k}: {value()}\n" for k in keys)
    if "meta" not in keys and rng.random() < 0.7:
        text += "meta:\n" + "".join(f"  {k}: {value()}\n" for k in rng.sample(["b", "due-date", "b.c", "on", "10:30", "2024", "todos"], 3))
    return text + "---\n# N\n"


@pytest.mark.parametrize("seed", range(4))
def test_random_field_edits_do_what_they_say(cli, seed):
    """The CLI resolves names itself, so it must agree with the engine about every edit it sends."""
    from apo_engine import fm_path

    rng, mod, landed = random.Random(seed), cli.mod, 0
    for _ in range(250):
        text, name = _random_note(rng), _random_name(rng)
        action, value = rng.choice(["set", "set", "add", "remove"]), rng.choice(VALUES)
        cli.s.locked_fields = locks = [_random_name(rng) for _ in range(rng.choice([0, 0, 1, 2]))]
        cli.note.write_text(text, encoding="utf-8")
        fields = json.loads(to_json(_parse_frontmatter(text)))
        case = f"{text}{action} {name} {value!r} locks={locks}"
        try:
            said = cli.set_field("n.md", name, value, action=action)
        except cli.Error:
            assert cli.note.read_text(encoding="utf-8") == text, case
            continue
        landed += 1
        shown = json.loads(to_json(_parse_frontmatter(cli.note.read_text(encoding="utf-8"))))
        ref = mod.find_field(fields, name)
        if action == "add":
            items = value if isinstance(value, list) else [value]
            value = (ref.value or []) + [v for v in items if not any(mod.same_json(v, c) for c in ref.value or [])]
        want = mod.edited(fields, ref, value, action == "remove")
        assert mod.same_json(want, shown), f"{case}\nsaid {said}\nwant {want}\ngot  {shown}"
        assert ("NO CHANGE" in said) == mod.same_json(fields, shown), f"{case}\nsaid {said}\ngot {shown}"
        for lock in locks:
            for alias in (lock, re.sub(r"\bon\b", "true", lock).replace("10:30", "630")):
                was, now = (fm_path.lookup(d, ops_edit._field_for(alias, d)) for d in (fields, shown))
                assert was[0] == now[0] and mod.same_json(was[1], now[1]), f"{case}\nsaid {said}\nlock {alias}: {was} → {now}"
    assert landed > 60
