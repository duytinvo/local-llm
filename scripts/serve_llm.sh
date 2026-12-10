#!/usr/bin/env bash
# Entry point of the llm systemd service: pick the engine from config/llm.env (tracked default),
# overridden per key by config/llm.local.env (git-ignored, written by llm_engine.sh).
# Usage: serve_llm.sh [--dry-run]
# Env overrides: LLM_ENV_FILE, LLM_LOCAL_ENV_FILE (default: llm.local.env beside LLM_ENV_FILE),
# STRATA_PRESETS_FILE, PRESETS_FILE (llama.cpp presets), SERVE_SCRIPTS_DIR (where
# serve.sh/serve_strata.sh live; for tests)
# Keys: ENGINE=llama.cpp|strata, PRESET=<name> (strata: defaults to
# STRATA_DEFAULT_PRESET from the presets file). Files are parsed as plain
# KEY=VALUE (no quotes), never sourced. Exit 2 on config errors, including a missing
# llm.env (unless llm.local.env sets both ENGINE and PRESET).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STRATA_PRESETS_FILE="${STRATA_PRESETS_FILE:-$ROOT/config/strata.presets.env}"
PRESETS_FILE="${PRESETS_FILE:-$ROOT/config/presets.env}"
SCRIPTS="${SERVE_SCRIPTS_DIR:-$ROOT/scripts}"

die() { echo "[serve_llm] error: $*" >&2; exit 2; }

DRY_RUN=0
case "${1:-}" in
  "") ;;
  --dry-run) DRY_RUN=1 ;;
  *) die "unknown option '$1' (usage: serve_llm.sh [--dry-run])" ;;
esac
(($# <= 1)) || die "too many arguments"

# kv_get, llm_cfg (shared with llm_engine.sh, strata_eval.sh)
# shellcheck source=lib_llm.sh
source "$ROOT/scripts/lib_llm.sh"
LLM_ENV_FILE="${LLM_ENV_FILE:-$ROOT/config/llm.env}"
llm_cfg_files

if [[ ! -f "$LLM_ENV_FILE" ]] && [[ -z "$(kv_get "$LLM_LOCAL_ENV_FILE" ENGINE)" \
      || -z "$(kv_get "$LLM_LOCAL_ENV_FILE" PRESET)" ]]; then
  die "llm env file not found: $LLM_ENV_FILE"
fi
ENGINE="$(llm_cfg ENGINE)"
PRESET="$(llm_cfg PRESET)"

case "$ENGINE" in
  llama.cpp)
    PRESET="${PRESET:-fast}"
    [[ "$PRESET" =~ ^[A-Za-z0-9_]+$ ]] || die "bad preset name '$PRESET'"
    [[ -f "$PRESETS_FILE" ]] || die "presets file not found: $PRESETS_FILE"
    [[ -n "$(kv_get "$PRESETS_FILE" "${PRESET^^}_CTX")" ]] || die "unknown llama.cpp preset '$PRESET' (${PRESET^^}_CTX not in $PRESETS_FILE)"
    CMD=("$SCRIPTS/serve.sh" "$PRESET")
    ;;
  strata)
    [[ -f "$STRATA_PRESETS_FILE" ]] || die "strata presets file not found: $STRATA_PRESETS_FILE (run strata_eval.sh)"
    [[ -n "$PRESET" ]] || PRESET="$(kv_get "$STRATA_PRESETS_FILE" STRATA_DEFAULT_PRESET)"
    [[ -n "$PRESET" ]] || die "no PRESET in $LLM_ENV_FILE or $LLM_LOCAL_ENV_FILE and no STRATA_DEFAULT_PRESET in $STRATA_PRESETS_FILE"
    [[ "$PRESET" =~ ^[A-Za-z0-9_]+$ ]] || die "bad preset name '$PRESET'"
    CTX_VAR="STRATA_${PRESET^^}_CTX"
    CTX="$(kv_get "$STRATA_PRESETS_FILE" "$CTX_VAR")"
    [[ -n "$CTX" ]] || die "$CTX_VAR not set in $STRATA_PRESETS_FILE (preset '$PRESET')"
    QUANT="$(kv_get "$STRATA_PRESETS_FILE" STRATA_QUANT)"
    SPEC="$(kv_get "$STRATA_PRESETS_FILE" STRATA_SPEC)"
    MINP="$(kv_get "$STRATA_PRESETS_FILE" STRATA_SPEC_MIN_P)"
    [[ -n "$QUANT" ]] || die "STRATA_QUANT not set in $STRATA_PRESETS_FILE"
    [[ -n "$SPEC" ]] || die "STRATA_SPEC not set in $STRATA_PRESETS_FILE"
    [[ -n "$MINP" ]] || die "STRATA_SPEC_MIN_P not set in $STRATA_PRESETS_FILE"
    [[ "$CTX" =~ ^[1-9][0-9]*$ ]] || die "$CTX_VAR must be a positive integer, got '$CTX'"
    [[ "$SPEC" =~ ^[1-9][0-9]*$ ]] || die "STRATA_SPEC must be a positive integer, got '$SPEC'"
    [[ "$MINP" =~ ^[0-9]+(\.[0-9]+)?$ || "$MINP" =~ ^\.[0-9]+$ ]] || die "STRATA_SPEC_MIN_P must be a decimal, got '$MINP'"
    CMD=("$SCRIPTS/serve_strata.sh" "$QUANT" --ctx "$CTX" --spec "$SPEC" --spec-min-p "$MINP" --service)
    ;;
  *) die "unknown ENGINE '$ENGINE' in $LLM_ENV_FILE / $LLM_LOCAL_ENV_FILE (expected llama.cpp|strata)" ;;
esac

if ((DRY_RUN)); then
  echo "${CMD[*]}"
  exit 0
fi
exec "${CMD[@]}"
