#!/usr/bin/env bash
# Switch the llm service between engines, roll back, or show its state.
# Usage:
#   llm_engine.sh                         status: engine=… preset=… active=… health=… loaded=…
#   llm_engine.sh <strata|llama.cpp> [preset]
#       default preset: strata -> STRATA_DEFAULT_PRESET, llama.cpp -> fast.
#       Writes config/llm.local.env (git-ignored; overrides the tracked default config/llm.env,
#       which it never touches) after validating the result with serve_llm.sh --dry-run,
#       reinstalls the unit if it differs from systemd/llm.service, restarts llm and waits until
#       it is usable (llama.cpp: /health 200; strata: /health 200 and "loaded": true).
# Exit: 0 ready (or status), 1 restart failed / not ready in time, 2 bad arguments or config.
# Rollback: scripts/llm_engine.sh llama.cpp fast
# Env overrides (tests): LLM_ENV_FILE, LLM_LOCAL_ENV_FILE (default: llm.local.env beside
# LLM_ENV_FILE), STRATA_PRESETS_FILE, PRESETS_FILE, UNIT_DIR,
# LLM_HEALTH_URL, LLM_READY_TIMEOUT_S (600), LLM_POLL_S (2), LLM_PYTHON.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export STRATA_PRESETS_FILE="${STRATA_PRESETS_FILE:-$ROOT/config/strata.presets.env}"
export PRESETS_FILE="${PRESETS_FILE:-$ROOT/config/presets.env}"
UNIT_DIR="${UNIT_DIR:-$HOME/.config/systemd/user}"
UNIT_TEMPLATE="$ROOT/systemd/llm.service"
HEALTH_URL="${LLM_HEALTH_URL:-http://127.0.0.1:8080/health}"
TIMEOUT="${LLM_READY_TIMEOUT_S:-600}"
POLL="${LLM_POLL_S:-2}"
PY="${LLM_PYTHON:-$ROOT/.venv/bin/python}"
ROLLBACK="scripts/llm_engine.sh llama.cpp fast"

die() { echo "[llm_engine] error: $*" >&2; exit 2; }
say() { echo "[llm_engine] $*"; }

[[ "$TIMEOUT" =~ ^[1-9][0-9]*$ ]] || die "LLM_READY_TIMEOUT_S must be a positive integer, got '$TIMEOUT'"
[[ "$POLL" =~ ^[0-9]+(\.[0-9]+)?$ ]] || die "LLM_POLL_S must be a number, got '$POLL'"

# kv_get, llm_cfg, render_unit (shared with serve_llm.sh, install_service.sh, strata_eval.sh)
# shellcheck source=lib_llm.sh
source "$ROOT/scripts/lib_llm.sh"
LLM_ENV_FILE="${LLM_ENV_FILE:-$ROOT/config/llm.env}"
llm_cfg_files
export LLM_ENV_FILE LLM_LOCAL_ENV_FILE
LOCAL="$LLM_LOCAL_ENV_FILE"

# Effective engine and preset (strata with no PRESET: the presets file's default).
current() {
  CUR_ENGINE="$(llm_cfg ENGINE)"
  CUR_PRESET="$(llm_cfg PRESET)"
  if [[ -z "$CUR_PRESET" ]]; then
    case "$CUR_ENGINE" in
      llama.cpp) CUR_PRESET=fast ;;
      strata) CUR_PRESET="$(kv_get "$STRATA_PRESETS_FILE" STRATA_DEFAULT_PRESET)" ;;
    esac
  fi
}

# probe: sets HEALTH (HTTP code, 000 when no answer) and LOADED (true|false|n/a: the JSON
# body's "loaded" when it is a boolean; n/a when absent or the body is not JSON).
probe() {
  local out body
  out="$(curl -s --max-time 5 -w '\n%{http_code}' "$HEALTH_URL" 2>/dev/null)" || true
  HEALTH="${out##*$'\n'}"
  [[ "$HEALTH" =~ ^[0-9]{3}$ ]] || HEALTH=000
  body=""
  [[ "$out" == *$'\n'* ]] && body="${out%$'\n'*}"
  LOADED="$("$PY" -c 'import json, sys
try:
    v = json.loads(sys.argv[1]).get("loaded")
except Exception:
    v = None
print("true" if v is True else "false" if v is False else "n/a")' "$body" 2>/dev/null)" || LOADED=n/a
}

service_state() { systemctl --user is-active llm 2>/dev/null || true; }

