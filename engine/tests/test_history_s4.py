"""History plan S4a-S4c (release D15-D17): caller identity, history_every, milestone cause.

Temp vault, fake embedder; no network. The MCP layer is exercised through a
stand-in FastMCP server with the real CallerIdentityMiddleware and a patched
access token, like test_vault_scope.
"""

from __future__ import annotations

import asyncio
import json
import textwrap
from pathlib import Path
from unittest import mock

import pytest
import yaml
from fastmcp import Client, FastMCP
from fastmcp.server.auth import AccessToken

from apo_engine import caller_middleware, ops, ops_edit, sql_read
from apo_engine.ext.history import history_sidecar as hs, history_stamp
from apo_engine.caller_middleware import CallerIdentityMiddleware, caller_from_token
from apo_engine.ext.history.history_stamp import cause_gate, stamp_context
from apo_engine.ext.auth.mcp_auth import AuthConfigError, load_persona_config
from apo_engine.ext.okf.contract import check_contract

from test_history_stamp import REF, vault  # noqa: F401 - fixture

CONTRACT = textwrap.dedent(
    """\
    okf_version: "0.2"
    type_field: okf_type
    default_enforcement: soft
    default_okf_type: Note
    type_profiles:
      Reference: { class: living }
      Character:
        class: living
        history_every: [location]
      Project:
        class: living
        history_fields: [status]
      Thread: { class: record }
      Event: { class: record }
    """
)

CHAR = textwrap.dedent(
    """\
    ---
    okf_type: Character
    location: A
    mood: calm
    ---
    # Vex

    ## Notes

    - first
    """
)

EVENT = "---\nokf_type: Event\n---\n# The raid\n\nThe docks burned.\n"


@pytest.fixture
def v(vault):  # noqa: F811 - wraps the shared fixture
    (vault / "system/contracts/okf-contract.yaml").write_text(CONTRACT, encoding="utf-8")
    from apo_engine.ext import okf

    okf.clear_contract_cache()
    (vault / "chars").mkdir()
    (vault / "chars/vex.md").write_text(CHAR, encoding="utf-8")
    (vault / "chars/aria.md").write_text(CHAR.replace("Vex", "Aria"), encoding="utf-8")
    (vault / "events").mkdir()
    (vault / "events/raid.md").write_text(EVENT, encoding="utf-8")
    return vault


def _ms(root: Path, rel: str) -> list[dict]:
    p = root / hs.sidecar_for(rel)
    return yaml.safe_load(p.read_text(encoding="utf-8"))["milestones"] if p.exists() else []


def _set(rel: str, **fields):
    out = ops.patch_note(rel, [{"op": "set_field", "field": k, "value": val} for k, val in fields.items()])
    assert out["ok"], out
    return out


# --- S4a: caller identity ------------------------------------------------------- #

def test_two_callers_one_note_same_day_get_two_milestones(v):
    with stamp_context(caller="ledger-bot"):
        _set("resources/billing.md", owner="Blake")
    with stamp_context(caller="gm:gm@example.com"):
        _set("resources/billing.md", owner="Casey")
    ms = _ms(v, "resources/billing.md")
    assert [(m["author"], m["summary"]) for m in ms] == [
        ("ledger-bot", "owner: Avery → Blake"), ("gm:gm@example.com", "owner: Blake → Casey")]


def test_no_caller_falls_back_to_the_surface(v, monkeypatch):
    _set("resources/billing.md", owner="Blake")
    monkeypatch.setenv("APO_SURFACE", "cli")
    _set("resources/billing.md", owner="Casey")
    assert [m["author"] for m in _ms(v, "resources/billing.md")] == ["mcp", "cli"]
    monkeypatch.delenv("APO_SURFACE")
    assert history_stamp.author() == "apo"


def test_caller_from_token():
    assert caller_from_token(None) is None
    assert caller_from_token(AccessToken(token="t", client_id="ledger", scopes=[], claims={})) == "ledger"
    persona = {"persona": "gm", "email": "GM@Example.com", "sub": "1"}
    assert caller_from_token(AccessToken(token="t", client_id="x", scopes=[], claims=persona)) == "gm:gm@example.com"
    aliased = {**persona, "apo_history_name": "Game Master"}
    assert caller_from_token(AccessToken(token="t", client_id="x", scopes=[], claims=aliased)) == "Game Master"


