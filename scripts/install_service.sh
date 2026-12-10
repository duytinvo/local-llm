#!/usr/bin/env bash
# Install and start the llm user service; enable linger so it starts at boot.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"
sed "s|@ROOT@|$ROOT|g" "$ROOT/systemd/llm.service" > "$UNIT_DIR/llm.service"
systemctl --user daemon-reload
systemctl --user enable --now llm.service
loginctl enable-linger "$USER"
echo "installed: $UNIT_DIR/llm.service   logs: journalctl --user -u llm -f"
