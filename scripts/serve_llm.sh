#!/usr/bin/env bash
# Entry point of the llm systemd service: pick the engine from config/llm.env.
# Usage: serve_llm.sh [--dry-run]
# Env overrides: LLM_ENV_FILE, STRATA_PRESETS_FILE, PRESETS_FILE (llama.cpp
# presets), SERVE_SCRIPTS_DIR (where serve.sh/serve_strata.sh live; for tests)
# llm.env keys: ENGINE=llama.cpp|strata, PRESET=<name> (strata: defaults to
# STRATA_DEFAULT_PRESET from the presets file). Files are parsed as plain
# KEY=VALUE (no quotes), never sourced. Exit 2 on config errors.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LLM_ENV_FILE="${LLM_ENV_FILE:-$ROOT/config/llm.env}"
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

# kv_get FILE KEY: last KEY=VALUE in FILE (comments/blank lines ignored, CR and
# surrounding whitespace stripped); empty output if absent.
kv_get() {
  local file="$1" key="$2" line k v out=""
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line//$'\r'/}"
    line="${line#"${line%%[![:space:]]*}"}"
    [[ -z "$line" || "$line" == \#* || "$line" != *=* ]] && continue
    k="${line%%=*}"; v="${line#*=}"
    k="${k%"${k##*[![:space:]]}"}"
    v="${v#"${v%%[![:space:]]*}"}"; v="${v%"${v##*[![:space:]]}"}"
    [[ "$k" == "$key" ]] && out="$v"
  done < "$file"
  printf '%s' "$out"
}

[[ -f "$LLM_ENV_FILE" ]] || die "llm env file not found: $LLM_ENV_FILE"
ENGINE="$(kv_get "$LLM_ENV_FILE" ENGINE)"
PRESET="$(kv_get "$LLM_ENV_FILE" PRESET)"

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
    [[ -n "$PRESET" ]] || die "no PRESET in $LLM_ENV_FILE and no STRATA_DEFAULT_PRESET in $STRATA_PRESETS_FILE"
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
  *) die "unknown ENGINE '$ENGINE' in $LLM_ENV_FILE (expected llama.cpp|strata)" ;;
esac

if ((DRY_RUN)); then
  echo "${CMD[*]}"
  exit 0
fi
exec "${CMD[@]}"
