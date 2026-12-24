"""A vault-scoped token learns nothing about other vaults through ``cause=``."""

from __future__ import annotations

from unittest import mock

import pytest
from fastmcp.server.auth import AccessToken

from apo_engine import vault_scope

pytestmark = pytest.mark.extensions("history", "okf")


@pytest.fixture
def two(tmp_path, monkeypatch):
    from apo_engine import vaults

    out = {}
    for name in ("mine", "secret"):
        root = tmp_path / name
        (root / "events").mkdir(parents=True)
        out[name] = vaults.VaultBinding(name=name, root=root, index=tmp_path / f"{name}.db", collection=name)
    (tmp_path / "mine/note.md").write_text("# N\n", encoding="utf-8")
    (tmp_path / "secret/events/raid.md").write_text("# Raid\n", encoding="utf-8")
    monkeypatch.setattr(vaults, "load_bindings", lambda *a, **k: ("mine", out))
    return tmp_path


def _gate(cause, scope):
    from apo_engine.ext.history.history_stamp import cause_gate

    claims = {"apo_vaults": scope, "apo_default_vault": scope[0]} if scope else {}
    token = AccessToken(token="t", client_id="c", scopes=[], claims=claims)
    with mock.patch.object(vault_scope, "get_access_token", return_value=token):
        return cause_gate(cause, "note.md", "mine")


def test_an_unscoped_client_may_name_another_vault(two):
    assert _gate("secret:events/raid.md", None) == ("secret:events/raid.md", None)
    assert "Did you mean 'secret:events/raid.md'" in _gate("see secret:events/raid", None)[1]["message"]


@pytest.mark.parametrize("form", ["{}", "[[{}]]", "because of {}"])
def test_a_scoped_client_cannot_tell_a_real_path_from_a_made_up_one(two, form):
    real, fake = "secret:events/raid.md", "secret:events/none.md"
    replies = []
    for ref in (real, fake):
        cause, bad = _gate(form.format(ref), ["mine"])
        assert cause is None and bad["error"] == "bad_cause"
        assert "Did you mean" not in bad["message"]
        replies.append(bad["message"].replace(ref, "REF").replace(ref[:-3], "REF"))
    assert replies[0] == replies[1]
