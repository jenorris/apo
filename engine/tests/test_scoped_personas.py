"""S4d security tests: scoped personas and read-only vault scopes (release D18).

Runs the real MCP server over the three-vault family fixture (``family``,
``private``, ``inbox``; benchmarks/sql_bakeoff/fixture_family.py). Each caller's
claims come from the real verifiers: a tokens-file entry through
``StaticBearerTokenVerifier`` and an ``mcp-auth.json`` persona through
``PersonaGoogleTokenVerifier`` (locally minted RS256 ID token, mocked JWKS, no
network). Most cases run once per source, so token and persona are held to the
same outcomes.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from unittest import mock

import pytest
from fastmcp import Client
from fastmcp.server.auth import AccessToken
from fastmcp.server.auth.providers.jwt import RSAKeyPair

from apo_engine import sql_read, vault_scope
from apo_engine.ext.auth import token_admin
from apo_engine.ext.auth.mcp_auth import (
    AuthConfigError,
    PersonaGoogleTokenVerifier,
    StaticBearerTokenVerifier,
    load_persona_config,
    load_token_scopes,
)

from test_mcp_auth_google import KID, _jwks_document, _mock_http_client

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks" / "sql_bakeoff"))

# Words only in private note bodies and frontmatter (never in paths or the test queries).
SECRET_WORDS = ("Anaphylaxis", "albuterol", "wheezing", "Pediatrician", "daycare bag")
BEA = "allergies/Bea peanuts.md"
CLIENT_ID = "fam-client.apps.googleusercontent.com"
EMAIL = "kid@example.com"
ONE = {"vaults": ["family"]}
RO = {"vaults": ["family", "inbox"], "read_only_vaults": ["family"]}
ALL_RO = {"vaults": ["family"], "read_only_vaults": ["family"]}


# ---------------------------------------------------------------- claims from the real verifiers


def _token_claims(tmp: Path, scope: dict) -> dict:
    p = tmp / "tokens.json"
    p.write_text(json.dumps({"clients": {"fam": {"sha256": hashlib.sha256(b"tok").hexdigest(), **scope}}}))
    access = asyncio.run(StaticBearerTokenVerifier.from_file(p).verify_token("tok"))
    assert access is not None
    return access.claims


def _persona_claims(tmp: Path, scope: dict, extra_jwt_claims: dict | None = None) -> dict:
    cfg = tmp / "mcp-auth.json"
    cfg.write_text(json.dumps({"base_url": "https://apo.example", "personas": [
        {"name": "kid", "client_id": CLIENT_ID, "allowed_emails": [EMAIL], **scope}]}))
    settings = load_persona_config(cfg)
    keys = RSAKeyPair.generate()
    verifier = PersonaGoogleTokenVerifier(
        personas=settings.personas, issuer=settings.issuer, jwks_uri="https://mock.invalid/certs",
        http_client=_mock_http_client(_jwks_document(keys.public_key, KID)),
    )
    jwt = keys.create_token(
        subject="sub-1", issuer="https://accounts.google.com", audience=CLIENT_ID, kid=KID,
        additional_claims={"email": EMAIL, "email_verified": True, **(extra_jwt_claims or {})},
    )
    access = asyncio.run(verifier.verify_token(jwt))
    assert access is not None
    return access.claims


@pytest.fixture(params=["token", "persona"])
def claims_for(request, tmp_path):
    make = _token_claims if request.param == "token" else _persona_claims
    return lambda scope: make(tmp_path, scope)


# ---------------------------------------------------------------- the real server over the family fixture


@pytest.fixture(scope="module")
def _family(tmp_path_factory):
    import os

    import harness
    from apo_engine import core, embeddings, vaults

    saved_env, saved = dict(os.environ), (embeddings.embed, embeddings.query_embed)
    root = tmp_path_factory.mktemp("scoped-family")
    try:
        mod = harness.setup(root, suite="family")
        cfg = os.environ["APO_VAULTS"]
    finally:
        os.environ.clear()
        os.environ.update(saved_env)
        embeddings.embed, embeddings.query_embed = saved
        core.writer_close()
        core.reader_close()
    yield root, cfg, mod
    vaults.invalidate_bindings_cache()


@pytest.fixture
def fam(_family, monkeypatch):
    from apo_engine import embeddings, vaults
    import harness

    root, cfg, mod = _family
    monkeypatch.setenv("APO_VAULTS", cfg)
    monkeypatch.setenv("APO_EMBED_BACKEND", "none")
    monkeypatch.setattr(embeddings, "embed", harness.fake_embed)
    monkeypatch.setattr(embeddings, "query_embed", lambda q: harness.fake_embed([q])[0])
    vaults.invalidate_bindings_cache()
    yield root, mod
    vaults.invalidate_bindings_cache()


def _session(mod, claims, fn):
    token = AccessToken(token="t", client_id="fam", scopes=[], claims=claims) if claims is not None else None

    async def go():
        with mock.patch.object(vault_scope, "get_access_token", return_value=token):
            async with Client(mod.mcp) as c:
                return await fn(c)
    return asyncio.run(go())


def _call(mod, claims, tool, args) -> tuple[bool, str]:
    async def fn(c):
        try:
            r = await c.call_tool(tool, args, raise_on_error=False)
        except Exception as e:  # noqa: BLE001 - pydantic/transport errors count as refusals
            return True, str(e)
        return bool(r.is_error), "\n".join(getattr(x, "text", "") for x in r.content)
    return _session(mod, claims, fn)


def _read_resource(mod, claims, uri) -> tuple[bool, str]:
    async def fn(c):
        try:
            res = await c.read_resource(uri)
        except Exception as e:  # noqa: BLE001
            return True, str(e)
        return False, "\n".join(getattr(x, "text", "") or "" for x in res)
    return _session(mod, claims, fn)


def _tools(mod, claims) -> set[str]:
    async def fn(c):
        return {t.name for t in await c.list_tools()}
    return _session(mod, claims, fn)


def _snapshot(root: Path, vault: str) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha1(p.read_bytes()).hexdigest()
            for p in (root / vault).rglob("*") if p.is_file()}


def _no_secret(text: str) -> None:
    leaked = [w for w in SECRET_WORDS if w.lower() in text.lower()]
    assert not leaked, f"private vault content leaked ({leaked}): {text[:400]}"


# ---------------------------------------------------------------- 1. a one-vault scope cannot read another


REFUSED_READS = [
    ("read_note", {"path": BEA, "vault": "private"}),
    ("read_note", {"path": "private:" + BEA}),
    ("read_note", {"path": "  private:" + BEA}),
    ("read_note", {"path": BEA, "vault": "inbox"}),
    ("search_notes", {"query": "EpiPen", "vault": "private"}),
    ("search_notes", {"query": "EpiPen", "vaults": ["family", "private"]}),
    ("search_notes", {"query": "EpiPen", "vaults": ["private"]}),
    ("search_notes", {"query": "EpiPen", "folder": "private:allergies"}),
    ("search_notes", {"query": "EpiPen", "folders": ["family:people", "private:allergies"]}),
    ("query", {"sql": "SELECT path, title FROM notes", "vaults": ["private"]}),
    ("query", {"sql": "SELECT path, title FROM notes", "vaults": ["family", "private"]}),
    ("vault", {"request": {"action": "describe", "vault": "private"}}),
    ("vault", {"request": {"action": "project", "vaults": ["private"]}}),
    ("vault", {"request": {"action": "lint", "vault": "private"}}),
    ("vault", {"request": {"action": "export", "vault": "private"}}),
    ("apo_admin", {"action": "list"}),
    # git tip reads resolve from the repo top level, which may hold other vaults.
    ("read_note", {"path": "people/Riley.md", "ref": "HEAD"}),
    ("read_note", {"path": "private/" + BEA, "ref": "HEAD", "vault": "family"}),
    ("search_notes", {"query": "EpiPen", "ref": "HEAD"}),
]


@pytest.mark.parametrize("tool,args", REFUSED_READS, ids=[f"{t}-{i}" for i, (t, _) in enumerate(REFUSED_READS)])
def test_one_vault_scope_refuses_other_vaults(fam, claims_for, tool, args):
    _, mod = fam
    err, text = _call(mod, claims_for(ONE), tool, args)
    assert err, text
    assert "vault_out_of_scope" in text, text
    _no_secret(text)


DEFAULTED_READS = [
    ("read_note", {"path": BEA}),
    ("read_note", {"path": "../private/" + BEA}),
    ("read_note", {"path": "family/../private/" + BEA}),
    ("search_notes", {"query": "EpiPen kitchen drawer anaphylaxis"}),
    ("search_notes", {"query": "EpiPen", "vaults": []}),
    ("search_notes", {"query": "EpiPen", "vaults": ["  "]}),
    ("query", {"sql": "SELECT path, title, fm FROM notes WHERE vault = 'private'"}),
    ("query", {"sql": "SELECT path, text FROM fts WHERE q = 'EpiPen'", "vaults": []}),
    ("query", {"sql": "SELECT * FROM milestones"}),
    ("vault", {"request": {"action": "project"}}),
    ("vault", {"request": {"action": "list"}}),
    ("vault", {"request": {"action": "describe"}}),
]


@pytest.mark.parametrize("tool,args", DEFAULTED_READS, ids=[f"{t}-{i}" for i, (t, _) in enumerate(DEFAULTED_READS)])
def test_unnamed_reads_stay_in_scope_and_leak_nothing(fam, claims_for, tool, args):
    _, mod = fam
    _, text = _call(mod, claims_for(ONE), tool, args)
    _no_secret(text)
    assert '"private"' not in text, text[:400]


def test_git_tip_reads_cross_vault_roots_that_share_a_repo(tmp_path):
    """Why scoped clients lose ref=: a git read at a subdirectory vault root resolves
    paths from the repository top, so it reaches a sibling vault's files. If git_catalog
    becomes vault-relative this test fails; VaultScopeMiddleware can then allow ref= again."""
    import subprocess

    from apo_engine.ext.git import git_catalog

    (tmp_path / "family").mkdir()
    (tmp_path / "private").mkdir()
    (tmp_path / "family" / "a.md").write_text("# A\n")
    (tmp_path / "private" / "b.md").write_text("# B\nAnaphylaxis\n")
    git = ["git", "-C", str(tmp_path), "-c", "user.email=t@example.com", "-c", "user.name=t"]
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-qm", "init"], check=True)
    family = tmp_path / "family"
    commit = git_catalog.resolve_tree(family, "HEAD").commit_oid
    assert "Anaphylaxis" in git_catalog.read_blob(family, commit, "private/b.md")


def test_unscoped_baseline_does_see_private(fam):
    """Sanity: the same calls unscoped do reach private, so the refusals above mean something."""
    _, mod = fam
    err, text = _call(mod, None, "read_note", {"path": BEA, "vault": "private"})
    assert not err and "Anaphylaxis" in text
    err, text = _call(mod, None, "query", {"sql": "SELECT title FROM notes WHERE vault='private'"})
    assert not err and "Bea" in text


def test_chunk_hash_from_another_vault_does_not_resolve(fam, claims_for):
    _, mod = fam
    _, hits = _call(mod, None, "search_notes", {"query": "EpiPen kitchen drawer", "vault": "private"})
    hashes = [h["chunk_hash"] for h in json.loads(hits).get("results", []) if h.get("chunk_hash")]
    assert hashes, hits[:400]
    for h in hashes[:3]:
        _, text = _call(mod, claims_for(ONE), "read_note", {"chunk_hash": h})
        _no_secret(text)


def test_query_attaches_only_in_scope_indexes(fam, claims_for, monkeypatch):
    _, mod = fam
    attached: list[list[str]] = []
    real_open = sql_read._open

    def spy(bindings):
        attached.append(list(bindings))
        return real_open(bindings)

    monkeypatch.setattr(sql_read, "_open", spy)
    claims = claims_for(ONE)
    for args in ({"sql": "SELECT count(*) FROM notes"},
                 {"sql": "SELECT count(*) FROM notes", "vaults": []},
                 {"sql": "SELECT count(*) FROM notes", "vaults": ["family"]},
                 {"sql": "SELECT count(*) FROM notes", "vaults": ["private"]},
                 {"sql": "SELECT count(*) FROM notes", "vaults": ["family", "private", "inbox"]}):
        _call(mod, claims, "query", args)
    assert attached, "no query reached sql_read"
    assert all(a == ["family"] for a in attached), attached
    # Two-vault scope: both in-scope vaults, never private.
    attached.clear()
    _call(mod, claims_for(RO), "query", {"sql": "SELECT count(*) FROM notes"})
    # (tools/list may open the same in-scope indexes for the scoped query description.)
    assert attached and all(a == ["family", "inbox"] for a in attached), attached
    # And the reply names exactly what was attached.
    _, text = _call(mod, claims, "query", {"sql": "SELECT count(*) FROM notes"})
    assert json.loads(text)["vaults"] == ["family"]


def test_resources_are_scoped(fam, claims_for):
    _, mod = fam
    claims = claims_for(ONE)
    err, text = _read_resource(mod, claims, f"note://private/{BEA}")
    assert err and "vault_out_of_scope" in text, text
    _no_secret(text)
    err, text = _read_resource(mod, claims, "apo://vaults")
    assert not err
    assert list(json.loads(text)["vaults"]) == ["family"]
    err, text = _read_resource(mod, claims, "note://family/people/Riley.md")
    assert not err and "Riley" in text


# ---------------------------------------------------------------- 2. read-only scope refuses every mutation


def _mutations(target: str | None, prefix: str = "") -> list[tuple[str, dict]]:
    v = {"vault": target} if target else {}
    p = prefix
    return [
        ("write_note", {"path": f"{p}lists/New.md", "content": "x", **v}),
        ("write_note", {"path": f"{p}lists/Packing.md", "content": "x", "if_match": "1", **v}),
        ("edit_note", {"path": f"{p}lists/Packing.md", "if_match": "1", "append": "- cleats", **v}),
        ("edit_table", {"path": f"{p}lists/Packing.md", "sql": "DELETE FROM t WHERE a='b'", "if_match": "1", **v}),
        ("move_note", {"src": f"{p}lists/Packing.md", "dst": f"{p}lists/Moved.md", **v}),
        ("move_note", {"src": f"{p}lists/Packing.md", "dst": f"{p}people/Riley.md", "overwrite": True, **v}),
        ("delete_note", {"path": f"{p}lists/Packing.md", **v}),
    ]


RO_CASES = (_mutations(None) + _mutations("family") + _mutations(None, "family:")
            + [("move_note", {"src": "inbox:requests/2026-12-15 cleats.md", "dst": "family:lists/Cleats.md"}),
               ("write_note", {"path": "family:lists/New.md", "content": "x", "vault": "inbox"}),
               ("edit_notes", {"items": [{"path": "lists/Packing.md", "if_match": "1", "append": "- x"}]}),
               ("edit_notes", {"items": [{"path": "family:lists/Packing.md", "if_match": "1", "append": "- x"}]}),
               ("edit_notes", {"items": [{"path": "inbox:requests/2026-12-15 cleats.md", "if_match": "1",
                                          "append": "x"},
                                         {"path": "lists/Packing.md", "if_match": "1", "append": "- x"}]})])


@pytest.mark.parametrize("tool,args", RO_CASES, ids=[f"{t}-{i}" for i, (t, _) in enumerate(RO_CASES)])
def test_read_only_scope_refuses_each_mutating_tool(fam, claims_for, tool, args):
    root, mod = fam
    before = _snapshot(root, "family")
    err, text = _call(mod, claims_for(RO), tool, args)
    assert err, text
    assert "read_only_vault" in text, text
    assert _snapshot(root, "family") == before


@pytest.mark.parametrize("args,code", [
    ({"action": "list"}, "read_only_vault"),
    ({"action": "invoke", "name": "reindex", "vault": "family", "confirm": True}, "read_only_vault"),
    ({"action": "invoke", "name": "lint_fix", "parameters": {"vault": "family"}, "confirm": True}, "read_only_vault"),
    ({"action": "invoke", "name": "reindex", "vault": "inbox"}, "vault_out_of_scope"),
    ({"action": "invoke", "name": "reindex", "vault": "private"}, "vault_out_of_scope"),
])
def test_read_only_scope_refuses_apo_admin(fam, claims_for, args, code):
    root, mod = fam
    before = {v: _snapshot(root, v) for v in ("family", "inbox", "private")}
    err, text = _call(mod, claims_for(RO), "apo_admin", args)
    assert err and code in text, text
    assert {v: _snapshot(root, v) for v in ("family", "inbox", "private")} == before


def test_read_only_scope_still_reads(fam, claims_for):
    _, mod = fam
    claims = claims_for(RO)
    err, text = _call(mod, claims, "read_note", {"path": "people/Riley.md"})
    assert not err and "Riley" in text, text
    err, text = _call(mod, claims, "read_note", {"path": "family:lists/Packing.md"})
    assert not err and "goggles" in text, text
    err, text = _call(mod, claims, "query", {"sql": "SELECT title FROM notes WHERE okf_type='Chore' ORDER BY 1"})
    assert not err and "Feed the cat" in text, text
    err, text = _call(mod, claims, "search_notes", {"query": "Packing swimsuit", "vault": "family"})
    assert not err, text


def test_writable_vault_in_the_same_scope_accepts_writes(fam, claims_for, request):
    root, mod = fam
    claims = claims_for(RO)
    family_before = _snapshot(root, "family")
    rel = f"requests/2026-12-16 scoped {request.node.callspec.id}.md"
    err, text = _call(mod, claims, "write_note", {
        "path": rel, "vault": "inbox", "content": "# Bike\n\nCan I ride to school?",
        "frontmatter": {"okf_type": "Request", "title": "Bike", "from": "Riley", "status": "pending"}})
    assert not err, text
    assert (root / "inbox" / rel).is_file()
    err, text = _call(mod, claims, "delete_note", {"path": "inbox:" + rel})
    assert not err, text
    assert _snapshot(root, "family") == family_before


def test_tools_list_hides_mutations_only_when_every_vault_is_read_only(fam, claims_for):
    _, mod = fam
    mutating = vault_scope.MUTATING_TOOLS
    assert mutating <= _tools(mod, claims_for(RO))
    listed = _tools(mod, claims_for(ALL_RO))
    assert not (mutating & listed), listed
    assert {"read_note", "search_notes", "query", "vault"} <= listed
    # Hidden is not the guard: a direct call is still refused.
    err, text = _call(mod, claims_for(ALL_RO), "write_note", {"path": "lists/X.md", "content": "x"})
    assert err and "read_only_vault" in text


def test_mutating_tool_set_matches_server_annotations(fam):
    _, mod = fam

    async def fn(c):
        return {t.name for t in await c.list_tools()
                if t.annotations is not None and getattr(t.annotations, "read_only_hint", None) is False}
    mutating = _session(mod, None, fn)
    assert mutating - vault_scope.DENIED_TOOLS == vault_scope.MUTATING_TOOLS


def test_unscoped_entries_behave_as_before(fam, tmp_path):
    _, mod = fam
    for claims in (_token_claims(tmp_path, {}), _persona_claims(tmp_path, {})):
        assert not any(k.startswith("apo_") for k in claims), claims
        err, text = _call(mod, claims, "read_note", {"path": BEA, "vault": "private"})
        assert not err and "Anaphylaxis" in text
        assert "apo_admin" in _tools(mod, claims)


# ---------------------------------------------------------------- 3. token and persona parity


# Reads only: mutations would really run for a writable scope and change the
# shared fixture. Mutations join only for scopes where family is read-only.
PARITY_CALLS = REFUSED_READS + DEFAULTED_READS[:6] + [
    ("read_note", {"path": "people/Riley.md"}),
    ("read_note", {"path": "inbox:requests/2026-12-15 cleats.md"}),
]


@pytest.mark.parametrize("scope", [ONE, RO, ALL_RO, {"vaults": ["inbox", "family"], "default_vault": "family"}],
                         ids=["one", "ro", "all_ro", "default"])
def test_token_and_persona_get_identical_claims_and_outcomes(fam, tmp_path, scope):
    _, mod = fam
    tok, per = _token_claims(tmp_path, scope), _persona_claims(tmp_path, scope)
    assert {k: v for k, v in per.items() if k.startswith("apo_")} == tok
    calls = PARITY_CALLS + (RO_CASES[:7] if "family" in scope.get("read_only_vaults", []) else [])
    for tool, args in calls:
        a, b = _call(mod, tok, tool, args), _call(mod, per, tool, args)
        assert a[0] == b[0], (tool, args, a, b)
        code = lambda t: next((c for c in ("vault_out_of_scope", "read_only_vault") if c in t), None)  # noqa: E731
        assert code(a[1]) == code(b[1]), (tool, args, a, b)
    assert _tools(mod, tok) == _tools(mod, per)


def test_persona_scope_ignores_scope_claims_in_the_identity_token(tmp_path):
    forged = {"apo_vaults": ["family", "private"], "apo_read_only_vaults": [], "apo_default_vault": "private"}
    claims = _persona_claims(tmp_path, RO, extra_jwt_claims=forged)
    assert claims["apo_vaults"] == ["family", "inbox"]
    assert claims["apo_read_only_vaults"] == ["family"]
    assert claims["apo_default_vault"] == "family"
    # An unscoped persona drops them too, rather than taking a scope from the IdP.
    claims = _persona_claims(tmp_path, {}, extra_jwt_claims=forged)
    assert not any(k.startswith("apo_") for k in claims), claims


# ---------------------------------------------------------------- 4. config validation


BAD_SCOPES = [
    ({"vaults": ["family"], "read_only_vaults": ["private"]}, "not in its vaults"),
    ({"vaults": ["family"], "read_only_vaults": ["family", "inbox"]}, r"\['inbox'\] are not in its vaults"),
    ({"read_only_vaults": ["family"]}, "needs 'vaults'"),
    ({"vaults": ["family"], "read_only_vaults": "family"}, "must be a list"),
    ({"vaults": ["family"], "read_only_vaults": [""]}, "must be a list"),
    ({"vaults": []}, "non-empty"),
    ({"vaults": ["family"], "default_vault": "inbox"}, "not in its vaults"),
    # M1 (security review): near-misses used to leave the entry silently unscoped.
    ({"default_vault": "family"}, "needs 'vaults'"),
    ({"vault": ["family"]}, "unknown scope key"),
    ({"Vaults": ["family"]}, "unknown scope key"),
    ({"readonly_vaults": ["family"], "vaults": ["family"]}, "unknown scope key"),
    ({"read_only_vault": ["family"]}, "unknown scope key"),
    ({"read_only": True, "vaults": ["family"]}, "unknown scope key"),
    ({"scope": ["family"]}, "unknown scope key"),
]


@pytest.mark.parametrize("scope,msg", BAD_SCOPES)
def test_bad_scopes_are_config_errors_for_tokens_and_personas(tmp_path, scope, msg):
    tokens = tmp_path / "tokens.json"
    tokens.write_text(json.dumps({"clients": {"fam": {"sha256": "0" * 64, **scope}}}))
    with pytest.raises(AuthConfigError, match=msg):
        load_token_scopes(tokens)
    cfg = tmp_path / "mcp-auth.json"
    cfg.write_text(json.dumps({"base_url": "https://apo.example", "personas": [
        {"name": "kid", "client_id": CLIENT_ID, "allowed_emails": [EMAIL], **scope}]}))
    with pytest.raises(AuthConfigError, match=msg):
        load_persona_config(cfg)


def test_good_scopes_parse(tmp_path):
    tokens = tmp_path / "tokens.json"
    tokens.write_text(json.dumps({"clients": {
        "fam": {"sha256": "0" * 64, "vaults": ["family", "inbox"], "default_vault": "inbox",
                "read_only_vaults": ["family"]},
        "empty_ro": {"sha256": "1" * 64, "vaults": ["family"], "read_only_vaults": []},
        "plain": {"sha256": "2" * 64}}}))
    assert load_token_scopes(tokens) == {
        "fam": {"vaults": ["family", "inbox"], "default_vault": "inbox", "read_only_vaults": ["family"]},
        "empty_ro": {"vaults": ["family"], "default_vault": "family"},
    }
    cfg = tmp_path / "mcp-auth.json"
    cfg.write_text(json.dumps({"base_url": "https://apo.example", "personas": [
        {"name": "kid", "client_id": CLIENT_ID, "allowed_emails": [EMAIL], **RO},
        {"name": "parent", "client_id": "p", "allowed_emails": ["p@example.com"]}]}))
    kid, parent = load_persona_config(cfg).personas
    assert kid.vaults == ("family", "inbox") and kid.read_only_vaults == ("family",)
    assert kid.default_vault == "family"
    assert parent.vaults == () and parent.scope_claims() == {}


def test_bad_tokens_file_reload_keeps_previous_clients(tmp_path):
    """A hand edit that breaks the subset rule is refused at reload; the old scope stays."""
    p = tmp_path / "tokens.json"
    digest = hashlib.sha256(b"tok").hexdigest()
    p.write_text(json.dumps({"clients": {"fam": {"sha256": digest, **RO}}}))
    v = StaticBearerTokenVerifier.from_file(p)
    p.write_text(json.dumps({"clients": {"fam": {"sha256": digest, "vaults": ["inbox"],
                                                  "read_only_vaults": ["family"]}}}))
    claims = asyncio.run(v.verify_token("tok")).claims
    assert claims["apo_read_only_vaults"] == ["family"]


def test_admin_rescope_keeps_read_only_a_subset(tmp_path):
    p = tmp_path / "tokens.json"
    p.write_text(json.dumps({"clients": {
        "ops-admin": {"sha256": "0" * 64, "admin": {"prefix": "ops-", "vaults": ["family", "inbox"]}},
        "ops-kid": {"sha256": "1" * 64, **RO}}}))
    reg = token_admin.TokenRegistry(p)
    admin = token_admin.AdminPolicy.parse("ops-admin", {"prefix": "ops-", "vaults": ["family", "inbox"]})
    assert reg.list(admin)[0]["read_only_vaults"] == ["family"]
    reg.rescope(admin, "ops-admin", "ops-kid", ["family"])
    assert load_token_scopes(p)["ops-kid"]["read_only_vaults"] == ["family"]
    reg.rescope(admin, "ops-admin", "ops-kid", ["inbox"])
    assert load_token_scopes(p)["ops-kid"] == {"vaults": ["inbox"], "default_vault": "inbox"}


# ---------------------------------------------------------------- 5. security review (2026-12) regressions


def _query_description(mod, claims) -> str:
    async def fn(c):
        return next(t.description for t in await c.list_tools() if t.name == "query")
    return _session(mod, claims, fn)


def test_l6_query_description_lists_only_in_scope_frontmatter_keys(fam, claims_for):
    """L6: the import-time query description names every vault's frontmatter keys."""
    _, mod = fam
    assert "sensitivity" in sql_read.tool_description(vaults=["private"])  # a private-only key
    assert "sensitivity" not in sql_read.tool_description(vaults=["family"])
    scoped = _query_description(mod, claims_for(ONE))
    assert "sensitivity" not in scoped
    assert scoped == sql_read.tool_description(vaults=["family"])
    unscoped = _query_description(mod, None)
    assert unscoped != scoped  # unscoped clients keep the import-time, every-vault description


