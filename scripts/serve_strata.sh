#!/usr/bin/env bash
# Serve one Strata quant (upstream Strata's OpenAI-compatible HTTP front) on 127.0.0.1:8081.
# Usage: serve_strata.sh <UD-IQ4_XS|UD-IQ3_XXS> [--ctx N] [--spec N] [--spec-min-p X] [--service] [--dry-run]
# Env overrides: STRATA_ENV_FILE, LLM_KEY_FILE, STRATA_PYTHON; STRATA_PORT, STRATA_LOG_DIR,
# STRATA_WATCHDOG_S, STRATA_WATCHDOG_POLL_S, STRATA_STOP_TIMEOUT_S and STRATA_READY_TIMEOUT_S
# (default 900 s, a wall-clock deadline for the load; tests).
# Port 8081, not 8080: tailscale serve proxies 8080, so the Mac router sees the 3090 as down
# instead of silently being served by an engine under test.
# --service (the llm systemd unit, via serve_llm.sh): port 8080, log logs/strata-service.log, and an
# engine watchdog. Strata's front stays up when its engine dies (/health says "loaded": false), so
# once loaded, if the engine stays unloaded for STRATA_WATCHDOG_S (default 30 s) the script stops the
# front (SIGKILL after STRATA_STOP_TIMEOUT_S, default 60 s, if it hangs) and exits 3 for
# Restart=always. Exit 2 (config errors) is the unit's RestartPreventExitStatus; a busy port and a
# front that exits are not config errors, so they exit 1.
# The API key reaches the server as STRATA_API_KEY in its environment: never argv, never the run config.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${STRATA_ENV_FILE:-$ROOT/config/strata.env}"
KEY_FILE="${LLM_KEY_FILE:-$HOME/.config/local-llm/key}"
PY="${STRATA_PYTHON:-$ROOT/.venv/bin/python}"
LOG_DIR="${STRATA_LOG_DIR:-$ROOT/logs}"

die() { echo "[serve_strata] error: $*" >&2; exit 2; }
usage="usage: serve_strata.sh <UD-IQ4_XS|UD-IQ3_XXS> [--ctx N] [--spec N] [--spec-min-p X] [--service] [--dry-run]"

QUANT="${1:-}"
case "$QUANT" in
  UD-IQ4_XS|UD-IQ3_XXS) shift ;;
  *) die "unknown quant '$QUANT' ($usage)" ;;
esac
# Defaults: 32K (= llama.cpp's fast preset); --spec / --spec-min-p as in Strata issue #7832.
CTX=32768
SPEC=4
SPEC_MIN_P=0.35
DRY_RUN=0
SERVICE=0
while (($#)); do
  case "$1" in
    --ctx|--spec|--spec-min-p)
      (($# >= 2)) || die "$1 needs a value"
      case "$1" in
        --ctx) CTX="$2" ;;
        --spec) SPEC="$2" ;;
        --spec-min-p) SPEC_MIN_P="$2" ;;
      esac
      shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --service) SERVICE=1; shift ;;
    *) die "unknown option '$1' ($usage)" ;;
  esac
done
[[ "$CTX" =~ ^[1-9][0-9]*$ ]] || die "--ctx must be a positive integer, got '$CTX'"
# A native pack needs --spec >= 2 even without MTP.
[[ "$SPEC" =~ ^[1-9][0-9]*$ ]] && ((SPEC >= 2)) || die "--spec must be an integer >= 2, got '$SPEC'"
[[ "$SPEC_MIN_P" =~ ^(0(\.[0-9]+)?|1(\.0+)?)$ ]] || die "--spec-min-p must be a number in 0..1, got '$SPEC_MIN_P'"
if ((SERVICE)); then PORT="${STRATA_PORT:-8080}"; else PORT="${STRATA_PORT:-8081}"; fi
[[ "$PORT" =~ ^[1-9][0-9]*$ ]] || die "STRATA_PORT must be a port number, got '$PORT'"
((SERVICE)) || [[ "$PORT" != 8080 ]] || die "port 8080 belongs to the llm service; Strata uses 8081"
WATCHDOG_S="${STRATA_WATCHDOG_S:-30}"
WATCHDOG_POLL_S="${STRATA_WATCHDOG_POLL_S:-5}"
STOP_TIMEOUT_S="${STRATA_STOP_TIMEOUT_S:-60}"
READY_TIMEOUT_S="${STRATA_READY_TIMEOUT_S:-900}"  # a cold start reads ~30 GB of GGUF
# Seconds, fractions allowed (tests); > 0. The watchdog values only matter with --service.
check_seconds() {
  [[ "${!1}" =~ ^[0-9]+(\.[0-9]+)?$ && "${!1}" =~ [1-9] ]] \
    || die "STRATA_$1 must be a number of seconds > 0, got '${!1}'"
}
check_seconds STOP_TIMEOUT_S
check_seconds READY_TIMEOUT_S
if ((SERVICE)); then check_seconds WATCHDOG_S; check_seconds WATCHDOG_POLL_S; fi