def test_persona_history_name_loads_and_validates(tmp_path):
    cfg = {"base_url": "https://mcp.example.com", "personas": [
        {"name": "gm", "client_id": "c1", "allowed_emails": ["gm@example.com"], "history_name": " Game Master "},
        {"name": "pl", "client_id": "c2", "allowed_emails": ["pl@example.com"]}]}
    p = tmp_path / "mcp-auth.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    a, b = load_persona_config(p).personas
    assert (a.history_name, b.history_name) == ("Game Master", None)
    cfg["personas"][1]["history_name"] = ["x"]
    p.write_text(json.dumps(cfg), encoding="utf-8")
    with pytest.raises(AuthConfigError, match="history_name"):
        load_persona_config(p)


def _server() -> FastMCP:
    m = FastMCP("caller-test")

    @m.tool
    async def who(delay: float = 0.0) -> dict:
        await asyncio.sleep(delay)
        return {"author": await asyncio.to_thread(history_stamp.author)}

    m.add_middleware(CallerIdentityMiddleware())
    return m


def test_middleware_binds_the_token_caller_and_resets(monkeypatch):
    monkeypatch.setenv("APO_SURFACE", "mcp")
    tok = AccessToken(token="t", client_id="ledger", scopes=[], claims={})

    async def go(token):
        with mock.patch.object(caller_middleware, "get_access_token", return_value=token):
            async with Client(_server()) as c:
                r = await c.call_tool("who", {})
                return r.data if r.data is not None else json.loads(r.content[0].text)

    assert asyncio.run(go(tok))["author"] == "ledger"
    assert asyncio.run(go(None))["author"] == "mcp"  # stdio / loopback: no token
    assert history_stamp.author() == "mcp"


def test_caller_does_not_leak_between_concurrent_requests(monkeypatch):
    monkeypatch.setenv("APO_SURFACE", "mcp")
    toks = [AccessToken(token=n, client_id=n, scopes=[], claims={}) for n in ("alice", "bob")]
    mw = CallerIdentityMiddleware()

    async def call(delay):
        async def nxt(_ctx):
            await asyncio.sleep(delay)  # interleave: alice finishes after bob started
            return await asyncio.to_thread(history_stamp.author)
        return await mw.on_call_tool(mock.Mock(), nxt)

    async def go():
        with mock.patch.object(caller_middleware, "get_access_token", side_effect=toks):
            out = await asyncio.gather(call(0.05), call(0.0))
        return out, history_stamp.author()

    (a, b), after = asyncio.run(go())
    assert (a, b, after) == ("alice", "bob", "mcp")


# --- S4b: history_every ---------------------------------------------------------- #

def test_history_every_keeps_each_value(v):
    for loc in ("B", "C", "D"):
        _set("chars/vex.md", location=loc)
    ms = _ms(v, "chars/vex.md")
    assert [m["summary"] for m in ms] == ["location: A → B", "location: B → C", "location: C → D"]
    assert [m["version"] for m in ms] == [1, 2, 3]


def test_unlisted_field_still_coalesces(v):
    _set("chars/vex.md", mood="angry")
    _set("chars/vex.md", mood="sad")
    (m,) = _ms(v, "chars/vex.md")
    assert m["summary"] == "mood: calm → sad"


def test_mixed_write_rides_along_then_unlisted_coalesces(v):
    _set("chars/vex.md", mood="angry")
    _set("chars/vex.md", location="B", mood="sad")
    _set("chars/vex.md", mood="glad")
    ms = _ms(v, "chars/vex.md")
    assert [m["summary"] for m in ms] == ["mood: calm → angry", "location: A → B; mood: angry → glad"]


def test_history_every_contract_lint():
    data = {"type_profiles": {
        "A": {"class": "living", "history_every": "location"},
        "B": {"class": "record", "history_every": ["x"]},
        "C": {"class": "living", "history_fields": ["status"], "history_every": ["status", "location"]},
        "D": {"class": "living", "history_fields": ["status"], "history_every": ["status"]},
    }}
    got = {(f["code"], f["field"]) for f in check_contract(data)}
    assert ("contract.invalid_shape", "type_profiles.A.history_every") in got
    assert ("contract.invalid_value", "type_profiles.B.history_every") in got
    assert ("contract.invalid_value", "type_profiles.C.history_every") in got
    assert not any(f.endswith("D.history_every") for _, f in got)
    assert check_contract(yaml.safe_load(CONTRACT)) == []