H1_DRIFT_CASES = [
    ("search_notes", {"query": "Anaphylaxis albuterol wheezing", "folders": ["family:nope", "private:allergies"]}),
    ("search_notes", {"query": "Anaphylaxis", "folders": ["private:allergies"]}),
    ("search_notes", {"query": "Anaphylaxis", "folder": "private:allergies"}),
    ("search_notes", {"query": "Anaphylaxis", "folders": ["family:x", "private:allergies"], "vault": "family"}),
    ("read_note", {"path": "private:" + BEA}),
    ("read_note", {"path": "private:" + BEA, "vault": "family"}),
    ("vault", {"request": {"action": "lint", "vault": "family", "folder": "private:allergies"}}),
    ("vault", {"request": {"action": "export", "folder": "private:allergies"}}),
    ("edit_notes", {"items": [{"path": "family:people/Alex.md", "append": "x"},
                              {"path": "private:" + BEA, "append": "x"}]}),
    ("move_note", {"src": "family:people/Alex.md", "dst": "private:x.md"}),
]


@pytest.mark.parametrize("tool,args", H1_DRIFT_CASES, ids=[f"{t}-{i}" for i, (t, _) in enumerate(H1_DRIFT_CASES)])
def test_h1_vault_unknown_to_server_registry_is_still_out_of_scope(fam, claims_for, monkeypatch, tool, args):
    """H1: a vault the ops registry knows but the server's VAULTS does not (added on disk,
    no reload_config yet) must still be refused for a scoped caller."""
    root, mod = fam
    monkeypatch.setattr(mod, "VAULTS", {k: v for k, v in mod.VAULTS.items() if k != "private"})
    before = _snapshot(root, "private"), _snapshot(root, "family")
    err, text = _call(mod, claims_for(ONE), tool, args)
    assert err and "vault_out_of_scope" in text, (tool, args, text[:300])
    _no_secret(text)
    assert (_snapshot(root, "private"), _snapshot(root, "family")) == before


