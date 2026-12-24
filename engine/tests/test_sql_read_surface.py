"""query surface: contract containment/edge kinds, fm cap, fields_at, sidecar cache."""
from __future__ import annotations

import json
import os
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "sql_bakeoff"))

CONTRACT = textwrap.dedent("""\
    okf_version: "0.2"
    default_enforcement: soft
    containment_kinds: [hosted_by]
    edge_kinds:
      - {from: departs, to: arrives}
    link_fields:
      - {key: place, kind: held_at, contains: true}
      - {key: hosted_by, kind: hosted_by}
      - {key: depart, kind: departs}
      - {key: arrive, kind: arrives}
      - {key: from, kind: route_from}
      - {key: to, kind: route_to}
    """)

SIDECAR = textwrap.dedent("""\
    history_version: 1
    document: people/Ann.md
    milestones:
    - {id: apo-1, source: apo, version: 1, date: "2026-11-01T10:00:00+00:00", author: t, summary: "status: alive → wounded"}
    - {id: apo-2, source: apo, version: 2, date: "2026-11-10T10:00:00+00:00", author: t, summary: "status: wounded → dead; tags: +y"}
    - {id: apo-3, source: apo, version: 3, date: "2026-11-20T10:00:00+00:00", author: t, summary: "tags: −z"}
    """)


def _note(root: Path, rel: str, fm: dict, body: str = "text") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---"] + [f"{k}: {json.dumps(v)}" for k, v in fm.items()] + ["---", "", f"# {p.stem}", "", body, ""]
    p.write_text("\n".join(lines), encoding="utf-8")


@pytest.fixture(scope="module")
def _built(tmp_path_factory):
    import harness
    from apo_engine import core, embeddings, indexing, vaults

    saved_env, saved = dict(os.environ), (embeddings.embed, embeddings.query_embed)
    root = tmp_path_factory.mktemp("sqlsurface").resolve()
    vault = root / "v"
    (vault / "system/contracts").mkdir(parents=True)
    (vault / "system/contracts/okf-contract.schema.yaml").write_text(CONTRACT, encoding="utf-8")
    _note(vault, "places/Keep.md", {"okf_type": "Place", "title": "Keep"})
    _note(vault, "places/Hall.md", {"okf_type": "Place", "title": "Hall", "place": "[[Keep]]"})
    _note(vault, "places/Fair.md", {"okf_type": "Place", "title": "Fair", "hosted_by": "[[Keep]]"})
    _note(vault, "places/A.md", {"okf_type": "Place", "title": "A"})
    _note(vault, "places/B.md", {"okf_type": "Place", "title": "B"})
    _note(vault, "trips/T1.md", {"okf_type": "Trip", "title": "T1", "depart": "[[A]]", "arrive": "[[B]]"})
    _note(vault, "trips/R1.md", {"okf_type": "Route", "title": "R1", "from": "[[B]]", "to": "[[A]]"})
    _note(vault, "people/Ann.md", {"okf_type": "Character", "title": "Ann", "status": "dead", "tags": ["x", "y"]})
    (vault / "people/Ann.history.yaml").write_text(SIDECAR, encoding="utf-8")
    _note(vault, "people/Long.md", {"okf_type": "Character", "title": "Long", "tags": [f"tag{i:03d}" for i in range(200)]},
          body="word " * 300)
    cfg = root / "vaults.json"
    cfg.write_text(json.dumps({"default": "v", "vaults": {"v": {"root": str(vault), "index": str(root / "v.db")}}}),
                   encoding="utf-8")
    try:
        os.environ.update({"HOME": str(root), "APO_VAULTS": str(cfg), "APO_SURFACE": "mcp",
                           "APO_DEFERRED_DIR": str(root / "rt"), "WATCH_PID_DIR": str(root / "rt"),
                           "APO_RUNTIME_COLLECTION": "sql_surface", "APO_EMBED_BACKEND": "none"})
        harness._fake(embeddings)
        _, binds = vaults.load_bindings(force=True)
        for b in binds.values():
            with vaults.bind(b), open(os.devnull, "w") as dn:
                so, sys.stdout = sys.stdout, dn
                try:
                    indexing.index_vault(verbose=False)
                finally:
                    sys.stdout = so
        yield cfg, vault
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        embeddings.embed, embeddings.query_embed = saved
        core.writer_close()
        core.reader_close()
        vaults.invalidate_bindings_cache()


@pytest.fixture
def surf(_built, monkeypatch):
    from apo_engine import vaults
    from apo_engine.ext import okf

    cfg, vault = _built
    monkeypatch.setenv("APO_VAULTS", str(cfg))
    vaults.invalidate_bindings_cache()
    okf.clear_contract_cache()
    yield vault
    vaults.invalidate_bindings_cache()


def _rows(sql):
    from apo_engine import sql_read

    r = sql_read.query(sql)
    assert r["ok"], r
    return r["rows"]


