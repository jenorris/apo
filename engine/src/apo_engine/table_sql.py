"""Run one ``edit_table`` statement on an in-memory copy of a Markdown table.

Cells are text and are stored as text, so what an agent writes (``007``, ``2.50``) is what
the note gets. SQLite sorts all text above any number, so ``Qty > 1`` on such a column is
true for every row and ``Qty = 1`` for none. :func:`numeric_compare` fixes the statement
before it runs: a column compared with a number is read as a number, two columns put in
order (``Stock < Min``) are read as numbers when both cells hold one, and anything else
compared with a number is refused with the fix (``num(...)``).

The statement runs under an authorizer (table ``t`` only) with the same time and value
caps as ``query``, plus a row cap and a cap on the table's memory.
"""
from __future__ import annotations

import re
import sqlite3
import time
from typing import Any

from apo_engine.sql_read import TIME_CAP_MS, VALUE_MAX

MAX_ROWS = 10_000
MAX_PAGES = 16_384  # of 4 KiB: 64 MiB for the in-memory table

_NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_TOKEN_RE = re.compile(
    r"(?P<ws>\s+|--[^\n]*|/\*.*?\*/)"
    r"|(?P<str>'(?:[^']|'')*')"
    r"|(?P<id>\"(?:[^\"]|\"\")*\"|\[[^\]]*\]|`(?:[^`]|``)*`|[^\W\d][\w$]*)"
    r"|(?P<num>0[xX][0-9a-fA-F]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"|(?P<op>\|\||<=|>=|<>|!=|==|<<|>>|->>|->|.)",
    re.S,
)
_COMPARE = {"=", "==", "!=", "<>", "<", "<=", ">", ">=", "IS"}
_ORDERED = {"<", "<=", ">", ">=", "BETWEEN"}
_ARITH = {"+", "-", "*", "/", "%", "&", "|", "~", "<<", ">>"}
# Words that end an operand.
_STOP = {"AND", "OR", "NOT", "WHERE", "WHEN", "THEN", "ELSE", "CASE", "SET", "ON", "HAVING", "SELECT", "IN", "IS",
         "BETWEEN", "LIKE", "GLOB", "REGEXP", "MATCH", "VALUES", "RETURNING", "BY", "LIMIT", "OFFSET", "FROM",
         "COLLATE", "ORDER", "GROUP", "ESCAPE", "ISNULL", "NOTNULL", "AS", "DISTINCT", "UNION", "ASC", "DESC"}
_NUMERIC_FUNCS = {"num", "abs", "round", "length", "count", "sum", "total", "avg", "instr", "unicode", "sign", "ceil",
                  "ceiling", "floor", "trunc", "mod", "pow", "power", "sqrt", "julianday", "unixepoch", "random",
                  "octet_length", "row_number", "rank", "dense_rank"}
_NUMERIC_TYPES = ("INT", "REAL", "NUM", "DEC", "FLOA", "DOUB")


class TableSqlError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _num(v: Any) -> int | float | None:
    """The number a cell holds, or None. Only plain numbers count: ``1,200`` and ``$3`` do not."""
    if v is None or isinstance(v, (int, float)):
        return v
    s = str(v).strip()
    if not _NUMBER_RE.fullmatch(s):
        return None
    try:
        n = int(s)
        return n if -(2**63) <= n < 2**63 else float(n)
    except ValueError:
        return float(s)


def _same(v: Any, *others: Any) -> Any:
    """``v`` as one side of a column-to-column comparison: a number when every side is one,
    its text when none is, NULL (no match) when they differ."""
    n, rest = _num(v), [_num(o) for o in others]
    if n is not None and None not in rest:
        return n
    return v if n is None and not any(o is not None for o in rest) else None