if (($# == 0)); then
  current
  probe
  echo "engine=${CUR_ENGINE:-?} preset=${CUR_PRESET:-?} active=$(service_state) health=$HEALTH loaded=$LOADED"
  exit 0
fi

(($# <= 2)) || die "too many arguments (usage: llm_engine.sh [<strata|llama.cpp> [preset]])"
ENGINE="$1"
PRESET="${2:-}"
case "$ENGINE" in
  llama.cpp) PRESET="${PRESET:-fast}" ;;
  strata)
    [[ -n "$PRESET" ]] || PRESET="$(kv_get "$STRATA_PRESETS_FILE" STRATA_DEFAULT_PRESET)"
    [[ -n "$PRESET" ]] || die "no preset given and no STRATA_DEFAULT_PRESET in $STRATA_PRESETS_FILE"
    ;;
  *) die "unknown engine '$ENGINE' (expected strata|llama.cpp)" ;;
esac
[[ "$PRESET" =~ ^[A-Za-z0-9_]+$ ]] || die "bad preset name '$PRESET'"
# Strata readiness needs python to parse /health; without it the wait would time out silently.
if [[ "$ENGINE" == strata && ! -x "$PY" ]]; then
  die "python not found: $PY (needed to read Strata's /health; create .venv, see README)"
fi

# Validate the effective config with a candidate llm.local.env (serve_llm.sh --dry-run); only then
# move it into place. config/llm.env is never written.
ENV_DIR="$(dirname "$LOCAL")"
TMP_ENV="$(mktemp "$ENV_DIR/.llm.local.env.XXXXXX")" || die "cannot write in $ENV_DIR"
TMP_UNIT=""
cleanup() { rm -f "$TMP_ENV" ${TMP_UNIT:+"$TMP_UNIT"}; }
trap cleanup EXIT
printf 'ENGINE=%s\nPRESET=%s\n' "$ENGINE" "$PRESET" > "$TMP_ENV"
if ! CMD="$(LLM_LOCAL_ENV_FILE="$TMP_ENV" "$ROOT/scripts/serve_llm.sh" --dry-run 2>&1)"; then
  echo "$CMD" >&2
  die "invalid engine/preset '$ENGINE $PRESET'; $LOCAL unchanged"
fi

current
if [[ "$CUR_ENGINE" == "$ENGINE" && "$CUR_PRESET" == "$PRESET" ]]; then
  say "$ENGINE $PRESET already configured; restarting"
fi

fail() {
  echo "[llm_engine] $*" >&2
  echo "[llm_engine] roll back with: $ROLLBACK" >&2
  echo "[llm_engine] last 20 log lines (journalctl --user -u llm):" >&2
  journalctl --user -u llm -n 20 --no-pager >&2 2>/dev/null || echo "(could not read the journal)" >&2
  exit 1
}

# Reinstall the unit when the installed copy differs from the rendered template (rendered like
# install_service.sh). Done before llm.local.env moves, so a failure here leaves the config untouched.
mkdir -p "$UNIT_DIR" || fail "cannot create $UNIT_DIR; $LOCAL unchanged"
TMP_UNIT="$(mktemp "$UNIT_DIR/.llm.service.XXXXXX")" || fail "cannot write in $UNIT_DIR; $LOCAL unchanged"
render_unit "$UNIT_TEMPLATE" "$ROOT" > "$TMP_UNIT" || fail "cannot render $UNIT_TEMPLATE; $LOCAL unchanged"
if ! cmp -s "$TMP_UNIT" "$UNIT_DIR/llm.service"; then
  chmod 0644 "$TMP_UNIT"
  mv -f "$TMP_UNIT" "$UNIT_DIR/llm.service" || fail "cannot install the unit; $LOCAL unchanged"
  say "unit updated: $UNIT_DIR/llm.service"
  systemctl --user daemon-reload || fail "systemctl --user daemon-reload failed; $LOCAL unchanged"
fi

chmod 0644 "$TMP_ENV"
mv -f "$TMP_ENV" "$LOCAL" || fail "cannot write $LOCAL"
say "config: ENGINE=$ENGINE PRESET=$PRESET in $LOCAL -> $CMD"

systemctl --user restart llm || fail "systemctl --user restart llm failed"
say "restarted llm; waiting up to ${TIMEOUT}s for $HEALTH_URL"

START=$SECONDS
while :; do
  probe
  if [[ "$HEALTH" == 200 ]] && [[ "$ENGINE" != strata || "$LOADED" == true ]]; then
    say "ready: engine=$ENGINE preset=$PRESET after $((SECONDS - START))s"
    exit 0
  fi
  STATE="$(service_state)"
  [[ "$STATE" == failed ]] && fail "llm service failed (health=$HEALTH loaded=$LOADED)"
  ((SECONDS - START < TIMEOUT)) || fail "not ready after ${TIMEOUT}s (health=$HEALTH loaded=$LOADED active=$STATE)"
  sleep "$POLL"
done
