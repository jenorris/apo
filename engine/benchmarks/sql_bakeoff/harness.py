"""Isolated two-vault Apo runtime for the bake-off (temp HOME, temp indexes, fake embedder)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

_VAULT_VARS = ("APO_VAULTS_ROOT", "APO_DEFAULT_VAULT", "APO_VAULTS", "APO_VAULT_PATHS", "APO_VAULT",
               "APO_COLLECTION_ROOT", "APO_STRICT_DEPRECATIONS", "OTEL_EXPORTER_OTLP_ENDPOINT",
               "APO_METRICS_BACKEND", "APO_TOKENS_FILE", "APO_NOTES_ROOT", "APO_INDEX")


def fake_embed(texts, **kwargs):
    out = []
    for t in texts:
        v = [0.0] * 16
        for tok in re.findall(r"\w+", t.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % 16] += 1.0
        n = sum(x * x for x in v) ** 0.5 or 1.0
        out.append([x / n for x in v])
    return out


def setup(root: Path):
    import fixture as F

    root = root.resolve()
    camp, rules = root / "campaign", root / "rules"
    F.build(camp, rules)
    for k in list(os.environ):
        if k in _VAULT_VARS:
            del os.environ[k]
    (root / "home").mkdir(exist_ok=True)
    cfg = root / "vaults.json"
    cfg.write_text(json.dumps({"default": "campaign", "vaults": {
        "campaign": {"root": str(camp), "index": str(root / "campaign.db")},
        "rules": {"root": str(rules), "index": str(root / "rules.db")}}}), encoding="utf-8")
    os.environ.update({"HOME": str(root / "home"), "APO_VAULTS": str(cfg), "APO_SURFACE": "mcp",
                       "APO_DEFERRED_DIR": str(root / "runtime"), "WATCH_PID_DIR": str(root / "runtime"),
                       "APO_RUNTIME_COLLECTION": "sql_bakeoff", "APO_EMBED_BACKEND": "none"})
    from apo_engine import embeddings, indexing, ops, vaults
    embeddings.embed = fake_embed
    embeddings.query_embed = lambda q: fake_embed([q])[0]
    _, binds = vaults.load_bindings(force=True)
    bad = [b for b in binds.values() if root not in Path(b.root).resolve().parents]
    if set(binds) != {"campaign", "rules"} or bad:
        raise SystemExit(f"refusing to run: unexpected bindings {list(binds)}")

    def reindex():
        for b in binds.values():
            with vaults.bind(b):
                indexing.index_vault(verbose=False)

    with open(os.devnull, "w") as dn:
        so, se = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = dn
        try:
            reindex()
            with vaults.bind(binds["campaign"]):
                F.after_index_patches(ops)
            F.pin_mtimes(camp, rules)
            reindex()
        finally:
            sys.stdout, sys.stderr = so, se
    F.stale_edit(camp)
    spec = importlib.util.spec_from_file_location(
        "apo_bakeoff_server", HERE.parents[1] / "src" / "apo_engine" / "mcp" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    embeddings.embed = fake_embed
    embeddings.query_embed = lambda q: fake_embed([q])[0]
    return mod
