"""Configuration — all via environment, with sensible local defaults."""
from __future__ import annotations

import os
import re
from datetime import tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_ENGINE_ROOT = Path(__file__).resolve().parents[2]  # <repo>/engine


def _path(env: str, default: str) -> Path:
    return Path(os.environ.get(env, default)).expanduser().resolve()


def env_renamed(canonical: str, old: str, default: str = "") -> str:
    """Read ``canonical``. ``old`` is the pre-1.0 name and is no longer read.

    An ``APO_*`` old name that is still set is an error, so a stale config fails
    at start instead of running on defaults. Generic old names (``WATCH_*``) may
    belong to other tools and are ignored.
    """
    if old.startswith("APO_") and (os.environ.get(old) or "").strip():
        raise ValueError(f"{old} was renamed {canonical} in Apo 1.0; rename it in your environment or .env")
    return (os.environ.get(canonical) or "").strip() or default


def local_tzinfo() -> tzinfo | None:
    """Timezone for date-only inputs and human-readable timestamps.

    ``APO_TIMEZONE`` (an IANA name such as ``Europe/Berlin``) wins. Otherwise
    return ``None``, which the ``datetime`` API reads as the machine's local
    timezone (DST-aware): ``astimezone(None)`` converts to it and a naive
    datetime is read in it. An unknown name raises ``ValueError``.
    """
    name = (os.environ.get("APO_TIMEZONE") or "").strip()
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError(f"APO_TIMEZONE={name!r} is not a known timezone") from e


ENV_TRUTHY = ("1", "true", "yes", "on")
ENV_FALSY = ("0", "false", "no", "off")


def env_bool(env: str, default: bool) -> bool:
    """Parse a boolean env var with one settled word set (`ENV_TRUTHY`/`ENV_FALSY`).

    Every boolean env var in the engine goes through this — three call sites
    each hand-rolling their own truthy/falsy word list independently drifted
    (one missing ``"off"``, one missing ``.strip()``) until an operator who
    learned ``APO_RERANK=on`` works could set ``APO_WATCH_EVENTS=off`` and
    have it silently no-op.
    """
    raw = os.environ.get(env)
    if raw is None:
        return default
    val = raw.strip().lower()
    if val in ENV_TRUTHY:
        return True
    if val in ENV_FALSY:
        return False
    return default


# Vault to index.
NOTES_ROOT: Path = _path("APO_NOTES_ROOT", "~/Notes")

# Single-file sqlite-vec index (rebuildable, git-ignored).
INDEX_PATH: Path = _path("APO_INDEX", str(_ENGINE_ROOT / "index.db"))

# Embedding backend: "llamacpp" (default since 0.43: a `llama-server --embeddings`
# process serving EmbeddingGemma 2), "ollama" (bge-m3), or "fastembed" (ONNX).
# Existing bge-m3 indexes need APO_EMBED_BACKEND=ollama set explicitly, or a rebuild.
EMBED_BACKEND: str = os.environ.get("APO_EMBED_BACKEND", "llamacpp").lower()

# Model. Defaults differ per backend — vectors are NOT interchangeable across models.
_DEFAULT_MODEL = {
    "ollama": "bge-m3",
    "llamacpp": "embeddinggemma-2",  # label only: llama-server serves whatever GGUF it loaded
    "fastembed": "BAAI/bge-large-en-v1.5",
}
MODEL_NAME: str = os.environ.get("APO_MODEL", _DEFAULT_MODEL.get(EMBED_BACKEND, "bge-m3"))

# Ollama endpoint (required when EMBED_BACKEND=ollama).
OLLAMA_URL: str = os.environ.get("APO_OLLAMA_URL", "http://localhost:11434").rstrip("/")

# llama.cpp server endpoint (required when EMBED_BACKEND=llamacpp): OpenAI-style
# POST /v1/embeddings on `llama-server --embeddings`.
LLAMACPP_URL: str = os.environ.get("APO_LLAMACPP_URL", "http://127.0.0.1:8099").rstrip("/")