def test_h1_unregistered_prefix_is_refused_as_out_of_scope(fam, claims_for):
    _, mod = fam
    err, text = _call(mod, claims_for(ONE), "search_notes", {"query": "x", "folders": ["family:people", "ghost:x"]})
    assert err and "vault_out_of_scope" in text and "ghost" in text


def test_h1_search_refuses_prefixed_folder_outside_explicit_vaults(fam):
    """Defence in depth: ops refuse a folder prefix outside vaults=[...] instead of adding it."""
    from apo_engine import ops_search

    r = ops_search.search("Anaphylaxis", vaults=["family"], folders=["family:people", "private:allergies"])
    assert not r["ok"] and r["error"] == "bad_request", r
    _no_secret(str(r))
    # Without vault=/vaults=, a prefixed folder still picks its registered vault (unscoped use).
    r = ops_search.search("Anaphylaxis", folders=["private:allergies"])
    assert r["ok"], r


def test_m1_known_non_scope_keys_still_load(tmp_path):
    """M1: the near-miss check leaves the keys entries already use alone."""
    tokens = tmp_path / "tokens.json"
    tokens.write_text(json.dumps({"clients": {
        "ops-admin": {"sha256": "0" * 64, "admin": {"prefix": "ops-", "vaults": ["family"]}},
        "ops-kid": {"sha256": "1" * 64, "vaults": ["family"], "default_vault": "family",
                    "issued": "2026-12-01", "issued_by": "ops-admin", "rotated": "2026-12-02"}}}))
    assert load_token_scopes(tokens) == {"ops-kid": {"vaults": ["family"], "default_vault": "family"}}
    cfg = tmp_path / "mcp-auth.json"
    cfg.write_text(json.dumps({"base_url": "https://apo.example", "personas": [
        {"name": "kid", "client_id": CLIENT_ID, "client_secret": "s", "allowed_emails": [EMAIL],
         "history_name": "Kid", **ONE}]}))
    assert load_persona_config(cfg).personas[0].vaults == ("family",)