# --- S4c: cause ------------------------------------------------------------------ #

def _etag(rel: str) -> str:
    return ops_edit.slim(ops.read_note(rel))["etag"]


def _edit_with_cause(rel: str, cause: str | None, **patch):
    norm, bad = cause_gate(cause, rel)
    if bad:
        return bad
    with stamp_context(cause=norm):
        out = ops_edit.edit_note(rel, if_match=_etag(rel), frontmatter_patch=patch)
    assert out["ok"], out
    return out


def test_same_day_edits_with_and_without_cause_stay_apart(v):
    _edit_with_cause("chars/vex.md", None, mood="angry")
    _edit_with_cause("chars/vex.md", "events/raid", mood="sad")
    _edit_with_cause("chars/vex.md", "[[events/raid]]", mood="glad")
    _edit_with_cause("chars/vex.md", None, mood="calm")
    ms = _ms(v, "chars/vex.md")
    assert [(m.get("cause"), m["summary"]) for m in ms] == [
        (None, "mood: calm → angry"), ("events/raid.md", "mood: angry → glad"), (None, "mood: glad → calm")]


def test_two_notes_one_cause_both_carry_it_and_query_finds_them(v):
    for rel in ("chars/vex.md", "chars/aria.md"):
        _edit_with_cause(rel, "events/raid.md", mood="scared")
    assert [m["cause"] for m in _ms(v, "chars/vex.md")] == ["events/raid.md"]
    assert [m["cause"] for m in _ms(v, "chars/aria.md")] == ["events/raid.md"]
    from apo_engine import core

    core.index_vault(verbose=False)
    r = sql_read.query("SELECT DISTINCT path FROM milestones WHERE cause='events/raid.md' ORDER BY path")
    assert r["ok"], r
    assert [row[0] for row in r["rows"]] == ["chars/aria.md", "chars/vex.md"]


@pytest.mark.parametrize("cause, needle", [
    ("events/nope.md", "leave cause out"),
    ("Raid hit the camp", "not a description of the change"),
    ("the raid (events/raid.md)", "did you mean 'events/raid.md'"),
    ("billing per resources/billing.md", "leave cause out"),
    ("resources/billing.md", "living note"),
    ("../outside.md", "outside the vault"),
    ("chars/vex.history.yaml", "sidecar"),
])
def test_bad_cause_is_refused_before_the_write(v, cause, needle):
    before = (v / "chars/vex.md").read_bytes()
    out = _edit_with_cause("chars/vex.md", cause, mood="x")
    assert out["ok"] is False and out["error"] == "bad_cause" and needle in out["message"]
    assert (v / "chars/vex.md").read_bytes() == before
    assert not (v / hs.sidecar_for("chars/vex.md")).exists()


def test_cause_rides_into_moves_link_rewrites(v):
    (v / "chars/vex.md").write_text(CHAR.replace("- first", "- see [[resources/billing]]"), encoding="utf-8")
    norm, bad = cause_gate("events/raid.md", "resources/billing.md")
    assert bad is None
    with stamp_context(cause=norm):
        assert ops.move_note("resources/billing.md", "resources/billing-svc.md")["ok"]
    assert [m.get("cause") for m in _ms(v, "chars/vex.md")] == ["events/raid.md"]


def test_v01_sidecar_is_read_and_upgraded_on_the_next_stamp(v):
    old = ('history_version: "0.1"\ndocument: "chars/vex.md"\nmilestones:\n  - id: "apo-1"\n    source: "apo"\n'
           '    version: 1\n    date: "2026-01-01T10:00:00+00:00"\n    author: "cli"\n    reviewer: ""\n'
           '    summary: "mood: x → calm"\n    git_anchor: null\n')
    side = v / hs.sidecar_for("chars/vex.md")
    side.write_text(old, encoding="utf-8")
    assert hs.check_sidecar(old, rel="chars/vex.history.yaml", vault_root=v) == []
    assert len(ops.history(path="chars/vex.md")["milestones"]) == 1
    _edit_with_cause("chars/vex.md", "events/raid.md", mood="sad")
    text = side.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    assert data["history_version"] == "0.2"
    assert [m["version"] for m in data["milestones"]] == [1, 2]
    assert data["milestones"][1]["cause"] == "events/raid.md"
    assert "as_of" not in data["milestones"][1]  # reserved, never written in 1.0
    assert hs.check_sidecar(text, rel="chars/vex.history.yaml", vault_root=v) == []