# Optional passage-side prefix, the counterpart of QUERY_PREFIX below. Prepended to every
# indexed text (never to queries). Some models are trained with one (EmbeddingGemma 2:
# "title: none | text: "); omitting it costs precision. Toggling it needs a reindex.
_IS_EMBEDDINGGEMMA = MODEL_NAME.lower().startswith("embeddinggemma")
DOC_PREFIX: str = os.environ.get(
    "APO_DOC_PREFIX", "title: none | text: " if _IS_EMBEDDINGGEMMA else ""
)

# Matryoshka truncation: keep the first N dimensions and re-normalize (0 = model's native
# size). Only valid for models trained for it (EmbeddingGemma 2: 128/256/512/768). The
# index dimension is fixed at first write, so changing it needs `index --rebuild`.
EMBED_DIM: int = int(os.environ.get("APO_EMBED_DIM", "0"))

# Optional query-side instruction prefix (BGE-family models are often asymmetric:
# a query instruction prefix, no passage prefix). Applied in query_embed() ONLY —
# the index/passage path is never prefixed, so no reindex is needed to toggle this.
# Defaults to EmbeddingGemma's task prefix for embeddinggemma models, else empty: turn
# one on only after the search-eval harness shows a win for the active APO_MODEL
# (getting query/passage prefixing backwards measurably hurts recall).
# Example for bge: "Represent this sentence for searching relevant passages: "
QUERY_PREFIX: str = os.environ.get(
    "APO_QUERY_PREFIX", "task: search result | query: " if _IS_EMBEDDINGGEMMA else ""
)

# YAML catalog chunking (Markdown is section-indexed — see section_markdown).
YAML_MAX_CHARS: int = int(
    env_renamed("APO_YAML_MAX_CHARS", "APO_MAX_CHARS", "1200")
)
YAML_OVERLAP: int = int(
    env_renamed("APO_YAML_OVERLAP", "APO_OVERLAP", "150")
)
# Deprecated aliases — markdown indexing ignores these; kept for test/back-compat imports.
MAX_CHARS: int = YAML_MAX_CHARS
OVERLAP: int = YAML_OVERLAP

# Section search / expand size hints (bytes unless noted).
FILE_TIP_BYTES: int = int(os.environ.get("APO_FILE_TIP_BYTES", "8192"))
# read_note(path) past this size returns the intro + newest sections (FILE_TIP_BYTES of them) unless force=true.
FILE_PREVIEW_BYTES: int = int(os.environ.get("APO_FILE_PREVIEW_BYTES", "32768"))
SECTION_PREVIEW_BYTES: int = int(os.environ.get("APO_SECTION_PREVIEW_BYTES", "8192"))
SECTION_PREVIEW_CHARS: int = int(os.environ.get("APO_SECTION_PREVIEW_CHARS", "2048"))
# read_note mode=toc: outlines past this many entries come back as head + tail + line-range groups.
TOC_MAX_ENTRIES: int = int(os.environ.get("APO_TOC_MAX_ENTRIES", "60"))
SECTION_WARN_BYTES: int = int(os.environ.get("APO_SECTION_WARN_BYTES", "32768"))
PREAMBLE_WARN_BYTES: int = int(os.environ.get("APO_PREAMBLE_WARN_BYTES", "4096"))

# Embed-side bound (chars of cleaned section text). Sections over it are not embedded
# whole: rollups get an outline, leaves are split into windows (see oversize.py).
# 0 disables segmentation. The default sits well under the point where Ollama/bge-m3
# starts to truncate dense notes and where llama.cpp rejects the input outright.
# Changing it only takes effect for a file the next time that file is re-indexed.
EMBED_MAX_CHARS: int = int(os.environ.get("APO_EMBED_MAX_CHARS", "6000"))
# JSON catalog notes are one chunk. Above this many serialized chars, the index
# stores a scalar projection instead of the whole document so one export cannot
# land a multi-megabyte FTS row or embed request. 0 disables the cap.
JSON_CHUNK_MAX_CHARS: int = int(os.environ.get("APO_JSON_CHUNK_MAX_CHARS", "65536"))
# Search hydrates this many leading chars of chunks.text. FTS still covers the
# full section. Stops one oversized row from being pulled into ranking/rerank.
SEARCH_HYDRATE_CHARS: int = int(os.environ.get("APO_SEARCH_HYDRATE_CHARS", "65536"))
# Trailing context repeated at the head of the next leaf window.
EMBED_WINDOW_OVERLAP: int = int(os.environ.get("APO_EMBED_WINDOW_OVERLAP", "400"))

