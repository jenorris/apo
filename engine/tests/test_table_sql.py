"""edit_table: number comparisons, limits, and what survives a statement (table_sql)."""

from __future__ import annotations

import time

import pytest

from apo_engine import ops_edit, table_sql

from test_edit_tools import _etag, _text, vault  # noqa: F401 - fixture

COLS = ["Item", "Qty", "Min", "Note"]
ROWS = [["Rope", "1", "0", ""], ["Lamp", "2", "0", ""], ["Coil", "10", "0", ""], ["Net", "", "", ""],
        ["Oar", "n/a", "", ""], ["Peg", "007", "", ""]]


def _left(sql: str) -> list[str]:
    return [r[0] for r in table_sql.run(sql, COLS, ROWS)[1]]


@pytest.mark.parametrize("where, removed", [
    ("Qty > 1", ["Lamp", "Coil", "Peg"]),
    ("Qty > 100", []),
    ("1 < Qty", ["Lamp", "Coil", "Peg"]),
    ("Qty < 5", ["Rope", "Lamp"]),  # blank and n/a are not numbers: they never match
    ("Qty = 1", ["Rope"]),
    ("Qty <> 1", ["Lamp", "Coil", "Net", "Oar", "Peg"]),
    ("Qty = '1'", ["Rope"]),
    ("Qty IN (1, 7)", ["Rope", "Peg"]),
    ("Qty BETWEEN 2 AND 10", ["Lamp", "Coil", "Peg"]),
    ("Qty NOT BETWEEN 2 AND 10", ["Rope"]),
    ("Qty >= (SELECT max(num(Qty)) FROM t)", ["Coil"]),
    ("CAST(Qty AS INTEGER) > 7", ["Coil"]),
    ("Qty > Min", ["Rope", "Lamp", "Coil", "Oar"]),  # numbers with numbers, text with text, never mixed
    ("Item = 'Rope > 1'", []),
])
def test_a_column_compared_with_a_number_is_read_as_a_number(where, removed):
    left = _left(f"DELETE FROM t WHERE {where}")
    assert [r[0] for r in ROWS if r[0] not in left] == removed


def test_case_forms_compare_numbers_and_set_still_assigns():
    out = table_sql.run("UPDATE t SET Note = CASE Qty WHEN 1 THEN 'one' WHEN 7 THEN 'seven' ELSE '' END, Min = 5 "
                        "WHERE Qty < 8", COLS, ROWS)[1]
    assert [tuple(r) for r in out if r[3] or str(r[2]) == "5"] == [
        ("Rope", "1", 5, "one"), ("Lamp", "2", 5, ""), ("Peg", "007", 5, "seven")]


def test_two_columns_in_order_compare_as_numbers_or_as_text():
    rows = [["a", "10", "9"], ["b", "9", "10"], ["c", "", "5"], ["d", "2026-02-01", "2026-01-31"]]
    left = table_sql.run("DELETE FROM t WHERE x < y", ["k", "x", "y"], rows)[1]
    assert [r[0] for r in left] == ["a", "c", "d"]
    left = table_sql.run("DELETE FROM t WHERE x BETWEEN 1 AND y", ["k", "x", "y"], rows)[1]
    assert [r[0] for r in left] == ["a", "c", "d"]


def test_the_largest_text_is_not_the_largest_number():
    with pytest.raises(table_sql.TableSqlError) as e:
        table_sql.run("DELETE FROM t WHERE 5 < (SELECT max(Qty) FROM t)", COLS, ROWS)
    assert "write max(num(Qty))" in e.value.message


def test_cells_keep_their_text():
    out = table_sql.run("UPDATE t SET Note = 'x' WHERE Qty = 7", COLS, ROWS)[1]
    assert ("Peg", "007", "", "x") in out


def test_a_computed_text_value_compared_with_a_number_is_refused_with_the_fix():
    with pytest.raises(table_sql.TableSqlError) as e:
        table_sql.run("DELETE FROM t WHERE replace(Qty, '$', '') > 5", COLS, ROWS)
    assert "num(replace(Qty, '$', ''))" in e.value.message
    assert _left("DELETE FROM t WHERE num(replace(Qty, '$', '')) > 5") == ["Rope", "Lamp", "Net", "Oar"]


@pytest.mark.parametrize("sql, code", [
    ("INSERT INTO t(Item) WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT x FROM c", None),
    ("UPDATE t SET Note = (WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT count(*) FROM c)",
     "timeout"),
    ("INSERT INTO t(Item) WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c LIMIT 20000) SELECT x FROM c",
     "too_large"),
    ("UPDATE t SET Note = randomblob(1000000000)", "bad_sql"),
])
def test_a_runaway_statement_stops(sql, code):
    t0 = time.perf_counter()
    with pytest.raises(table_sql.TableSqlError) as e:
        table_sql.run(sql, COLS, ROWS, timeout_ms=400)
    assert e.value.code in ({code} if code else {"timeout", "too_large"})
    assert time.perf_counter() - t0 < 5


def test_edit_table_compares_numbers(vault):  # noqa: F811
    out = ops_edit.edit_table("loot.md", "DELETE FROM t WHERE Qty > 1", if_match=_etag("loot.md"))
    assert out["ok"], out
    t = _text(vault, "loot.md")
    assert "Rope" in t and "Dagger" not in t and "Potion" not in t


def test_deleting_every_row_keeps_the_header(vault):  # noqa: F811
    text = _text(vault, "loot.md").replace("|---|---|---|", "| :--- | --- | ---: |")
    (vault / "loot.md").write_text(text, encoding="utf-8")
    out = ops_edit.edit_table("loot.md", "DELETE FROM t", if_match=_etag("loot.md"))
    assert out["ok"], out
    t = _text(vault, "loot.md")
    assert "Item" in t and "Owner" in t and "Qty" in t and "Rope" not in t
    assert ":-" in t and "-:" in t  # alignments too
    out = ops_edit.edit_table("loot.md", "INSERT INTO t VALUES ('Net', 'Sefa', 3)", if_match=_etag("loot.md"))
    assert out["ok"], out
    assert "Net" in _text(vault, "loot.md")


def test_duplicate_headers_are_an_error_reply(vault):  # noqa: F811
    (vault / "dup.md").write_text("# D\n\n| A | A |\n|---|---|\n| 1 | 2 |\n", encoding="utf-8")
    out = ops_edit.edit_table("dup.md", "DELETE FROM t", if_match=_etag("dup.md"))
    assert out["ok"] is False and out["error"]
