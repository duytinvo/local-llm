#!/usr/bin/env bash
# Could Ollama replace Strata on the 3090? The one command. Linux/bash 5.
# Usage: engine_compare.sh [--only cfg,...] [--runs 3] [--skip-live]   (arguments go to engine_compare.py)
#   1. Refuses (exit 2, llm untouched) unless `serve_llm.sh --dry-run` accepts the llm config,
#      the Ollama binary and the merged GGUF exist (scripts/setup_ollama.sh).
#   2. Stops llm under a restore trap (EXIT, INT, TERM): whatever happens, the engine the run
#      started is stopped, llm is started again with its effective config (config/llm.env +
#      config/llm.local.env) and we wait for its /health (and "loaded": true when it runs Strata).
#   3. engine_compare.py runs the configs one at a time on 127.0.0.1:8081/8082/11434 and writes
#      bench/results/engine-compare-summary.md.
# Exit: engine_compare.py's status (0 completed, 1 run error, 130 signal); 2 refused; 3 if llm did
# not come back healthy.
# Env (tests): ENGINE_COMPARE_PY (command for engine_compare.py), SYSTEMCTL, HEALTH_URL,
#   ENGINE_COMPARE_RESTORE_TIMEOUT (default 600 s), OLLAMA_ENV_FILE (default config/ollama.env),
#   OLLAMA_BIN, LLM_ENV_FILE / LLM_LOCAL_ENV_FILE, PRESETS_FILE / STRATA_PRESETS_FILE (serve_llm.sh).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -n "${ENGINE_COMPARE_PY:-}" ]]; then
  RUN=("$ENGINE_COMPARE_PY")
else
  RUN=("$ROOT/.venv/bin/python" "$ROOT/scripts/engine_compare.py")
fi
SYSTEMCTL="${SYSTEMCTL:-systemctl}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8080/health}"
RESTORE_TIMEOUT="${ENGINE_COMPARE_RESTORE_TIMEOUT:-600}"
OLLAMA_ENV_FILE="${OLLAMA_ENV_FILE:-$ROOT/config/ollama.env}"
# engine_compare.py's own cleanup, worst case ~300 s: `ollama stop` (120 s), TERM wait (60 s),
# then strata_eval's port and GPU waits (60 s each). Margin on top.
PY_STOP_WAIT=360

say() { echo "[engine_compare] $*"; }
refuse() { echo "[engine_compare] refusing: $*" >&2; exit 2; }
cd "$ROOT"

# shellcheck source=lib_llm.sh
source "$ROOT/scripts/lib_llm.sh"
LLM_ENV_FILE="${LLM_ENV_FILE:-$ROOT/config/llm.env}"
llm_cfg_files

# The restore starts llm as configured: refuse a config it could not start.
if ! dry="$("$ROOT/scripts/serve_llm.sh" --dry-run 2>&1)"; then
  refuse "the llm config does not start (serve_llm.sh --dry-run failed): $dry"
fi
engine="$(llm_cfg ENGINE)"
WAIT_LOADED=0
[[ "$engine" == "strata" ]] && WAIT_LOADED=1