# Ignore-file (globs relative to NOTES_ROOT).
IGNORE_FILE: Path = _path("APO_IGNORE", str(_ENGINE_ROOT / ".indexignore"))

# Deferred-queue namespace (MCP + watcher).
COLLECTION: str = env_renamed(
    "APO_RUNTIME_COLLECTION", "APO_COLLECTION", "notes_global"
)

# Default wiki path convention for agents (defuddle → write_note); not an MCP tool knob.
INGEST_DIR: str = os.environ.get("APO_INGEST_DIR", "resources/wiki")

# OKF write-path vault contract (optional). Empty → look for
# <vault>/system/contracts/okf-contract.schema.yaml (then legacy
# system/config/ and okf-profile.schema.yaml).
# APO_OKF_ENFORCEMENT=off|soft|hard overrides contract default / per-rule soft|hard.
# APO_OKF_CONTRACT preferred; APO_OKF_PROFILE is a legacy alias.
OKF_CONTRACT: str = env_renamed("APO_OKF_CONTRACT", "APO_OKF_PROFILE")
OKF_PROFILE: str = OKF_CONTRACT  # legacy alias
OKF_ENFORCEMENT: str = os.environ.get("APO_OKF_ENFORCEMENT", "").strip().lower()

# SQLite busy-handler timeout (seconds) — cross-process writer contention.
DB_TIMEOUT: float = float(os.environ.get("APO_DB_TIMEOUT", "30"))

# MCP / read-only paths: fail fast instead of inheriting the writer timeout.
DB_READ_TIMEOUT: float = float(os.environ.get("APO_DB_READ_TIMEOUT", "3"))

# WAL size soft cap (bytes). Writer checkpoints when exceeded.
WAL_LIMIT_BYTES: int = int(os.environ.get("APO_WAL_LIMIT_BYTES", str(64 * 1024 * 1024)))
# Minimum seconds between WAL TRUNCATE checkpoints. PASSIVE runs whenever the
# file is over the cap; TRUNCATE takes an exclusive lock and must not run on
# every watcher tick (that stalls in-flight searches).
WAL_TRUNCATE_INTERVAL: float = float(os.environ.get("APO_WAL_TRUNCATE_INTERVAL", "60"))

# Consecutive embed drops of the same file hash before quarantine (no vectors).
EMBED_FAIL_QUARANTINE: int = int(os.environ.get("APO_EMBED_FAIL_QUARANTINE", "5"))

# Embed-drop retry backoff (seconds) while below quarantine threshold.
EMBED_FAIL_BACKOFF: float = float(os.environ.get("APO_EMBED_FAIL_BACKOFF", "30"))

# Watcher lock-error exponential backoff (seconds).
WATCH_LOCK_BACKOFF_START: float = float(os.environ.get("APO_WATCH_LOCK_BACKOFF_START", "2"))
WATCH_LOCK_BACKOFF_MAX: float = float(os.environ.get("APO_WATCH_LOCK_BACKOFF_MAX", "60"))

# Watcher: prefer filesystem events over poll-only scan.
WATCH_USE_EVENTS: bool = env_bool("APO_WATCH_EVENTS", True)

# Fallback poll interval when events are inactive (seconds).
WATCH_POLL_INTERVAL: float = float(
    env_renamed("APO_WATCH_INTERVAL", "WATCH_INTERVAL", "30")
)

# Full-vault reconcile when fsevents are on (seconds). Defaults to 5 minutes —
# day-to-day indexing is event + deferred driven; the walk is a safety net only.
WATCH_RECONCILE_INTERVAL: float = float(
    env_renamed(
        "APO_WATCH_RECONCILE_INTERVAL",
        "WATCH_RECONCILE_INTERVAL",
        "300",
    )
)

# Coalesce rapid saves / deferred enqueues before embedding (seconds of quiet).
WATCH_DEBOUNCE: float = float(os.environ.get("APO_WATCH_DEBOUNCE", "2"))

# How often to ping a cached reader connection (seconds). 0 = every call.
READER_PING_INTERVAL: float = float(os.environ.get("APO_READER_PING", "5"))

# Hybrid search candidate pool floor (per retriever). Overridden via APO_SEARCH_CANDIDATES.
SEARCH_CANDIDATES: int = int(os.environ.get("APO_SEARCH_CANDIDATES", "24"))

