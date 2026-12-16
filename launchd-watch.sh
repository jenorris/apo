#!/usr/bin/env bash
# launchd entry point for Apo vault watcher.
# Optional Ollama wait when APO_EMBED_BACKEND=ollama; then exec apo-engine watch.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${SCRIPT_DIR}/.env"
set -a
# shellcheck source=.env.example
[[ -f "$ENV_FILE" ]] && source "$ENV_FILE"
set +a

# Names renamed before 1.0 are no longer read: fail instead of running on defaults.
for _old in APO_COLLECTION_ROOT APO_COLLECTION; do
  if [[ -n "${!_old:-}" ]]; then
    _new=APO_VAULTS_ROOT; [[ "$_old" == APO_COLLECTION ]] && _new=APO_RUNTIME_COLLECTION
    echo "error: ${_old} was renamed ${_new} in Apo 1.0; rename it" >&2
    exit 1
  fi
done

APO_ENGINE_BIN="${APO_ENGINE_BIN:-${HOME}/.local/bin/apo-engine}"
WATCH_PID_DIR="${WATCH_PID_DIR:-${HOME}/.apo}"
OLLAMA_URL="${APO_OLLAMA_URL:-http://127.0.0.1:11434}"
WATCH_INTERVAL_VALUE="${APO_WATCH_INTERVAL:-30}"
EMBED_BACKEND="${APO_EMBED_BACKEND:-ollama}"

mkdir -p "${WATCH_PID_DIR}"

if [[ ! -x "${APO_ENGINE_BIN}" ]]; then
  printf '[apo-watch] apo-engine not found: %s\n' "${APO_ENGINE_BIN}" >&2
  exit 1
fi

# Discovery mode (APO_VAULTS / APO_VAULT_PATHS / APO_VAULTS_ROOT) needs no single root.
if [[ -z "${APO_VAULTS:-}${APO_VAULT_PATHS:-}${APO_VAULTS_ROOT:-}" && ! -d "${APO_NOTES_ROOT:-}" ]]; then
  printf '[apo-watch] vault missing: %s\n' "${APO_NOTES_ROOT:-unset}" >&2
  exit 1
fi

if [[ "${EMBED_BACKEND}" == "ollama" ]]; then
  OLLAMA_WAIT_SECS=120
  deadline=$((SECONDS + OLLAMA_WAIT_SECS))
  while (( SECONDS < deadline )); do
    if curl -sf "${OLLAMA_URL}/api/tags" >/dev/null 2>&1; then
      break
    fi
    sleep 3
  done
  if ! curl -sf "${OLLAMA_URL}/api/tags" >/dev/null 2>&1; then
    printf '[apo-watch] Ollama not reachable at %s — exiting (retry via KeepAlive)\n' \
      "${OLLAMA_URL}" >&2
    exit 1
  fi
fi

printf '[apo-watch] watching %s → %s (fsevents + %ss scan, embed=%s model=%s)\n' \
  "${APO_NOTES_ROOT:-registry}" "${APO_INDEX:-engine/index.db}" "${WATCH_INTERVAL_VALUE}" \
  "${EMBED_BACKEND}" "${APO_MODEL:-}"

echo $$ > "${WATCH_PID_DIR}/watch.pid"
cd "${SCRIPT_DIR}"
exec "${APO_ENGINE_BIN}" watch --interval "${WATCH_INTERVAL_VALUE}"
