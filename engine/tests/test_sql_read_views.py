"""query views over the hard campaign fixture: types, link_fields, within, edges, list milestones."""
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
    root = tmp_path_factory.mktemp("sqlhard")
    try:
        harness.setup(root, suite="hard")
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
def hard(_built, monkeypatch):
    from apo_engine import vaults

    monkeypatch.setenv("APO_VAULTS", _built)
    vaults.invalidate_bindings_cache()
    yield _built
    vaults.invalidate_bindings_cache()


def _rows(sql):
    from apo_engine import sql_read

    r = sql_read.query(sql, vaults=["campaign"])
    assert r["ok"], r
    return r["rows"]


def test_types_flags_unregistered_and_carries_profiles(hard):
    assert _rows("SELECT okf_type, notes FROM types WHERE registered=0") == [["Construct", 1]]
    assert _rows("SELECT class, history_fields FROM types WHERE okf_type='item'") == [
        ["living", '["enchanted", "conditions"]']]
    assert ["location", "located_at"] in _rows("SELECT key, kind FROM link_fields")


def test_within_is_transitive_and_follows_moves(hard):
    names = {r[0] for r in _rows(
        "SELECT w.name FROM within w JOIN notes n USING (vault, path) "
        "WHERE w.ancestor_name='Harrow' AND n.okf_type='Character'")}
    assert {"Aria", "Old Nan", "Pell", "Garrick", "Ilsa"} <= names
    assert not names & {"Sefa", "Captain Rook"}  # The Gull moved to Saltmarsh Coast
    assert _rows("SELECT max(depth) FROM within WHERE name='Pell' AND ancestor_name='Duchy of Vel'") == [[4]]


def test_edges_support_a_recursive_shortest_path(hard):
    rows = _rows(
        "WITH RECURSIVE r(at, h, via) AS (SELECT 'Harrow', 0, 'Harrow' UNION ALL "
        "SELECT e.to_name, r.h + n.hours, r.via || '>' || e.to_name FROM r JOIN edges e ON e.from_name = r.at "
        "JOIN notes n USING (vault, path) WHERE n.status = 'open' AND n.conditions IS NULL "
        "AND instr(r.via, e.to_name) = 0) SELECT h, via FROM r WHERE at = 'Greyspire Tower' ORDER BY h LIMIT 1")
    assert rows == [[8, "Harrow>Saltmarsh Coast>Greyspire Tower"]]


def test_list_field_milestones_become_rows(hard):
    assert _rows("SELECT title, old_value, change FROM milestones WHERE field='fooled'") == [
        ["Doppelganger", "Garrick", "removed"]]
    assert _rows("SELECT count(DISTINCT path) FROM milestones WHERE field='conditions' "
                 "AND new_value='The Petrification' AND change='added'") == [[20]]
    assert _rows("SELECT old_value, new_value, change FROM milestones WHERE title='The Gull'") == [
        ["Harrow", "Saltmarsh Coast", "set"]]


def test_changes_parser_edge_cases():
    from apo_engine.sql_read import _changes

    assert _changes("conditions: +[[A B]] −[[C]]") == [
        ("conditions", None, "A B", "added"), ("conditions", "C", None, "removed")]
    assert _changes('text changed in "Summary"') == [(None, None, None, None)]
    assert _changes("status: alive → stone; tags: +spy") == [
        ("status", "alive", "stone", "set"), ("tags", None, "spy", "added")]
