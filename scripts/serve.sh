#!/usr/bin/env bash
# Launch llama-server with a named preset.
# Usage: serve.sh <fast|long|max> [--dry-run]
# Env overrides: PRESETS_FILE, LLAMA_SERVER, LLM_KEY_FILE, LLM_PORT,
#                N_CPU_MOE_OVERRIDE, MTP_N_OVERRIDE, MOE_CACHE_MIB_OVERRIDE
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PRESETS_FILE="${PRESETS_FILE:-$ROOT/config/presets.env}"
LLAMA_SERVER="${LLAMA_SERVER:-$ROOT/llama.cpp/build/bin/llama-server}"
KEY_FILE="${LLM_KEY_FILE:-$HOME/.config/local-llm/key}"
PORT="${LLM_PORT:-8080}"
READY_TIMEOUT=300

die() { echo "[serve] error: $*" >&2; exit 2; }

PRESET="${1:-}"
DRY_RUN=0
[[ "${2:-}" == "--dry-run" ]] && DRY_RUN=1
case "$PRESET" in
  fast|long|max) ;;
  *) die "unknown preset '$PRESET' (expected fast|long|max)" ;;
esac

[[ -f "$PRESETS_FILE" ]] || die "presets file not found: $PRESETS_FILE"
# shellcheck source=/dev/null
source "$PRESETS_FILE"

P="${PRESET^^}"
get() {
  local var="${P}_$1"
  [[ -n "${!var:-}" ]] || die "$var not set in $PRESETS_FILE"
  echo "${!var}"
}
CTX="$(get CTX)"
KV="$(get KV)"
N_CPU_MOE="${N_CPU_MOE_OVERRIDE:-$(get N_CPU_MOE)}"
MTP_N="${MTP_N_OVERRIDE:-$(get MTP_N)}"
MOE_CACHE_MIB="${MOE_CACHE_MIB_OVERRIDE:-$(get MOE_CACHE_MIB)}"
for v in CTX N_CPU_MOE MTP_N MOE_CACHE_MIB; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || die "$v must be a non-negative integer, got '${!v}'"
done

[[ "$MODEL" == /* ]] || MODEL="$ROOT/$MODEL"
[[ "$MMPROJ" == /* ]] || MMPROJ="$ROOT/$MMPROJ"
[[ -f "$MODEL" ]] || die "model file not found: $MODEL (run scripts/download.sh)"
[[ -f "$MMPROJ" ]] || die "mmproj file not found: $MMPROJ (run scripts/download.sh)"

ARGS=(
  -m "$MODEL" --mmproj "$MMPROJ"
  -ngl 99 --n-cpu-moe "$N_CPU_MOE"
  -ot "per_layer_token_embd=CPU" --no-mmap
  -c "$CTX" -ctk "$KV" -ctv "$KV"
  -fa on --jinja
  --temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.0
  --host 127.0.0.1 --port "$PORT"
  --api-key-file "$KEY_FILE"
  --metrics
)
if ((MTP_N > 0)); then ARGS+=(--spec-type draft-mtp --spec-draft-n-max "$MTP_N"); fi
if ((MOE_CACHE_MIB > 0)); then ARGS+=(--moe-cache-mib "$MOE_CACHE_MIB"); fi

if ((DRY_RUN)); then
  printf '%q ' "$LLAMA_SERVER" "${ARGS[@]}"
  echo
  exit 0
fi

[[ -x "$LLAMA_SERVER" ]] || die "llama-server not found: $LLAMA_SERVER (run scripts/setup.sh)"
[[ -s "$KEY_FILE" ]] || die "API key not found: $KEY_FILE (run scripts/setup.sh)"

LOG="$(mktemp -t llm-serve.XXXXXX)"
echo "[serve] preset=$PRESET ctx=$CTX kv=$KV n_cpu_moe=$N_CPU_MOE mtp=$MTP_N moe_cache=$MOE_CACHE_MIB log=$LOG"
"$LLAMA_SERVER" "${ARGS[@]}" > >(tee "$LOG") 2>&1 &
PID=$!
trap 'kill "$PID" 2>/dev/null; wait "$PID" 2>/dev/null; rm -f "$LOG"; exit 143' TERM INT

oom_hint() {
  if grep -qiE "out of memory|cudaMalloc failed|failed to allocate" "$LOG"; then
    echo "[serve] CUDA out of memory with preset '$PRESET' (n_cpu_moe=$N_CPU_MOE, mtp=$MTP_N)." >&2
    echo "[serve] Raise ${P}_N_CPU_MOE or lower ${P}_MTP_N in $PRESETS_FILE, or use a smaller preset." >&2
  fi
}

for ((i = 0; i < READY_TIMEOUT; i++)); do
  if ! kill -0 "$PID" 2>/dev/null; then
    set +e; wait "$PID"; rc=$?; set -e
    oom_hint
    echo "[serve] llama-server exited during load (rc=$rc)" >&2
    exit "$rc"
  fi
  if curl -sf "http://127.0.0.1:$PORT/health" >/dev/null; then
    echo "[serve] ready on http://127.0.0.1:$PORT/v1"
    break
  fi
  sleep 1
done
if ((i >= READY_TIMEOUT)); then
  echo "[serve] not ready after ${READY_TIMEOUT}s, stopping" >&2
  kill "$PID"; wait "$PID" || true
  exit 1
fi

set +e; wait "$PID"; rc=$?; set -e
oom_hint
exit "$rc"