# Unscoped + exclude: widen the FTS pool so glob excludes still leave enough lexical
# candidates. Does NOT drive vec0 k — see EXCLUDE_VEC_K.
EXCLUDE_CANDIDATE_FLOOR: int = int(os.environ.get("APO_EXCLUDE_CANDIDATE_FLOOR", "500"))

# Unscoped + exclude: hard cap on global vec0 KNN neighbors. Keep well below the FTS
# exclude floor — exact KNN over a large corpus dominates search p90.
EXCLUDE_VEC_K: int = int(os.environ.get("APO_EXCLUDE_VEC_K", "64"))

# Unscoped + exclude: max fused candidates to hydrate for post-filter (not full ranked scan).
EXCLUDE_HIT_SCAN_MAX: int = int(os.environ.get("APO_EXCLUDE_HIT_SCAN_MAX", "96"))

# Vault-wide architecture queries: cap post-fusion promotion pool (mermaid catalog boost).
ARCH_PROMOTE_POOL: int = int(os.environ.get("APO_ARCH_PROMOTE_POOL", "48"))

# Post-fusion result-diversity cap: max hits per (ranking.diversity_group_key) source —
# same note path, or same table_id for table rows/headers — before search() backfills
# remaining result slots from the rest of the candidate pool. Soft cap (candidate pool
# may still be exhausted before k is reached): keeps one crowded table or note from
# consuming the whole top-k at the expense of other matching notes. Measured on 30 real
# queries: mean distinct paths in top-10 was 2.93 without this cap.
RESULT_DIVERSITY_CAP: int = int(os.environ.get("APO_RESULT_DIVERSITY_CAP", "2"))

# Unscoped hybrid: cap global vec0 KNN neighbors (exact KNN over large indexes dominates p90).
UNSCOPED_VEC_K: int = int(os.environ.get("APO_UNSCOPED_VEC_K", "48"))

# Folder-scoped vector scan: above this chunk count, hybrid search scores FTS hits only
# (avoids O(folder) Python L2 on huge folders). Override via APO_SCOPED_VECTOR_FULL_SCAN_MAX.
SCOPED_VECTOR_FULL_SCAN_MAX: int = int(os.environ.get("APO_SCOPED_VECTOR_FULL_SCAN_MAX", "500"))

# Cache identical query embeddings (seconds TTL; 0 disables in-memory LRU).
QUERY_EMBED_TTL: float = float(os.environ.get("APO_QUERY_EMBED_TTL", "600"))
# Query-embed HTTP timeout (seconds). Index embeds keep the 120s client default.
# A stuck llama-server then degrades search to keyword results instead of hanging
# the agent for two minutes. Comfortably above a warm embeddinggemma call (~100ms).
QUERY_EMBED_TIMEOUT: float = float(os.environ.get("APO_QUERY_EMBED_TIMEOUT", "8"))
QUERY_EMBED_CACHE_SIZE: int = int(os.environ.get("APO_QUERY_EMBED_CACHE", "128"))
# Persist query embeddings in a sidecar ``<index>.qcache.db`` across MCP process restarts (0 disables).
QUERY_EMBED_DISK_CACHE: bool = env_bool("APO_QUERY_EMBED_DISK_CACHE", True)
# Disk meta TTL — longer than in-memory so MCP restarts hit cache without Ollama (default 24h).
QUERY_EMBED_DISK_TTL: float = float(os.environ.get("APO_QUERY_EMBED_DISK_TTL", "86400"))
# Per-request Ollama keep_alive for query_embed only (independent of OLLAMA_KEEP_ALIVE).
QUERY_EMBED_KEEP_ALIVE: str = os.environ.get("APO_QUERY_EMBED_KEEP_ALIVE", "5m")
# Hydrate disk query-embed cache + preload Ollama embed model on MCP server start.
QUERY_EMBED_WARM_ON_START: bool = env_bool("APO_QUERY_EMBED_WARM_ON_START", True)
QUERY_EMBED_WARM_DISK_LIMIT: int = int(os.environ.get("APO_QUERY_EMBED_WARM_DISK_LIMIT", "64"))