def test_contract_parses_contains_and_edge_kinds_and_check_is_quiet():
    from apo_engine.ext.okf import contract as c

    data = c.yaml.safe_load(CONTRACT)
    parsed = c.parse_contract(data)
    assert parsed.normalized.containment_kinds == ["held_at", "hosted_by"]
    assert parsed.normalized.edge_kinds == [("departs", "arrives")]
    assert not [f for f in parsed.findings if "containment" in str(f) or "edge_kinds" in str(f)]
    bad = c.check_contract({"containment_kinds": ["Not!Slug"], "edge_kinds": [{"from": "x"}]})
    assert len(bad) == 2, bad


def test_within_uses_contract_containment_kinds(surf):
    got = {r[0] for r in _rows("SELECT name FROM within WHERE ancestor_name='Keep'")}
    assert got == {"Hall", "Fair"}  # held_at via contains: true, hosted_by via containment_kinds


def test_edges_use_declared_pairs_and_keep_route_default(surf):
    rows = _rows("SELECT name, from_name, to_name FROM edges ORDER BY name")
    assert rows == [["R1", "B", "A"], ["T1", "A", "B"]]


def test_fm_cell_cap_is_tighter_than_text_cells(surf):
    from apo_engine import sql_read

    r = sql_read.query("SELECT fm FROM notes WHERE title='Long'")
    assert len(r["rows"][0][0]) == sql_read.FM_CAP + 1 and r["rows"][0][0].endswith("…")
    assert "fm over 600" in r["cells_cut"]
    r = sql_read.query("SELECT text FROM chunks WHERE title='Long'")
    assert "cells_cut" not in r and any(len(row[0]) > sql_read.FM_CAP for row in r["rows"])
    r = sql_read.query("SELECT json_extract(fm,'$.title') FROM notes WHERE title='Long'")
    assert r["rows"] == [["Long"]] and "cells_cut" not in r


def test_fields_at_walks_milestones_backwards(surf):
    def at(date, field):
        return sorted(r[0] for r in _rows(
            f"SELECT value FROM fields_at WHERE as_of='{date}' AND path='people/Ann.md' AND field='{field}'"))

    assert at("2026-12-01", "status") == ["dead"] and at("2026-12-01", "tags") == ["x", "y"]
    assert at("2026-11-15", "status") == ["dead"] and at("2026-11-15", "tags") == ["x", "y", "z"]
    assert at("2026-11-05", "status") == ["wounded"] and at("2026-11-05", "tags") == ["x", "z"]
    assert at("2026-10-01", "status") == ["alive"] and at("2026-10-01", "tags") == ["x", "z"]
    # untouched notes show today's value
    assert _rows("SELECT value FROM fields_at WHERE as_of='2026-10-01' AND path='places/Hall.md' AND field='title'") == [["Hall"]]
    # as_of is required, as a literal
    from apo_engine import sql_read

    r = sql_read.query("SELECT * FROM fields_at")
    assert not r["ok"] and r["error"] == "bad_request"


def test_milestones_cache_skips_parsing_and_rereads_edits(surf, monkeypatch):
    import yaml

    from apo_engine.ext.history import history_sidecar as hs
    from apo_engine import sql_read

    sql_read._SIDECAR_CACHE.clear()
    calls = []
    real = yaml.load
    monkeypatch.setattr(yaml, "load", lambda s, Loader: calls.append(1) or real(s, Loader=Loader))
    assert _rows("SELECT count(*) FROM milestones WHERE title='Ann'") == [[4]]
    first = len(calls)
    assert first >= 1
    assert _rows("SELECT count(*) FROM milestones WHERE title='Ann'") == [[4]]
    assert len(calls) == first  # second query parsed nothing
    side = surf / "people/Ann.history.yaml"
    old = side.read_text(encoding="utf-8")
    try:
        side.write_text(old + '- {id: apo-4, source: apo, version: 4, date: "2026-11-25T10:00:00+00:00", '
                        'author: t, summary: "status: dead → alive"}\n', encoding="utf-8")
        st = side.stat()
        os.utime(side, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        assert _rows("SELECT count(*) FROM milestones WHERE title='Ann'") == [[5]]
        assert len(calls) == first + 1
    finally:
        side.write_text(old, encoding="utf-8")
    assert hs.SIDECAR_SUFFIX


def test_milestones_cache_is_bounded(monkeypatch):
    from apo_engine import sql_read

    monkeypatch.setattr(sql_read, "_SIDECAR_CACHE_MAX", 3)
    sql_read._SIDECAR_CACHE.clear()
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        for i in range(6):
            p = Path(d) / f"n{i}.history.yaml"
            p.write_text("milestones: []\n", encoding="utf-8")
            sql_read._sidecar_milestones(p)
    assert len(sql_read._SIDECAR_CACHE) == 3


def test_milestones_fill_counts_against_the_time_cap(surf, monkeypatch):
    """L7 (security review): the query-time sidecar fill runs inside timeout_ms, not before it."""
    import time

    from apo_engine import sql_read

    real = sql_read._sidecar_milestones
    monkeypatch.setattr(sql_read, "_sidecar_milestones", lambda p: time.sleep(0.2) or real(p))
    for sql in ("SELECT count(*) FROM milestones", "SELECT * FROM fields_at WHERE as_of='2026-11-01'"):
        r = sql_read.query(sql, timeout_ms=50)
        assert not r["ok"] and r["error"] == "timeout", r
