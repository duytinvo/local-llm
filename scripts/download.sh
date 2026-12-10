#!/usr/bin/env bash
# Download + verify the model; re-running resumes. Usage: download.sh [--quant Q] [--verify-only]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Xet transfers stalled on this network (~4 KB/s vs ~1 MB/s over plain HTTPS).
export HF_HUB_DISABLE_XET="${HF_HUB_DISABLE_XET:-1}"
exec "$ROOT/.venv/bin/python" "$ROOT/scripts/models.py" "$@"
