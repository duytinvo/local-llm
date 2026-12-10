#!/usr/bin/env bash
# Download + verify the model; re-running resumes. Usage: download.sh [--quant Q] [--verify-only]
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec "$ROOT/.venv/bin/python" "$ROOT/scripts/models.py" "$@"
