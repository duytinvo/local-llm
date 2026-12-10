# Shared helpers for serve_llm.sh, llm_engine.sh, install_service.sh and strata_eval.sh.
# Sourced, not run.

# kv_get FILE KEY: last KEY=VALUE in FILE (comments/blank lines ignored, CR and
# surrounding whitespace stripped); empty output if absent or the file is missing.
# Files are parsed, never sourced.
kv_get() {
  local file="$1" key="$2" line k v out=""
  [[ -f "$file" ]] || return 0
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

# The llm service's engine choice: config/llm.env (tracked, the deployed default), overridden key
# by key by config/llm.local.env (git-ignored, written by llm_engine.sh). LLM_ENV_FILE and
# LLM_LOCAL_ENV_FILE override the paths; the local file defaults to llm.local.env beside
# LLM_ENV_FILE, so a test that points LLM_ENV_FILE at a temp dir never reads the repo's override.
llm_cfg_files() {
  LLM_ENV_FILE="${LLM_ENV_FILE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/config/llm.env}"
  LLM_LOCAL_ENV_FILE="${LLM_LOCAL_ENV_FILE:-$(dirname "$LLM_ENV_FILE")/llm.local.env}"
}

# llm_cfg KEY: effective KEY (llm.local.env's value if set there, else llm.env's; empty if neither).
# Call llm_cfg_files first.
llm_cfg() {
  local v
  v="$(kv_get "$LLM_LOCAL_ENV_FILE" "$1")"
  [[ -n "$v" ]] || v="$(kv_get "$LLM_ENV_FILE" "$1")"
  printf '%s' "$v"
}

# render_unit TEMPLATE ROOT: print TEMPLATE with every @ROOT@ replaced by ROOT, byte for byte
# (no sed, so '|', '&' or '\' in ROOT are taken literally).
render_unit() {
  local tmpl=""
  IFS= read -r -d '' tmpl < "$1" || true
  printf '%s' "${tmpl//@ROOT@/"$2"}"
}
