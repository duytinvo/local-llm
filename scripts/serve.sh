#!/usr/bin/env bash
# Launch llama-server with a named preset.
# Usage: serve.sh <fast|long|max> [--dry-run]
# Env overrides: PRESETS_FILE, LLAMA_SERVER, LLM_KEY_FILE, LLM_PORT,
#                LLM_PARALLEL (slots; each keeps the preset ctx), N_CPU_MOE_OVERRIDE, MTP_N_OVERRIDE, MOE_CACHE_MIB_OVERRIDE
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
(($# <= 2)) || die "too many arguments (usage: serve.sh <fast|long|max> [--dry-run])"
case "${2:-}" in
  "") ;;
  --dry-run) DRY_RUN=1 ;;
  *) die "unknown option '$2' (expected --dry-run)" ;;
esac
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
  [[ "${!v}" =~ ^(0|[1-9][0-9]*)$ ]] || die "$v must be a non-negative integer, got '${!v}'"
done

PARALLEL="${LLM_PARALLEL:-}"
if [[ -n "$PARALLEL" ]]; then
  [[ "$PARALLEL" =~ ^[1-9][0-9]*$ ]] || die "LLM_PARALLEL must be a positive integer, got '$PARALLEL'"
fi

[[ -n "${MODEL:-}" ]] || die "MODEL not set in $PRESETS_FILE"
[[ -n "${MMPROJ:-}" ]] || die "MMPROJ not set in $PRESETS_FILE"
[[ "$MODEL" == /* ]] || MODEL="$ROOT/$MODEL"
[[ "$MMPROJ" == /* ]] || MMPROJ="$ROOT/$MMPROJ"
[[ -f "$MODEL" ]] || die "model file not found: $MODEL (run scripts/download.sh)"
[[ -f "$MMPROJ" ]] || die "mmproj file not found: $MMPROJ (run scripts/download.sh)"

ARGS=(
  -m "$MODEL" --mmproj "$MMPROJ"
  -ngl 99 --n-cpu-moe "$N_CPU_MOE"
  -ot "per_layer_token_embd=CPU" --load-mode none --lazy-mode off
  -c "$CTX" -ctk "$KV" -ctv "$KV"
  -fa on --jinja
  --temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.0
  --host 127.0.0.1 --port "$PORT"
  --api-key-file "$KEY_FILE"
  --metrics
)
if [[ -n "$PARALLEL" ]]; then
  if ((PARALLEL > 1)); then
    # Shared KV pool of N*ctx, each slot capped at the preset ctx.
    for i in "${!ARGS[@]}"; do
      if [[ "${ARGS[i]}" == "-c" ]]; then ARGS[i+1]=$((CTX * PARALLEL)); fi
    done
    ARGS+=(-np "$PARALLEL" --kv-unified --kv-unified-per-slot "$CTX")
  else
    ARGS+=(-np 1)
  fi
fi
if ((MTP_N > 0)); then ARGS+=(--spec-type draft-mtp --spec-draft-n-max "$MTP_N"); fi
if ((MOE_CACHE_MIB > 0)); then ARGS+=(--moe-cache-mib "$MOE_CACHE_MIB"); fi

if ((DRY_RUN)); then
  printf '%q ' "$LLAMA_SERVER" "${ARGS[@]}"
  echo
  exit 0
fi

[[ -x "$LLAMA_SERVER" ]] || die "llama-server not found: $LLAMA_SERVER (run scripts/setup.sh)"
[[ -s "$KEY_FILE" ]] || die "API key not found: $KEY_FILE (run scripts/setup.sh)"

if curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$PORT/health"; then
  die "port $PORT already serving (stop the llm service first)"
fi

LOG=""
PID=""
TEE=""
trap 'rm -f "$LOG"' EXIT

# On TERM/INT: stop llama-server, let tee drain, exit 128+signo.
# (systemd/killpg may already have signalled llama-server; a second TERM
# just makes it exit immediately, which still frees the port.)
on_signal() {
  local code=$1
  trap '' TERM INT
  if [[ -n "$PID" ]]; then
    kill -TERM "$PID" 2>/dev/null || true
    wait "$PID" 2>/dev/null || true
  fi
  if [[ -n "$TEE" ]]; then wait "$TEE" 2>/dev/null || true; fi
  exit "$code"
}
trap 'on_signal 143' TERM
trap 'on_signal 130' INT

# Logs of runs that were SIGKILLed (EXIT trap skipped). Only one serve.sh can hold
# the port, which was checked above.
rm -f "${TMPDIR:-/tmp}"/llm-serve.* 2>/dev/null || true
LOG="$(mktemp -t llm-serve.XXXXXX)"
echo "[serve] preset=$PRESET ctx=$CTX kv=$KV n_cpu_moe=$N_CPU_MOE mtp=$MTP_N moe_cache=$MOE_CACHE_MIB"
# Pass all output through to stdout (journald under systemd); keep only the error lines
# oom_hint looks for in $LOG, so it stays small for the service's whole lifetime.
# (A bash loop, not awk: mawk block-buffers its input, which delays every line.)
filter_log() {
  local line
  while IFS= read -r line || [[ -n "$line" ]]; do
    printf '%s\n' "$line"
    if [[ "${line,,}" =~ out\ of\ memory|cudamalloc\ failed|failed\ to\ allocate ]]; then
      printf '%s\n' "$line" >> "$LOG"
    fi
  done
}
exec {OUT}> >(filter_log)
TEE=$!
"$LLAMA_SERVER" "${ARGS[@]}" >&"$OUT" 2>&1 {OUT}>&- &
PID=$!
exec {OUT}>&-

# Reap llama-server, then tee (so $LOG is complete); sets rc.
reap() {
  set +e
  wait "$PID"; rc=$?
  wait "$TEE"
  set -e
}

oom_hint() {
  if grep -qiE "out of memory|cudaMalloc failed|failed to allocate" "$LOG"; then
    echo "[serve] CUDA out of memory with preset '$PRESET' (n_cpu_moe=$N_CPU_MOE, mtp=$MTP_N)." >&2
    echo "[serve] Raise ${P}_N_CPU_MOE or lower ${P}_MTP_N in $PRESETS_FILE, or use a smaller preset." >&2
  fi
}

for ((i = 0; i < READY_TIMEOUT; i++)); do
  if ! kill -0 "$PID" 2>/dev/null; then
    reap
    oom_hint
    echo "[serve] llama-server exited during load (rc=$rc)" >&2
    exit "$rc"
  fi
  if curl -sf --max-time 2 "http://127.0.0.1:$PORT/health" >/dev/null; then
    echo "[serve] ready on http://127.0.0.1:$PORT/v1"
    break
  fi
  sleep 1
done
if ((i >= READY_TIMEOUT)); then
  echo "[serve] not ready after ${READY_TIMEOUT}s, stopping" >&2
  kill "$PID" 2>/dev/null || true
  reap
  exit 1
fi

reap
oom_hint
exit "$rc"
