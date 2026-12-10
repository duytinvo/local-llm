#!/usr/bin/env bash
# Strata evaluation (sub-project 1c): the one command. Linux/bash 5.
# Usage: strata_eval.sh [--rebaseline] [--only S1,S2,...] [--skip-sweep]   (S5, 192K: --only S5 --skip-sweep)
#   1. With llm.service still up: llama.cpp quality baseline on 8080 (strata_eval.py --phase baseline).
#   2. Stops llm.service under a restore trap (EXIT, INT, TERM): whatever happens, Strata is stopped
#      and llm.service is started again, and we wait for its /health.
#   3. strata_eval.py --phase strata: sweep, runs S1-S4 on 127.0.0.1:8081, summary
#      (bench/results/strata-summary.md; S5 writes bench/results/strata-192k-summary.md instead).
# Env: STRATA_EVAL_PY (command for strata_eval.py; tests), STRATA_RESTORE_TIMEOUT (default 300 s),
#      LLM_ENV_FILE, LLM_LOCAL_ENV_FILE (default config/llm.env, config/llm.local.env; the eval
#      refuses unless the effective ENGINE is llama.cpp, exit 2).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -n "${STRATA_EVAL_PY:-}" ]]; then
  EVAL=("$STRATA_EVAL_PY")
else
  EVAL=("$ROOT/.venv/bin/python" "$ROOT/scripts/strata_eval.py")
fi
RESTORE_TIMEOUT="${STRATA_RESTORE_TIMEOUT:-300}"
PY_STOP_WAIT=200  # strata_eval.py's own cleanup: up to 60 s TERM wait, then port and GPU waits
HEALTH_URL="http://127.0.0.1:8080/health"

say() { echo "[strata_eval] $*"; }
cd "$ROOT"

# The eval needs llama.cpp behind llm (its baseline, and the restore below starts llm as configured).
# The effective ENGINE (config/llm.env, overridden by config/llm.local.env, which llm_engine.sh
# writes), read with serve_llm.sh's llm_cfg so both agree. Neither file means llama.cpp.
# shellcheck source=lib_llm.sh
source "$ROOT/scripts/lib_llm.sh"
LLM_ENV_FILE="${LLM_ENV_FILE:-$ROOT/config/llm.env}"
llm_cfg_files
if [[ -f "$LLM_ENV_FILE" || -f "$LLM_LOCAL_ENV_FILE" ]]; then
  engine="$(llm_cfg ENGINE)"
  engine="${engine//\"/}"
  engine="${engine//\'/}"
  if [[ "$engine" != "llama.cpp" ]]; then
    echo "[strata_eval] llm runs ENGINE=${engine:-?} ($LLM_ENV_FILE, $LLM_LOCAL_ENV_FILE); the eval needs llama.cpp." >&2
    echo "[strata_eval] switch to llama.cpp first: scripts/llm_engine.sh llama.cpp fast" >&2
    exit 2
  fi
fi

say "This takes the 3090's llm service offline. If this script dies without restoring it, run:"
say "    systemctl --user start llm"

# Phase 1, llm still up. A failure here stops the evaluation before anything goes offline.
"${EVAL[@]}" --phase baseline "$@"

PIDFILE="$(mktemp -t strata-eval-pid.XXXXXX)"  # strata_eval.py writes the serve script's PID here
export STRATA_EVAL_PIDFILE="$PIDFILE"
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

restore() {
  ((RESTORED)) && return 0
  RESTORED=1
  trap '' INT TERM  # the restore itself must not be cut short
  set +e
  if [[ -n "$PYPID" ]] && kill -0 "$PYPID" 2>/dev/null; then
    say "stopping strata_eval.py (it stops Strata)"
    kill -TERM "$PYPID" 2>/dev/null
    wait_gone "$PYPID" "$PY_STOP_WAIT" || kill -KILL "$PYPID" 2>/dev/null
  fi
  # Strata left behind (strata_eval.py killed or hung): TERM the serve script, then kill its group.
  local spid
  spid="$(cat "$PIDFILE" 2>/dev/null)"
  if [[ "$spid" =~ ^[0-9]+$ ]]; then
    if kill -0 "$spid" 2>/dev/null; then
      say "stopping the Strata server left behind (pid $spid)"
      kill -TERM "$spid" 2>/dev/null
      wait_gone "$spid" 60 || true
    fi
    # The serve script may be gone while its group (the engine, the vision reader) lives on.
    if kill -0 -- "-$spid" 2>/dev/null; then
      say "killing what is left of the Strata process group $spid"
      kill -KILL -- "-$spid" 2>/dev/null
    fi
  fi
  rm -f "$PIDFILE"
  say "restoring: systemctl --user start llm"
  systemctl --user start llm
  local i
  for ((i = 0; i < RESTORE_TIMEOUT; i++)); do
    if curl -sf --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
      say "llm is back: $HEALTH_URL = 200"
      return 0
    fi
    sleep 1
  done
  {
    echo "################################################################################"
    echo "[strata_eval] llm.service is NOT healthy after ${RESTORE_TIMEOUT}s: the 3090 endpoint is DOWN."
    echo "[strata_eval] Check: systemctl --user status llm; journalctl --user -u llm -n 50"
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
  restore || true
  exit "$1"
}
trap on_exit EXIT
trap 'on_signal 130' INT
trap 'on_signal 143' TERM

say "stopping llm.service"
systemctl --user stop llm

# Phase 2 in the background, so that INT/TERM run the trap at once instead of after it exits.
"${EVAL[@]}" --phase strata "$@" &
PYPID=$!
rc=0
wait "$PYPID" || rc=$?
PYPID=""
exit "$rc"
