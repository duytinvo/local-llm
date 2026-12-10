# Shared helpers for serve_llm.sh, llm_engine.sh and install_service.sh. Sourced, not run.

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

# render_unit TEMPLATE ROOT: print TEMPLATE with every @ROOT@ replaced by ROOT, byte for byte
# (no sed, so '|', '&' or '\' in ROOT are taken literally).
render_unit() {
  local tmpl=""
  IFS= read -r -d '' tmpl < "$1" || true
  printf '%s' "${tmpl//@ROOT@/"$2"}"
}