# Index embed batch size (Ollama input array length per request).
EMBED_COMMIT_BATCH: int = int(os.environ.get("APO_EMBED_COMMIT_BATCH", "64"))
# Embed batches in flight at once against Ollama / llama-server (1 = serial; fastembed is always serial).
EMBED_CONCURRENCY: int = int(os.environ.get("APO_EMBED_CONCURRENCY", "2"))

# Cache vault registry discovery (dir walk + per-vault usage-contract YAML parse +
# index-file resolution) for this many seconds; 0 disables. Invalidated immediately
# within the window on any change to the discovery fingerprint (env vars / desk.yaml
# or collection-root mtime) — the TTL is only a safety net for a change load_bindings()
# can't see cheaply, such as a single vault's own contract file being edited in place.
BINDINGS_CACHE_TTL: float = float(os.environ.get("APO_BINDINGS_CACHE_TTL", "15"))

# Default exclude globs for *unscoped* searches when the vault has no
# search-contract.schema.yaml (legacy desk-wide fallback — prefer vault-side
# ``system/contracts/search-contract.schema.yaml`` per vault).
# Space/comma separated. Session logs and archives crowd out canonical notes in
# recall — measured +8pts hit@5 on a noisy PARA vault with:
#   default_exclude: [inbox/daily/*, archives/*]
SEARCH_EXCLUDE_DEFAULT: list[str] = [
    g for g in re.split(r"[,\s]+", os.environ.get("APO_SEARCH_EXCLUDE", "").strip()) if g
]

# Optional local cross-encoder reranker over fused hybrid candidates (opt-in).
# Requires the `rerank` extra (fastembed ONNX). First use downloads the model
# to the local HF cache; scoring is CPU-only and never leaves the machine.
RERANK: bool = env_bool("APO_RERANK", False)
RERANK_MODEL: str = os.environ.get("APO_RERANK_MODEL", "Xenova/ms-marco-MiniLM-L-6-v2")
# Fused candidates scored by the reranker before cutting to k.
RERANK_POOL: int = int(os.environ.get("APO_RERANK_POOL", "24"))

# Typed query expansion (lex/vec/hyde sub-queries, RRF-fused — adapted from qmd,
# github.com/tobi/qmd) over a local Ollama chat model. Opt-in: an extra LLM call in
# the search path. Disabled → core.search_expanded() still runs (lex+vec on the raw
# query, RRF-fused, no LLM call) — the expansion step just adds nothing on top.
QUERY_EXPAND: bool = env_bool("APO_QUERY_EXPAND", False)
# qmd's own fine-tuned expansion model (Qwen3-1.7B SFT'd on lex:/vec:/hyde: output),
# not a general chat model prompted for JSON — see docs/models/qmd-query-expansion.md
# for the one-time `ollama pull` + `ollama create apo-query-expand` setup this name
# assumes.
QUERY_EXPAND_MODEL: str = os.environ.get("APO_QUERY_EXPAND_MODEL", "apo-query-expand")
# 20s: a cold Ollama model load alone measured 7-15s on this host's hardware, and
# repeat calls were NOT reliably warm even with a per-request keep_alive (another
# Ollama consumer — e.g. the watcher's own embedding calls, or ComfyUI VRAM
# contention — can evict it between calls). A tight timeout would time out often
# under a host policy of OLLAMA_KEEP_ALIVE=0.
QUERY_EXPAND_TIMEOUT: float = float(os.environ.get("APO_QUERY_EXPAND_TIMEOUT", "20"))
# Per-request Ollama keep_alive override for the expansion call, independent of the
# process-wide OLLAMA_KEEP_ALIVE — lets query expansion stay warm across a session's
# repeated searches without changing that host-wide policy (which a shared-GPU host
# may deliberately want at 0 for other consumers).
QUERY_EXPAND_KEEP_ALIVE: str = os.environ.get("APO_QUERY_EXPAND_KEEP_ALIVE", "5m")

# send_note: copy host .md into the vault (token-cheap promote).
# Colon-separated absolute roots; empty → Path.home() only.
SEND_ALLOW_ROOTS: str = os.environ.get("APO_SEND_ALLOW_ROOTS", "").strip()
SEND_MAX_BYTES: int = int(os.environ.get("APO_SEND_MAX_BYTES", str(5 * 1024 * 1024)))