[[ -f "$ENV_FILE" ]] || die "Strata config not found: $ENV_FILE"
# shellcheck source=/dev/null
source "$ENV_FILE"
abs() { if [[ "$1" == /* ]]; then echo "$1"; else echo "$ROOT/$1"; fi; }
for v in STRATA_BIN STRATA_VISION_BIN STRATA_HTTP STRATA_MODELS; do
  [[ -n "${!v:-}" ]] || die "$v not set in $ENV_FILE"
done
BIN="$(abs "$STRATA_BIN")"
VISION_BIN="$(abs "$STRATA_VISION_BIN")"
HTTP="$(abs "$STRATA_HTTP")"
GGUF_SRC="$(abs "${STRATA_GGUF_SRC:-models/qwen4-35b-a3b}")"
MMPROJ="$(abs "${STRATA_MMPROJ:-$GGUF_SRC/mmproj-F16.gguf}")"
PACK="$(abs "$STRATA_MODELS")/$QUANT"
PLE="$GGUF_SRC/$QUANT/Qwen4-35B-A3B-$QUANT-00002-of-00002.gguf"

[[ -f "$PACK/.done" ]] || die "no finished pack for $QUANT in $PACK (run scripts/setup_strata.sh)"
[[ -f "$PLE" ]] || die "PLE shard not found: $PLE (run scripts/download.sh --quant $QUANT)"
[[ -f "$MMPROJ" ]] || die "mmproj not found: $MMPROJ (run scripts/download.sh)"

read -ra MTP_FLAGS <<<"${STRATA_MTP_FLAGS:-}"
ENGINE_ARGS=(
  --pack "$PACK"
  --native "$PACK/trunk40.gguf" --native-dense-gguf "$PACK/trunk40.gguf"
  --ple-gguf "$PLE"
  --expert-profile "$PACK/expert-profile-40x256.bin" --expert-cache auto
  --prefill 4096 --vram-reserve-mib 512
  --max-context "$CTX" --kv int8
  --mtp "$PACK/mtp-rt" --spec "$SPEC" --spec-min-p "$SPEC_MIN_P" "${MTP_FLAGS[@]}"
  --vision  # the reader itself is the run config's "vision" section, on the CPU
)
VISION_THREADS=$(( $(nproc) / 2 ))
if ((SERVICE)); then LOG_FILE="$LOG_DIR/strata-service.log"; else LOG_FILE="$LOG_DIR/strata-$QUANT-$CTX.log"; fi
SERVER_ARGS=(--engine strata --host 127.0.0.1 --port "$PORT")

# The run config the HTTP front reads (keys: see Strata's docs/QWEN4_35B.md §3 and §9). The front starts the
# engine with --serve and starts the vision reader (on the CPU) from the "vision" section.
write_run_config() {
  "$PY" - "$1" "$BIN" "$PACK/tokenizer" "qwen4-35b-a3b-$QUANT" "$LOG_FILE" "$ROOT" \
    "$VISION_BIN" "$MMPROJ" "$PACK/trunk40.gguf" "$VISION_THREADS" "${ENGINE_ARGS[@]}" <<'EOF'
import json, sys
out, exe, tok, name, log, cwd, vexe, mmproj, vmodel, threads, *args = sys.argv[1:]
cfg = {"exe": exe, "args": args, "cwd": cwd, "tokenizer": tok, "model_name": name, "log": log,
       "host": "127.0.0.1",
       "vision": {"exe": vexe, "mmproj": mmproj, "model": vmodel, "gpu": False, "max_tokens": 300,
                  "threads": int(threads)}}
with open(out, "w") as f:
    json.dump(cfg, f, indent=1)
EOF
}

if ((DRY_RUN)); then
  printf 'STRATA_API_KEY=<read from %s> ' "$KEY_FILE"
  printf '%q ' "$PY" "$HTTP" "${SERVER_ARGS[@]}" --config
  echo "<0600 run config>"
  printf '%q ' engine: "$BIN" --serve "${ENGINE_ARGS[@]}"
  echo
  echo "vision: $VISION_BIN --mmproj $MMPROJ (CPU, $VISION_THREADS threads); log: $LOG_FILE"
  exit 0
fi

[[ -x "$PY" ]] || die "python not found: $PY (create .venv, see README)"

# Refuse a port that is taken (e.g. a Strata server left over from an aborted run).
if ! "$PY" -c 'import socket, sys
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("127.0.0.1", int(sys.argv[1])))' "$PORT" 2>/dev/null; then
  msg="127.0.0.1:$PORT is already in use (a Strata server left running? stop it first)"
  # In service mode an old server may still be exiting: exit 1 so systemd retries after RestartSec.
  if ((SERVICE)); then echo "[serve_strata] error: $msg" >&2; exit 1; fi
  die "$msg"
fi

[[ -x "$BIN" ]] || die "Strata engine not found: $BIN (run scripts/setup_strata.sh)"
[[ -x "$VISION_BIN" ]] || die "strata-vision not found: $VISION_BIN (run scripts/setup_strata.sh)"
[[ -f "$HTTP" ]] || die "Strata HTTP front not found: $HTTP (run scripts/setup_strata.sh)"
[[ -s "$KEY_FILE" ]] || die "API key not found: $KEY_FILE (run scripts/setup.sh)"
KEY="$(<"$KEY_FILE")"
KEY="${KEY//[[:space:]]/}"
[[ -n "$KEY" ]] || die "API key file is empty: $KEY_FILE"

mkdir -p "$LOG_DIR"
CFG=""
PID=""
TEE=""
NAP=""
trap 'rm -f "$CFG"' EXIT

# Stop the HTTP front with exactly one TERM (it stops the engine and the vision reader; a second
# TERM makes Strata hard-kill them), wait for it, then let the log writer drain.
# With a timeout (the watchdog; no systemd stop timeout applies there), a front that has not exited
# by then is SIGKILLed and the log writer is not waited for (the engine may still hold its pipe;
# systemd kills what is left of the unit once this script exits).
stop_front() {
  local timeout_us=${1:-} start
  trap '' TERM INT
  if [[ -n "$NAP" ]]; then kill "$NAP" 2>/dev/null || true; fi
  if [[ -n "$PID" ]]; then
    kill -TERM "$PID" 2>/dev/null || true
    if [[ -n "$timeout_us" ]]; then
      start="$(now_us)"
      while kill -0 "$PID" 2>/dev/null && (($(now_us) - start < timeout_us)); do sleep 0.1; done
      if kill -0 "$PID" 2>/dev/null; then
        echo "[serve_strata] the Strata server did not stop in ${STOP_TIMEOUT_S}s: killing it" >&2 || true
        kill -KILL "$PID" 2>/dev/null || true
        wait "$PID" 2>/dev/null || true
        return
      fi
    fi
    wait "$PID" 2>/dev/null || true
  fi
  if [[ -n "$TEE" ]]; then wait "$TEE" 2>/dev/null || true; fi
}
# On TERM/INT: stop the front, exit 128+signo. With systemd's KillMode=mixed only this script gets
# the TERM; a killpg has already signalled every process in the group. While the log writer and
# the front are being launched (PID not yet known), the signal is held and handled right after.
LAUNCHING=0
PENDING_SIG=""
on_signal() {
  if ((LAUNCHING)); then PENDING_SIG=$1; return; fi
  stop_front
  exit "$1"
}
trap 'on_signal 143' TERM
trap 'on_signal 130' INT

# Run configs of SIGKILLed runs (EXIT trap skipped); only one server can hold the port, checked above.
rm -f "${TMPDIR:-/tmp}"/strata-run.* 2>/dev/null || true
CFG="$(mktemp -t strata-run.XXXXXX)"  # mode 0600
write_run_config "$CFG"

{
  echo "=== $(date -Is) serve_strata.sh $QUANT ctx=$CTX spec=$SPEC spec_min_p=$SPEC_MIN_P port=$PORT"
  printf '%q ' engine: "$BIN" --serve "${ENGINE_ARGS[@]}"
  echo
} >>"$LOG_FILE"
echo "[serve_strata] quant=$QUANT ctx=$CTX kv=int8 spec=$SPEC spec_min_p=$SPEC_MIN_P log=$LOG_FILE"

# Every output line goes to stdout and is appended to the log, line by line (a bash loop, not
# awk or tee -a: those block-buffer, and a killed run would lose its last lines). It ignores
# TERM/INT, so a killpg cannot cut off the server's shutdown lines; it ends at EOF.
copy_to_log() {
  local line
  trap '' TERM INT
  while IFS= read -r line || [[ -n "$line" ]]; do
    printf '%s\n' "$line"
    printf '%s\n' "$line" >>"$LOG_FILE"
  done
}
LAUNCHING=1
exec {OUT}> >(copy_to_log)
TEE=$!
STRATA_API_KEY="$KEY" PYTHONUNBUFFERED=1 "$PY" "$HTTP" "${SERVER_ARGS[@]}" --config "$CFG" \
  >&"$OUT" 2>&1 {OUT}>&- &
PID=$!
exec {OUT}>&-
LAUNCHING=0
if [[ -n "$PENDING_SIG" ]]; then on_signal "$PENDING_SIG"; fi
unset KEY

# Reap the HTTP front, then the log writer (so the log is complete); sets rc. During load the
# front's status passes through (2 = a config error, which stops systemd's restart loop). In
# service mode a front that exits while serving must be restarted, so rc is then never 0 or 2.
SERVING=0
reap() {
  set +e
  wait "$PID"; rc=$?
  wait "$TEE"
  set -e
  if ((SERVICE && SERVING)) && ((rc == 0 || rc == 2)); then rc=1; fi
}

# Sleep in the background, so a TERM is handled at once instead of after the sleep.
nap() {
  sleep "$1" &
  NAP=$!
  wait "$NAP" || true
  NAP=""
}

# Service mode is ready when the engine is loaded, not just when the front answers.
ready() {
  if ((SERVICE)); then engine_loaded; else curl -sf --max-time 2 "http://127.0.0.1:$PORT/health" >/dev/null; fi
}
# True when /health answers with JSON whose "loaded" is true. No answer, a curl error or a body
# that is not JSON all count as not loaded.
engine_loaded() {
  local body
  body="$(curl -sf --max-time 2 "http://127.0.0.1:$PORT/health" 2>/dev/null)" || return 1
  "$PY" -c 'import json, sys
try:
    ok = json.loads(sys.argv[1]).get("loaded") is True
except Exception:
    ok = False
sys.exit(0 if ok else 1)' "$body"
}
now_us() { echo "${EPOCHREALTIME//[!0-9]/}"; }  # microseconds; the separator follows the locale
to_us() { "$PY" -c 'import sys; print(int(float(sys.argv[1]) * 1e6))' "$1"; }

# Wall clock, not a poll count: a slow /health poll (up to 2 s each) must not stretch the deadline.
ready_deadline_us=$(($(now_us) + $(to_us "$READY_TIMEOUT_S")))
while true; do
  if ! kill -0 "$PID" 2>/dev/null; then
    reap
    echo "[serve_strata] the Strata server exited during load (rc=$rc); see $LOG_FILE" >&2
    exit "$rc"
  fi
  if ready; then
    echo "[serve_strata] ready on http://127.0.0.1:$PORT/v1"
    break
  fi
  if (($(now_us) >= ready_deadline_us)); then
    echo "[serve_strata] not ready after ${READY_TIMEOUT_S}s, stopping" >&2 || true
    stop_front "$(to_us "$STOP_TIMEOUT_S")"
    exit 1
  fi
  nap 1
done

if ((!SERVICE)); then
  reap
  exit "$rc"
fi

# Engine watchdog: the engine has loaded once; from here a poll is bad when it is not loaded,
# unanswered or not JSON. Bad polls lasting STRATA_WATCHDOG_S without a good one end the run.
SERVING=1
window_us="$(to_us "$WATCHDOG_S")"
bad_since=""
while kill -0 "$PID" 2>/dev/null; do
  if engine_loaded; then
    bad_since=""
  elif [[ -z "$bad_since" ]]; then
    bad_since="$(now_us)"
  elif (($(now_us) - bad_since >= window_us)); then
    msg="[serve_strata] engine not loaded for ${WATCHDOG_S}s: exiting for systemd to restart"
    echo "$msg" >&2 || true
    echo "=== $(date -Is) $msg" 2>/dev/null >>"$LOG_FILE" || true
    stop_front "$(to_us "$STOP_TIMEOUT_S")"
    exit 3
  fi
  nap "$WATCHDOG_POLL_S"
done
reap
echo "[serve_strata] the Strata server exited (rc=$rc); see $LOG_FILE" >&2 || true
exit "$rc"