class _Statement:
    """Tokens of one statement, and the edits that make its number comparisons numeric."""

    def __init__(self, sql: str, columns: list[str]):
        self.sql = sql
        self.columns = {c.casefold() for c in columns}
        self.tok = [(m.lastgroup, m.group(), m.start(), m.end()) for m in _TOKEN_RE.finditer(sql)
                    if m.lastgroup != "ws"]
        self.pair: dict[int, int] = {}
        stack: list[int] = []
        for i, (_, text, _, _) in enumerate(self.tok):
            if text == "(":
                stack.append(i)
            elif text == ")" and stack:
                j = stack.pop()
                self.pair[i], self.pair[j] = j, i
        self.wraps: dict[tuple[int, int], tuple[str, str]] = {}  # operand -> (function, more arguments)

    # -- tokens

    def word(self, i: int) -> str:
        """Token ``i`` upper-cased when it is an operator or a bare word, else ""."""
        if not 0 <= i < len(self.tok):
            return ""
        kind, text, _, _ = self.tok[i]
        return text.upper() if kind == "op" or (kind == "id" and text[0] not in "\"[`") else ""

    def is_column(self, i: int) -> bool:
        kind, text, _, _ = self.tok[i]
        if kind != "id":
            return False
        name = text[1:-1].replace(text[0] * 2, text[0]) if text[0] in "\"`" else text.strip("[]")
        return name.casefold() in self.columns

    def _stops(self, i: int) -> bool:
        w = self.word(i)
        return w in _STOP or w in _COMPARE or w in {",", "(", ")", ";", "END"}

    def left(self, i: int) -> tuple[int, int]:
        """Operand ending just before token ``i`` as ``[lo, hi)``."""
        lo = i
        while lo > 0:
            if self.word(lo - 1) == ")" and lo - 1 in self.pair:
                lo = self.pair[lo - 1]
                continue
            if self.word(lo - 1) == "END":  # CASE … END: one opaque value
                return lo - 1, i
            if self._stops(lo - 1):
                break
            lo -= 1
        return lo, i

    def right(self, i: int) -> tuple[int, int]:
        """Operand starting at token ``i`` as ``[lo, hi)``."""
        hi = i
        while hi < len(self.tok):
            if self.word(hi) == "(" and hi in self.pair:
                hi = self.pair[hi] + 1
                continue
            if self._stops(hi):
                break
            hi += 1
        return i, max(hi, i + 1) if self.word(i) == "CASE" else hi

    # -- what an operand is

    def core(self, span: tuple[int, int]) -> tuple[int, int]:
        """``span`` without outer parentheses; for a scalar subquery, its first result column."""
        lo, hi = span
        while True:
            if hi - lo > 1 and self.word(lo) == "(" and self.pair.get(lo) == hi - 1:
                lo, hi = lo + 1, hi - 1
            elif lo < hi and self.word(lo) == "SELECT":
                lo, hi = self.right(lo + 1 + (self.word(lo + 1) in ("DISTINCT", "ALL")))
            else:
                return lo, hi

    def kind(self, span: tuple[int, int]) -> str:
        """``number`` | ``column`` | ``constant`` (a string, NULL, rowid …) | ``unknown``."""
        lo, hi = self.core(span)
        if lo >= hi:
            return "unknown"
        if hi - lo == 1:
            if self.is_column(lo):
                return "column"
            return {"num": "number", "id": "constant", "str": "constant"}.get(self.tok[lo][0], "unknown")
        if hi - lo == 3 and self.word(lo + 1) == "." and self.is_column(lo + 2):
            return "column"
        i, arith, concat = lo, False, False
        while i < hi:
            if self.word(i) == "(" and i in self.pair:
                i = self.pair[i] + 1
                continue
            arith, concat = arith or self.word(i) in _ARITH, concat or self.word(i) in {"||", "->", "->>"}
            i += 1
        if concat:
            return "unknown"
        if arith:
            return "number"
        if self.word(lo + 1) == "(" and self.pair.get(lo + 1) == hi - 1:
            name = self.word(lo).lower()
            if name in ("max", "min", "coalesce", "ifnull"):
                args = self._list(lo + 1)
                return "number" if args and all(self.kind(a) == "number" for a in args) else "unknown"
            if name == "cast":
                return "number" if self._cast_type(hi - 1).startswith(_NUMERIC_TYPES) else "unknown"
            return "number" if name in _NUMERIC_FUNCS else "unknown"
        return "unknown"

    def _list(self, open_: int) -> list[tuple[int, int]]:
        """Operands of a parenthesized comma list whose ``(`` is token ``open_``."""
        out, j = [], open_ + 1
        while j < self.pair[open_]:
            out.append(self.right(j))
            j = max(out[-1][1], j) + 1
        return out

    def _text(self, span: tuple[int, int]) -> str:
        return self.sql[self.tok[span[0]][2]:self.tok[span[1] - 1][3]] if span[1] > span[0] else "the value"

    def _cast_type(self, close: int) -> str:
        i = close - 1
        while i > self.pair[close] and self.word(i) != "AS":
            i = self.pair.get(i, i) - 1
        return self.word(i + 1) if self.word(i) == "AS" else ""

    # -- edits

    def _compare(self, sides: list[tuple[int, int]], fn: str) -> None:
        """``sides`` meet in one comparison: when one is a number, columns are read as numbers."""
        kinds = [self.kind(s) for s in sides]
        if fn == "num" and set(kinds) == {"column"}:
            for side in sides:
                self.wraps[side] = "same", "".join(f", {self._text(o)}" for o in sides if o != side)
        if "number" not in kinds:
            return
        for side, kind in zip(sides, kinds):
            if kind == "column":
                self.wraps[side] = fn, ""
            elif kind == "unknown":
                side = self.core(side)
                text, name = self._text(side), self.word(side[0]).lower()
                fix = f"num({text})"
                if name in ("max", "min") and self.pair.get(side[0] + 1) == side[1] - 1:  # not the largest text
                    fix = f"{name}({', '.join(f'num({self._text(a)})' for a in self._list(side[0] + 1))})"
                raise TableSqlError(
                    "bad_sql",
                    f"cells are text, so comparing {text} with a number would match the wrong rows; "
                    f"write {fix} (num is NULL when the text is not a plain number)")

    def _is_assignment(self, i: int, in_set: bool) -> bool:
        lo, _ = self.left(i)
        return in_set and self.word(lo - 1) in {"SET", ","}

    def scan(self) -> str:
        depth = case = 0
        in_set = False
        for i in range(len(self.tok)):
            w = self.word(i)
            if w in "()" and w:
                depth += 1 if w == "(" else -1
            elif w == "CASE":
                case += 1
                self._simple_case(i)
            elif w == "END":
                case -= 1
            elif depth == 0 and case == 0 and w in {"SET", "WHERE", "FROM", "RETURNING"}:
                in_set = w == "SET"
            elif w in _COMPARE:
                if w in {"=", "=="} and self._is_assignment(i, in_set and depth == 0 and case == 0):
                    continue
                r = i + 1 + (w == "IS" and self.word(i + 1) == "NOT")
                self._compare([self.left(i), self.right(r)], "num" if w in _ORDERED else "cell")
            elif w == "BETWEEN":
                lo = self.right(i + 1)
                self._compare([self._before(i), lo, self.right(lo[1] + 1)], "num")
            elif w == "IN" and self.word(i + 1) == "(" and i + 1 in self.pair:
                self._in_list(i)
        return self._rewritten()

    def _before(self, i: int) -> tuple[int, int]:
        return self.left(i - 1 if self.word(i - 1) == "NOT" else i)

    def _in_list(self, i: int) -> None:
        close = self.pair[i + 1]
        if self.word(i + 2) == "SELECT":
            return self._compare([self._before(i), (i + 1, close + 1)], "cell")
        self._compare([self._before(i), *self._list(i + 1)], "cell")

    def _simple_case(self, i: int) -> None:
        """``CASE Qty WHEN 1 THEN …`` compares ``Qty`` with each WHEN value."""
        base = self.right(i + 1)
        if base[1] <= base[0] or self.word(base[1]) != "WHEN":
            return
        sides, j, nested = [base], base[1], 0
        while j < len(self.tok) and not (self.word(j) == "END" and not nested):
            nested += (self.word(j) == "CASE") - (self.word(j) == "END")
            if self.word(j) == "WHEN" and not nested:
                sides.append(self.right(j + 1))
            j = self.pair[j] + 1 if self.word(j) == "(" and j in self.pair else j + 1
        self._compare(sides, "cell")

    def _rewritten(self) -> str:
        out = self.sql
        for (lo, hi), (fn, more) in sorted(self.wraps.items(), reverse=True):
            a, b = self.tok[lo][2], self.tok[hi - 1][3]
            out = f"{out[:a]}{fn}({out[a:b]}{more}){out[b:]}"
        return out