# repo_path P: P with a leading ~ expanded, relative to the repo root unless absolute.
repo_path() {
  local p="$1"
  [[ "$p" == "~/"* ]] && p="$HOME/${p#\~/}"
  if [[ "$p" == /* ]]; then echo "$p"; else echo "$ROOT/$p"; fi
}
[[ -f "$OLLAMA_ENV_FILE" ]] || refuse "Ollama config not found: $OLLAMA_ENV_FILE"
if [[ -n "${OLLAMA_BIN:-}" ]]; then
  ollama="$OLLAMA_BIN"
else
  odir="$(kv_get "$OLLAMA_ENV_FILE" OLLAMA_DIR)"
  odir="${odir//<ver>/$(kv_get "$OLLAMA_ENV_FILE" OLLAMA_VERSION)}"
  ollama="$(repo_path "$odir")/bin/ollama"
fi
[[ -x "$ollama" ]] || refuse "ollama not found at $ollama (run scripts/setup_ollama.sh)"
gguf="$(kv_get "$OLLAMA_ENV_FILE" OLLAMA_MODEL_FILE)"
[[ -n "$gguf" && -f "$(repo_path "$gguf")" ]] \
  || refuse "merged GGUF not found: ${gguf:-OLLAMA_MODEL_FILE unset} (run scripts/setup_ollama.sh)"

say "This takes the 3090's llm service (and the tailnet endpoint) offline for the whole run."
say "If this script dies without restoring it, run:"
say "    systemctl --user start llm"

PIDFILE="$(mktemp -t engine-compare-pid.XXXXXX)"  # engine_compare.py writes the engine's PID here
export ENGINE_COMPARE_PIDFILE="$PIDFILE"
PYPID=""
RESTORED=0

# wait_gone PID SECONDS: true once PID has exited.
wait_gone() {
  local i
  for ((i = 0; i < $2; i++)); do
    kill -0 "$1" 2>/dev/null || return 0
    sleep 1
  done
  ! kill -0 "$1" 2>/dev/null
}

llm_healthy() {
  local body
  body="$(curl -sf --max-time 2 "$HEALTH_URL" 2>/dev/null)" || return 1
  ((WAIT_LOADED)) || return 0
  [[ "$body" =~ \"loaded\"[[:space:]]*:[[:space:]]*true ]]
}

restore() {
  ((RESTORED)) && return 0
  RESTORED=1
  trap '' INT TERM  # the restore itself must not be cut short
  set +e
  if [[ -n "$PYPID" ]] && kill -0 "$PYPID" 2>/dev/null; then
    say "stopping engine_compare.py (it stops the engine it started)"
    kill -TERM "$PYPID" 2>/dev/null
    wait_gone "$PYPID" "$PY_STOP_WAIT" || kill -KILL "$PYPID" 2>/dev/null
  fi
  # An engine left behind (engine_compare.py killed or hung): TERM its leader, then kill its group
  # (the group holds whatever it spawned: llama-server, Strata's engine, Ollama's runner).
  local epid
  epid="$(cat "$PIDFILE" 2>/dev/null)"
  if [[ "$epid" =~ ^[0-9]+$ ]]; then
    if kill -0 "$epid" 2>/dev/null; then
      say "stopping the engine left behind (pid $epid)"
      kill -TERM "$epid" 2>/dev/null
      wait_gone "$epid" 60 || true
    fi
    if kill -0 -- "-$epid" 2>/dev/null; then
      say "killing what is left of the engine process group $epid"
      kill -KILL -- "-$epid" 2>/dev/null
    fi
  fi
  rm -f "$PIDFILE"
  say "restoring: systemctl --user start llm (ENGINE=${engine:-?})"
  "$SYSTEMCTL" --user start llm
  local i
  for ((i = 0; i < RESTORE_TIMEOUT; i++)); do
    if llm_healthy; then
      say "llm is back: $HEALTH_URL = 200$( ((WAIT_LOADED)) && echo ', loaded')"
      return 0
    fi
    sleep 1
  done
  {
    echo "################################################################################"
    echo "[engine_compare] llm is NOT healthy after ${RESTORE_TIMEOUT}s: the 3090 endpoint is DOWN."
    echo "[engine_compare] Check: systemctl --user status llm; journalctl --user -u llm -n 50"
    echo "################################################################################"
  } >&2
  return 1
}

on_exit() {
  local rc=$?
  restore || rc=3
  exit "$rc"
}
on_signal() {
  local rc=$1
  restore || rc=3  # llm not back: that outranks the signal
  exit "$rc"
}
trap on_exit EXIT
trap 'on_signal 130' INT
trap 'on_signal 143' TERM

say "stopping llm"
"$SYSTEMCTL" --user stop llm

# In the background, so that INT/TERM run the trap at once instead of after it exits.
"${RUN[@]}" "$@" &
PYPID=$!
rc=0
wait "$PYPID" || rc=$?
PYPID=""
exit "$rc"