@pytest.mark.parametrize("name", ["mcp", "cli", "apo", "MCP"])
def test_l4_token_client_named_like_a_surface_is_refused(tmp_path, name):
    tokens = tmp_path / "tokens.json"
    tokens.write_text(json.dumps({"clients": {name: {"sha256": "0" * 64}}}))
    with pytest.raises(AuthConfigError, match="reserved"):
        StaticBearerTokenVerifier.from_file(tokens)


@pytest.mark.parametrize("alias", ["mcp", "cli", "apo", "Apo"])
def test_l4_persona_history_name_like_a_surface_is_refused(tmp_path, alias):
    cfg = tmp_path / "mcp-auth.json"
    cfg.write_text(json.dumps({"base_url": "https://apo.example", "personas": [
        {"name": "kid", "client_id": CLIENT_ID, "allowed_emails": [EMAIL], "history_name": alias}]}))
    with pytest.raises(AuthConfigError, match="reserved"):
        load_persona_config(cfg)


def test_l4_token_client_and_persona_history_name_cannot_collide(tmp_path, monkeypatch):
    tokens = tmp_path / "tokens.json"
    tokens.write_text(json.dumps({"clients": {"ledger": {"sha256": "0" * 64}}}))
    cfg = tmp_path / "mcp-auth.json"
    cfg.write_text(json.dumps({"base_url": "https://apo.example", "personas": [
        {"name": "kid", "client_id": CLIENT_ID, "allowed_emails": [EMAIL], "history_name": "ledger"}]}))
    # Each loads on its own ...
    assert StaticBearerTokenVerifier.from_file(tokens) is not None
    assert load_persona_config(cfg).personas[0].history_name == "ledger"
    # ... but not when this process is configured with the other one too (either direction).
    monkeypatch.setenv("APO_MCP_AUTH_CONFIG", str(cfg))
    with pytest.raises(AuthConfigError, match="history_name"):
        StaticBearerTokenVerifier.from_file(tokens)
    monkeypatch.delenv("APO_MCP_AUTH_CONFIG")
    monkeypatch.setenv("APO_MCP_TOKENS_FILE", str(tokens))
    with pytest.raises(AuthConfigError, match="token client name"):
        load_persona_config(cfg)


def test_l5_rescope_keeps_remaining_read_only_vaults_and_reports_dropped(tmp_path):
    p = tmp_path / "tokens.json"
    p.write_text(json.dumps({"clients": {
        "ops-admin": {"sha256": "0" * 64, "admin": {"prefix": "ops-", "vaults": ["family", "inbox", "private"]}},
        "ops-kid": {"sha256": "1" * 64, "vaults": ["family", "inbox", "private"],
                    "read_only_vaults": ["family", "private"]}}}))
    reg = token_admin.TokenRegistry(p)
    admin = token_admin.AdminPolicy.parse("ops-admin", {"prefix": "ops-", "vaults": ["family", "inbox", "private"]})
    out = reg.rescope(admin, "ops-admin", "ops-kid", ["family", "inbox"])
    assert out["read_only_vaults"] == ["family"] and out["read_only_vaults_dropped"] == ["private"]
    assert load_token_scopes(p)["ops-kid"]["read_only_vaults"] == ["family"]
    out = reg.rescope(admin, "ops-admin", "ops-kid", ["family", "inbox"])
    assert "read_only_vaults_dropped" not in out  # nothing dropped this time
