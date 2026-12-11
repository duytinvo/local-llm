#!/usr/bin/env bash
# Verify llama-server supports the flags this design relies on.
# Exit 0 if all required flags exist (optional ones may be absent), 1 otherwise.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LLAMA_SERVER="${LLAMA_SERVER:-$ROOT/llama.cpp/build/bin/llama-server}"

REQUIRED=(--override-tensor --load-mode --lazy-mode --n-cpu-moe --spec-type draft-mtp
          --spec-draft-n-max --flash-attn --jinja --mmproj --api-key-file --metrics
          --parallel --kv-unified --kv-unified-per-slot)
OPTIONAL=(--moe-cache-mib --reasoning)

HELP="$("$LLAMA_SERVER" --help 2>&1 || true)"
missing=0
for f in "${REQUIRED[@]}"; do
  if grep -qF -- "$f" <<<"$HELP"; then
    echo "ok        $f"
  else
    echo "MISSING   $f (required)"
    missing=1
  fi
done
for f in "${OPTIONAL[@]}"; do
  if grep -qF -- "$f" <<<"$HELP"; then
    echo "ok        $f (optional)"
  else
    echo "absent    $f (optional, feature skipped)"
  fi
done
if ((missing)); then
  echo "Required flags missing: update llama.cpp (LLAMA_REF=master scripts/setup.sh)."
fi
exit "$missing"