def test_stamp_cause_key_unit():
    doc = hs.empty("a.md")
    doc, w1 = hs.stamp(doc, author="a", parts=["x: 1 → 2"])
    doc, w2 = hs.stamp(doc, author="a", parts=["x: 2 → 3"], cause="e.md")
    doc, w3 = hs.stamp(doc, author="a", parts=["y: 1 → 2"], cause="e.md")
    doc, w4 = hs.stamp(doc, author="a", parts=["y: 2 → 3"], cause="e.md", every=True)
    assert (w1, w2, w3, w4) == ("appended", "appended", "coalesced", "appended")


def test_cause_accepts_a_unique_title(tmp_path):
    import pytest

    from apo_engine.ext.history.history_stamp import CauseError, resolve_cause

    (tmp_path / "events").mkdir()
    (tmp_path / "events" / "Snow Day.md").write_text("---\nokf_type: Event\n---\n")
    assert resolve_cause(tmp_path, "[[Snow Day]]") == "events/Snow Day.md"
    assert resolve_cause(tmp_path, "snow day") == "events/Snow Day.md"
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "Snow Day.md").write_text("x")
    with pytest.raises(CauseError, match="matches 2 notes"):  # two notes share the title: no guess
        resolve_cause(tmp_path, "Snow Day")
    assert resolve_cause(tmp_path, "old/Snow Day") == "old/Snow Day.md"
    (tmp_path / ".trash").mkdir()
    (tmp_path / ".trash" / "Gone.md").write_text("x")
    with pytest.raises(CauseError):  # hidden folders are never searched
        resolve_cause(tmp_path, "Gone")
    (tmp_path / ".env").write_text("SECRET=1")
    (tmp_path / "Leak.md").symlink_to(tmp_path / ".env")
    with pytest.raises(CauseError):  # a title that is a symlink is checked as the file it points to
        resolve_cause(tmp_path, "Leak")


def test_cause_refuses_hidden_paths(tmp_path):
    from apo_engine.ext.history.history_stamp import CauseError, resolve_cause

    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("x")
    import pytest

    with pytest.raises(CauseError):
        resolve_cause(tmp_path, ".git/config")


def test_cause_may_name_a_record_in_another_vault(v, tmp_path, monkeypatch):
    from apo_engine import vaults

    default, bindings = vaults.load_bindings()
    here = bindings[default]
    inbox = tmp_path / "inbox"
    (inbox / "requests").mkdir(parents=True)
    (inbox / "requests/2026-12-15 cleats.md").write_text("---\ntitle: cleats\n---\nJo asks.\n", encoding="utf-8")
    extra = vaults.VaultBinding(name="inbox", root=inbox, index=tmp_path / "inbox.db", collection="inbox")
    monkeypatch.setattr(vaults, "load_bindings", lambda *a, **k: (default, {default: here, "inbox": extra}))

    assert cause_gate("inbox:requests/2026-12-15 cleats.md", "chars/vex.md") == (
        "inbox:requests/2026-12-15 cleats.md", None)
    assert cause_gate("[[inbox:requests/2026-12-15 cleats]]", "chars/vex.md")[0] == (
        "inbox:requests/2026-12-15 cleats.md")
    _, bad = cause_gate("Jo's request inbox:requests/2026-12-15 cleats.md", "chars/vex.md")
    assert bad["error"] == "bad_cause" and "Did you mean 'inbox:requests/2026-12-15 cleats.md'" in bad["message"]
    assert cause_gate(f"{default}:events/raid.md", "chars/vex.md") == ("events/raid.md", None)  # this vault, prefixed
    _, bad = cause_gate("inbox:requests/nope.md", "chars/vex.md")
    assert bad["error"] == "bad_cause" and "leave cause out" in bad["message"]
    assert (v / "chars/vex.md").read_text(encoding="utf-8") == CHAR  # nothing written
