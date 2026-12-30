"""vault(action=query|schema): read-only SQL over stable views (bake-off prototype)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "sql_bakeoff"))


@pytest.fixture(scope="module")
def _built(tmp_path_factory):
    import os

    import harness
    from apo_engine import core, embeddings, vaults

    saved_env, saved = dict(os.environ), (embeddings.embed, embeddings.query_embed)
    root = tmp_path_factory.mktemp("sqlbake")
    try:
        harness.setup(root)
        cfg = os.environ["APO_VAULTS"]
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        embeddings.embed, embeddings.query_embed = saved
        core.writer_close()
        core.reader_close()
    yield cfg
    vaults.invalidate_bindings_cache()


@pytest.fixture
def bakeoff(_built, monkeypatch):
    from apo_engine import vaults

    monkeypatch.setenv("APO_VAULTS", _built)
    vaults.invalidate_bindings_cache()
    yield _built
    vaults.invalidate_bindings_cache()


def _q(sql, **kw):
    from apo_engine import sql_read

    return sql_read.query(sql, **kw)


def test_views_and_join(bakeoff):
    r = _q(
        "SELECT DISTINCT n.title FROM notes n JOIN links l ON l.source = n.path AND l.vault = n.vault "
        "WHERE n.okf_type='Character' AND json_extract(n.fm,'$.status')='alive' "
        "AND json_extract(n.fm,'$.faction')='[[Red Hand]]' AND l.target='places/Harrow.md' ORDER BY 1"
    )
    assert r["ok"], r
    assert [x[0] for x in r["rows"]] == ["Aria", "Garrick", "Ilsa"]


def test_frontmatter_columns_props_and_link_names(bakeoff):
    r = _q("SELECT title FROM notes WHERE okf_type='character' AND status='ALIVE' "
           "AND faction='red hand' AND location='Harrow' ORDER BY 1")
    assert r["ok"], r
    assert [x[0] for x in r["rows"]] == ["Garrick", "Ilsa"]
    r = _q("SELECT n.title FROM notes n JOIN props p USING (vault, path) "
           "WHERE p.key='tags' AND p.value='spy' ORDER BY 1")
    assert [x[0] for x in r["rows"]] == ["Ilsa", "Vex"]
    r = _q("WITH RECURSIVE inside(name) AS (SELECT 'Harrow' UNION SELECT l.source_name FROM links l "
           "JOIN inside i ON l.target_name=i.name AND l.kind='part_of') SELECT name FROM inside ORDER BY 1")
    assert [x[0] for x in r["rows"]] == ["Harrow", "The Drowned Lantern", "The Gull"]
    from apo_engine import sql_read

    assert "status" in sql_read.schema()["frontmatter_columns"]


def test_milestone_changes_fts_title_and_error_hint(bakeoff):
    r = _q("SELECT title, old_value FROM milestones WHERE field='status' AND new_value='dead' ORDER BY 1")
    assert r["rows"] == [["Brother Aldo", "alive"], ["Tobin", "alive"]]
    r = _q("SELECT old_value FROM milestones WHERE title='garrick' AND field='location'")
    assert r["rows"] == [["The Drowned Lantern"]]
    r = _q("SELECT DISTINCT title FROM fts WHERE q='oil'")
    assert ["Old Nan"] in r["rows"]
    r = _q("SELECT title, from FROM notes")
    assert r["error"] == "sql_error" and "from" in r["frontmatter_columns"] and "hint" in r


def test_multi_vault_and_scope(bakeoff):
    r = _q("SELECT vault, count(*) FROM notes WHERE okf_type IN ('Rule','Character') GROUP BY vault ORDER BY 1")
    assert r["rows"] == [["campaign", 10], ["rules", 3]]
    only = _q("SELECT DISTINCT vault FROM notes", vaults=["rules"])
    assert only["rows"] == [["rules"]] and only["vaults"] == ["rules"]
    assert _q("SELECT 1", vaults=["nope"])["error"] == "unknown_vault"


def test_fts_and_milestones(bakeoff):
    r = _q("SELECT path FROM fts WHERE q='debt' ORDER BY rank")
    assert {x[0] for x in r["rows"]} == {"characters/Garrick.md", "characters/Tobin.md"}
    m = _q("SELECT path, summary FROM milestones ORDER BY path")
    assert [x[0] for x in m["rows"]] == ["characters/Brother Aldo.md", "characters/Garrick.md", "characters/Tobin.md"]
    assert _q("SELECT * FROM fts")["error"] == "bad_request"


def test_index_lag_reported(bakeoff):
    r = _q("SELECT json_extract(fm,'$.status') FROM notes WHERE title='Mira'")
    assert r["rows"] == [["alive"]]  # the index has not seen the disk edit
    assert r["index_lag"]["campaign"]["stale"] == 1
    assert "characters/Mira.md" in r["index_lag"]["campaign"]["examples"]
    assert "warning" in r


@pytest.mark.parametrize(
    "sql,err",
    [
        ("DELETE FROM notes", "read_only"),
        ("PRAGMA table_info(files)", "read_only"),
        ("SELECT * FROM v0.files", "sql_error"),
        ("SELECT * FROM sqlite_master", "not_allowed"),
        ("SELECT sql FROM sqlite_temp_master", "not_allowed"),
        ("SELECT * FROM main.notes", "sql_error"),
        ("SELECT load_extension('x')", "not_allowed"),
        ("SELECT 1; SELECT 2", "bad_request"),
        ("WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM r) SELECT count(*) FROM r", "timeout"),
        ("SELECT nope FROM notes", "sql_error"),
    ],
)
def test_guards(bakeoff, sql, err):
    r = _q(sql, timeout_ms=300)
    if err is None:
        assert r["ok"] and not any("v0" in str(c) for c in r["rows"]) or not r["ok"]
    else:
        assert r["error"] == err, r


def test_row_cap(bakeoff):
    r = _q("SELECT path FROM chunks", limit=2)
    assert r["row_count"] == 2 and "truncated" in r


def test_vault_op_routes(bakeoff):
    from apo_engine import ops_vault

    s = ops_vault.vault_op("schema")
    assert s["ok"] and "notes" in s["views"]
    q = ops_vault.vault_op("query", sql="SELECT count(*) FROM notes", vaults=["rules"])
    assert q["rows"] == [[3]]


def test_zero_rows_hint_shows_values_in_use(bakeoff):
    r = _q("SELECT title FROM notes WHERE okf_type='Character' AND status LIKE '%petrified%'")
    assert r["rows"] == [] and "status: " in r["hint"] and "alive" in r["hint"]
    assert "hint" not in _q("SELECT title FROM notes WHERE status='dead'")


def test_lag_warning_names_returned_and_missing_notes(bakeoff):
    hit = _q("SELECT path FROM notes WHERE title='Mira'")
    assert "behind the disk for characters/Mira.md: their values in these rows may be wrong" in hit["warning"]
    # A filter on index values can leave out a lagging note that now matches on disk.
    for sql in ("SELECT path FROM notes WHERE okf_type='Character' AND status='dead'",
                "SELECT path FROM notes WHERE status='petrified'"):
        assert "characters/Mira.md, not in these rows" in _q(sql)["warning"]
    # ...but not when the query filters only on fields that did not change there.
    assert "warning" not in _q("SELECT path FROM notes WHERE title='Aria'")
    assert "warning" not in _q("SELECT path, status FROM notes WHERE title LIKE 'Ar%'")
    assert _q("SELECT path FROM notes WHERE title='Aria'")["index_lag"]["campaign"]["stale"] == 1


def test_lag_warning_on_aggregates(bakeoff):
    # A count names no note, so it can't show the lag is irrelevant: warn (regression from a2680c3).
    r = _q("SELECT count(*) FROM notes WHERE okf_type='Character' AND status='dead'")
    assert r["rows"] and not any(isinstance(c, str) for c in r["rows"][0])
    assert "characters/Mira.md" in r["warning"]
    # Mira's status changed on disk, not her type: a count by type is unaffected.
    assert "warning" not in _q("SELECT count(*) FROM notes WHERE okf_type='Character'")


def test_milestones_parse_with_libyaml(bakeoff, monkeypatch):
    import yaml

    from apo_engine import content, sql_read
    from apo_engine.ext.history import history_sidecar as hs

    sql_read._SIDECAR_CACHE.clear()  # parsed sidecars are cached across queries
    calls = []
    real = yaml.load
    monkeypatch.setattr(yaml, "load", lambda s, Loader: calls.append(Loader) or real(s, Loader=Loader))
    assert _q("SELECT count(*) FROM milestones")["ok"]
    assert calls and set(calls) <= {hs._Loader, content._FrontmatterLoader}  # libyaml both (the second reads lagging notes)
    assert all(issubclass(c, hs._Loader) for c in calls)


@pytest.fixture(scope="module")
def _family(tmp_path_factory):
    import os

    import harness
    from apo_engine import core, embeddings, vaults

    saved_env, saved = dict(os.environ), (embeddings.embed, embeddings.query_embed)
    root = tmp_path_factory.mktemp("sqlfamily")
    try:
        harness.setup(root, "family")
        cfg = os.environ["APO_VAULTS"]
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        embeddings.embed, embeddings.query_embed = saved
        core.writer_close()
        core.reader_close()
    yield cfg
    vaults.invalidate_bindings_cache()


def test_zero_rows_hint_names_the_view_it_read(_family, monkeypatch):
    """f_snow_cause: a milestones.cause miss must not say the value is 'in use' there."""
    from apo_engine import vaults

    monkeypatch.setenv("APO_VAULTS", _family)
    vaults.invalidate_bindings_cache()
    r = _q("SELECT path FROM milestones WHERE cause = 'Snow Day 2026-12-10'")
    assert r["rows"] == [] and "notes.cause: " in r["hint"] and "Snow Day 2026-12-10" in r["hint"], r
    assert "milestones.field: " in _q("SELECT path FROM milestones WHERE field = 'nope'")["hint"]
    assert _q("SELECT path FROM notes WHERE cause = 'Snow Day 2026-12-10'")["rows"]  # where the hint points


def test_blobs_and_oversized_values_refuse_cleanly(bakeoff):
    r = _q("SELECT randomblob(16) AS b")
    assert r["ok"] and r["rows"] == [["<blob 16 bytes>"]], r
    big = _q("SELECT length(randomblob(1000000000))")
    assert big["ok"] is False and big["error"] == "sql_error" and "too big" in big["message"], big


def test_containment_hint_on_hand_joined_location(_family, monkeypatch):
    """f_maple: location IN (...) sees one hop; the reply points at within."""
    from apo_engine import vaults

    monkeypatch.setenv("APO_VAULTS", _family)
    vaults.invalidate_bindings_cache()
    r = _q("SELECT title FROM notes WHERE location IN ('Home', 'Birch Elementary')")
    assert r["rows"] and "within" in r.get("hint", ""), r
    assert "hint" not in _q("SELECT name FROM within WHERE ancestor_name = 'Maple Street'")
    assert "hint" not in _q("SELECT title FROM notes WHERE role = 'child'")


def test_lag_filter_check():
    from apo_engine.sql_read import _may_filter_out as f
    assert f("SELECT path FROM notes WHERE status='dead'", {"status"})
    assert not f("SELECT path, status FROM notes WHERE title='Aria'", {"status"})  # select list only
    assert f("SELECT status, count(*) FROM notes GROUP BY status", {"status"})
    assert f("SELECT path FROM notes WHERE title='x'", None)  # unindexed or deleted: unknown
    assert f("SELECT path FROM fts WHERE q='debt'", {"body"}) and not f("SELECT path FROM notes", {"body"})
