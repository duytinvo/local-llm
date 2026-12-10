#!/usr/bin/env bash
# Publish the local server to the tailnet only (HTTPS) via `tailscale serve`.
# Usage: expose.sh          -> enable
#        expose.sh --off    -> disable
set -euo pipefail
PORT="${LLM_PORT:-8080}"

command -v tailscale >/dev/null || { echo "tailscale not installed: run scripts/setup.sh" >&2; exit 2; }
if ! tailscale status >/dev/null 2>&1; then
  echo "Tailscale is not logged in: run 'sudo tailscale up --operator=\$USER'" >&2
  exit 2
fi

if [[ "${1:-}" == "--off" ]]; then
  tailscale serve reset  # note: clears every `tailscale serve` config on this host
  echo "tailnet exposure removed"
  exit 0
fi

tailscale serve --bg --https=443 "http://127.0.0.1:$PORT"
tailscale serve status
DNS="$(tailscale status --json | python3 -c 'import sys,json;print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
echo "OpenAI base URL on the tailnet: https://$DNS/v1"