def numeric_compare(sql: str, columns: list[str]) -> str:
    """``sql`` with every column that meets a number in a comparison read as a number.

    Ordered comparisons use ``num(col)``: NULL for a blank or non-number cell, so the row
    never matches. Equality uses ``cell(col)``: the number, or the text when it is not one,
    so ``Qty <> 1`` still matches ``n/a``. Two columns in an ordered comparison use ``same``.
    """
    return _Statement(sql, columns).scan()


class _Guard:
    """SQLite authorizer: reads and writes of ``t``, functions, nothing else."""

    def __init__(self) -> None:
        self.denied: str | None = None

    def __call__(self, action, a1, a2, dbname, source):  # noqa: ANN001
        if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_READ):
            if a1 == "t" and dbname in ("main", None):
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ and dbname is None:
                return sqlite3.SQLITE_OK
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE):
            if action == sqlite3.SQLITE_FUNCTION and (a2 or "").lower() in {"load_extension", "readfile", "writefile"}:
                self.denied = f"function {a2}"
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.denied = f"action {action} on {a1}"
        return sqlite3.SQLITE_DENY


def _qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def run(stmt: str, headers: list[str], rows: list[list[str]], *,
        timeout_ms: int = TIME_CAP_MS) -> tuple[int, list[tuple]]:
    """``(rows changed, the table's rows after stmt)``. Raises :class:`TableSqlError`."""
    stmt = numeric_compare(stmt, headers)
    width = len(headers)
    cols = ", ".join(_qi(h) for h in headers)
    db = sqlite3.connect(":memory:")
    try:
        try:
            db.execute(f"CREATE TABLE t ({cols})")
        except sqlite3.DatabaseError as e:
            raise TableSqlError("unsupported_table", f"the table's headers cannot be SQL columns: {e}") from e
        db.executemany(f"INSERT INTO t VALUES ({','.join('?' * width)})",
                       [(list(r) + [""] * width)[:width] for r in rows])
        db.create_function("num", 1, _num, deterministic=True)
        db.create_function("cell", 1, lambda v: v if (n := _num(v)) is None else n, deterministic=True)
        db.create_function("same", -1, _same, deterministic=True)
        db.execute(f"PRAGMA max_page_count = {MAX_PAGES}")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, VALUE_MAX)
        guard = _Guard()
        db.set_authorizer(guard)
        deadline = time.perf_counter() + timeout_ms / 1000.0
        db.set_progress_handler(lambda: 1 if time.perf_counter() > deadline else 0, 2000)
        before = db.total_changes
        try:
            db.execute(stmt).fetchall()
        except sqlite3.DatabaseError as e:
            if guard.denied:
                raise TableSqlError("not_allowed", guard.denied) from e
            if "interrupted" in str(e):
                raise TableSqlError("timeout", f"the statement ran past {timeout_ms} ms; nothing was written") from e
            if "full" in str(e):
                raise TableSqlError("too_large", "the statement makes the table too large; nothing was written") from e
            raise TableSqlError("bad_sql", str(e)) from e
        changed = db.total_changes - before
        db.set_progress_handler(None, 0)
        db.set_authorizer(None)
        total = db.execute("SELECT count(*) FROM t").fetchone()[0]
        if total > max(MAX_ROWS, len(rows)):
            raise TableSqlError("too_large", f"the table would have {total} rows (max {MAX_ROWS}); nothing was written")
        return changed, db.execute(f"SELECT {cols} FROM t ORDER BY rowid").fetchall()
    finally:
        db.close()


__all__ = ["TableSqlError", "numeric_compare", "run"]
