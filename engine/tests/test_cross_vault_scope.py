"""Replies about links and recovered notes name other vaults only when the caller may read them."""

from __future__ import annotations

import asyncio
import json
from unittest import mock

import pytest
from fastmcp import Client
from fastmcp.server.auth import AccessToken

from apo_engine import core, embeddings, vault_scope, vaults


@pytest.fixture
def three(tmp_path, monkeypatch):
    """``mine`` holds the note; ``shared`` and ``secret`` each link to it."""
    for name in ("mine", "shared", "secret"):
        (tmp_path / name).mkdir()
    (tmp_path / "mine/alice.md").write_text("# Alice\n", encoding="utf-8")
    (tmp_path / "shared/team.md").write_text("# Team\n\nLead: [[mine:alice]]\n", encoding="utf-8")
    # More links than the reply lists: hidden rows must not use up the limit either.
    (tmp_path / "secret/raid.md").write_text("# Raid\n\n" + "Target [[mine:alice]] at dawn\n" * 30, encoding="utf-8")
    cfg = tmp_path / "vaults.json"
    cfg.write_text(json.dumps({"default": "mine", "vaults": {
        n: {"root": str(tmp_path / n), "index": str(tmp_path / f"{n}.db")} for n in ("mine", "secret", "shared")}}))
    monkeypatch.setenv("APO_VAULTS", str(cfg))
    monkeypatch.setattr(embeddings, "embed", lambda texts, *a, **k: [[0.1] * 8 for _ in texts])
    vaults.invalidate_bindings_cache()
    for b in vaults.load_bindings()[1].values():
        with vaults.bind(b):
            core.index_vault(rebuild=True, verbose=False)
    yield tmp_path
    core.writer_close()
    core.reader_close(index_key="")
    vaults.invalidate_bindings_cache()


def _call(scope: list[str] | None, tool: str, args: dict) -> dict:
    from apo_engine.mcp import server

    claims = {"apo_vaults": scope, "apo_default_vault": scope[0]} if scope else {}
    token = AccessToken(token="t", client_id="c", scopes=[], claims=claims)

    async def go():
        with mock.patch.object(vault_scope, "get_access_token", return_value=token):
            async with Client(server.mcp) as c:
                return json.loads((await c.call_tool(tool, args)).content[0].text)

    out = asyncio.run(go())
    assert out["ok"], out
    return out


def _move(scope: list[str] | None) -> dict:
    return _call(scope, "move_note", {"src": "alice.md", "dst": "bob.md"})


def test_an_unscoped_caller_sees_links_from_another_vault(three):
    rows = _move(None)["links_not_rewritten"]
    assert ("secret", "raid.md") in {(r["vault"], r["path"]) for r in rows}


def test_a_scoped_caller_sees_only_vaults_it_may_read(three):
    out = _move(["mine", "shared"])
    assert [(r["vault"], r["path"]) for r in out["links_not_rewritten"]] == [("shared", "team.md")]
    assert "1 link(s) from other vaults" in out["warning"]
    assert "secret" not in json.dumps(out) and "raid" not in json.dumps(out)


def test_a_scoped_caller_learns_nothing_when_only_hidden_vaults_link(three):
    out = _move(["mine"])
    assert "links_not_rewritten" not in out
    assert "other vaults" not in json.dumps(out)


LINT = [("read_note", {"path": "links.md", "lint": True}), ("vault", {"request": {"action": "lint", "vault": "mine", "limit": 50}})]


@pytest.mark.extensions("lint")
@pytest.mark.parametrize("tool, args", LINT)
def test_lint_does_not_say_what_a_hidden_vault_holds(three, tool, args):
    note = three / "mine/links.md"
    note.write_text("# L\n\n[[raid]] [[team]] [[secret:raid]]\n", encoding="utf-8")
    # An unscoped sweep first: its cached result must not reach the scoped caller.
    full = json.dumps(_call(None, tool, args))
    assert "secret:raid.md" in full or "[[secret:raid]]" in full
    out = json.dumps(_call(["mine", "shared"], tool, args))
    assert "prefix [[shared:team]]" in out
    assert "prefix [[secret:raid]]" not in out and "raid.md" not in out

    replies = []
    for name in ("raid", "nope"):  # one exists, one does not
        note.write_text(f"# L\n\n[[{name}]] [[secret:{name}]]\n", encoding="utf-8")
        reply = _call(["mine"], tool, args)
        flaws = [json.dumps(f, sort_keys=True).replace(name, "X") for k in ("hints", "flaws") for f in reply.get(k) or []]
        assert flaws
        replies.append(flaws)
        from apo_engine.ext.lint import vault_lint

        vault_lint._lint_sweep_cache.clear()
    assert replies[0] == replies[1]


def test_a_recovery_warning_names_only_notes_the_caller_may_read(three, monkeypatch):
    from apo_engine import note_txn

    row = {"action": "rolled_back", "kept": [str(three / "secret/raid.md"), str(three / "shared/team.md")]}
    monkeypatch.setattr(note_txn, "recover", lambda: [row])
    warning = _move(["mine", "shared"])["warning"]
    assert "shared:team.md" in warning and "raid" not in warning and str(three) not in warning


def test_no_recovery_warning_when_only_hidden_notes_were_kept(three, monkeypatch):
    from apo_engine import note_txn

    monkeypatch.setattr(note_txn, "recover", lambda: [{"action": "rolled_back", "kept": [str(three / "secret/raid.md")]}])
    assert "interrupted" not in json.dumps(_move(["mine"]))
