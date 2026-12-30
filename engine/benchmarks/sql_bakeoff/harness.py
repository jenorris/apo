"""Isolated two-vault Apo runtime for the bake-off (temp HOME, temp indexes, fake embedder)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = os.environ.get("BAKEOFF_SUITE", "base")  # base | hard | family
EMBED = os.environ.get("BAKEOFF_EMBED", "fake")  # fake (hashed bag of words) | llamacpp (the real embedder)
SUITES = {"base": "fixture", "hard": "fixture_hard", "family": "fixture_family", "history": "fixture_history",
          "multi": "fixture",  # multi: multi-turn reads on the base fixture (tasks_multiturn.py)
          "restraint": "fixture_restraint"}
SCALE = int(os.environ.get("BAKEOFF_SCALE", "0") or 0)  # N seeded filler notes added to the default vault (filler.py)
TIMINGS: dict = {}  # last setup(): scale, filler_s, index_s (both passes), notes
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


def _fake(embeddings) -> None:
    if EMBED != "llamacpp":
        embeddings.embed = fake_embed
        embeddings.query_embed = lambda q: fake_embed([q])[0]


def setup(root: Path, suite: str | None = None):
    F = importlib.import_module(SUITES.get(suite or SUITE, "fixture"))

    root = root.resolve()
    names = getattr(F, "VAULTS", ("campaign", "rules"))  # first is the default vault
    dirs = [root / n for n in names]
    F.build(*dirs)
    if SCALE:
        import filler
        t = time.perf_counter()
        TIMINGS["sidecars"] = filler.add_filler(dirs[0], SCALE)
        TIMINGS["filler_s"] = round(time.perf_counter() - t, 2)
    TIMINGS["scale"] = SCALE
    for k in list(os.environ):
        if k in _VAULT_VARS:
            del os.environ[k]
    (root / "home").mkdir(exist_ok=True)
    cfg = root / "vaults.json"
    cfg.write_text(json.dumps({"default": names[0], "vaults": {
        n: {"root": str(d), "index": str(root / f"{n}.db")} for n, d in zip(names, dirs)}}), encoding="utf-8")
    os.environ.update({"HOME": str(root / "home"), "APO_VAULTS": str(cfg), "APO_SURFACE": "mcp",
                       "APO_DEFERRED_DIR": str(root / "runtime"), "WATCH_PID_DIR": str(root / "runtime"),
                       "APO_RUNTIME_COLLECTION": "sql_bakeoff", "APO_EMBED_BACKEND": "none"})
    if EMBED == "llamacpp":
        os.environ["APO_EMBED_BACKEND"] = "llamacpp"
        for k, v in (("APO_LLAMACPP_URL", "http://127.0.0.1:8099"), ("APO_MODEL", "embeddinggemma-2"),
                     ("APO_EMBED_DIM", "512")):
            os.environ.setdefault(k, v)
    from apo_engine import embeddings, indexing, ops, vaults
    _fake(embeddings)
    _, binds = vaults.load_bindings(force=True)
    bad = [b for b in binds.values() if root not in Path(b.root).resolve().parents]
    if set(binds) != set(names) or bad:
        raise SystemExit(f"refusing to run: unexpected bindings {list(binds)}")

    def reindex():
        for b in binds.values():
            with vaults.bind(b):
                indexing.index_vault(verbose=False)

    with open(os.devnull, "w") as dn:
        so, se = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = dn
        try:
            t = time.perf_counter()
            reindex()
            TIMINGS["index_first_s"] = round(time.perf_counter() - t, 2)
            with vaults.bind(binds[names[0]]):
                F.after_index_patches(ops)
            F.pin_mtimes(*dirs)
            t = time.perf_counter()
            reindex()
            TIMINGS["index_second_s"] = round(time.perf_counter() - t, 2)
        finally:
            sys.stdout, sys.stderr = so, se
    F.stale_edit(dirs[0])
    spec = importlib.util.spec_from_file_location(
        "apo_bakeoff_server", HERE.parents[1] / "src" / "apo_engine" / "mcp" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _fake(embeddings)
    if hasattr(F, "extensions"):  # bench-only extensions (restraint: crafted hints), after the built-ins
        from apo_engine import extensions as ex

        ex.reset(ex.Registry([*ex.registry(), *F.extensions()], selection="bench"))
    return mod
