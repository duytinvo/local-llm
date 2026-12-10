#!/usr/bin/env bash
# Idempotent setup: apt deps, CUDA toolkit 13.0 (driver untouched), Tailscale,
# Python venv, llama.cpp CUDA build for RTX 3090 (sm_86), API key.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CUDA_PKG="cuda-toolkit-13-0"
CUDA_HOME="/usr/local/cuda-13.0"
LLAMA_DIR="$ROOT/llama.cpp"
LLAMA_REF="${LLAMA_REF:-master}"
KEY_FILE="${LLM_KEY_FILE:-$HOME/.config/local-llm/key}"

step() { printf '\n==> %s\n' "$*"; }

step "System packages"
PKGS=(build-essential cmake ninja-build git curl libssl-dev openssl)
missing=()
for p in "${PKGS[@]}"; do dpkg -s "$p" &>/dev/null || missing+=("$p"); done
if ((${#missing[@]})); then
  sudo apt-get update
  sudo apt-get install -y "${missing[@]}"
else
  echo "all present"
fi

step "CUDA toolkit ($CUDA_PKG)"
if [[ ! -x "$CUDA_HOME/bin/nvcc" ]]; then
  if ! dpkg -s cuda-keyring &>/dev/null; then
    tmp="$(mktemp -d)"
    curl -fsSL -o "$tmp/cuda-keyring.deb" \
      https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2404/x86_64/cuda-keyring_1.1-1_all.deb
    sudo dpkg -i "$tmp/cuda-keyring.deb"
    sudo apt-get update
  fi
  sudo apt-get install -y "$CUDA_PKG"
fi
"$CUDA_HOME/bin/nvcc" --version | tail -1

step "Tailscale"
if ! command -v tailscale &>/dev/null; then
  curl -fsSL https://pkgs.tailscale.com/stable/ubuntu/noble.noarmor.gpg \
    | sudo tee /usr/share/keyrings/tailscale-archive-keyring.gpg >/dev/null
  curl -fsSL https://pkgs.tailscale.com/stable/ubuntu/noble.tailscale-keyring.list \
    | sudo tee /etc/apt/sources.list.d/tailscale.list >/dev/null
  sudo apt-get update
  sudo apt-get install -y tailscale
fi
tailscale version | head -1

step "Python venv"
[[ -x "$ROOT/.venv/bin/python" ]] || python3 -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/pip" install -q -r "$ROOT/requirements.txt"
echo "ok"

step "llama.cpp ($LLAMA_REF)"
if [[ ! -d "$LLAMA_DIR/.git" ]]; then
  git clone https://github.com/ggml-org/llama.cpp "$LLAMA_DIR"
fi
git -C "$LLAMA_DIR" fetch --quiet origin
git -C "$LLAMA_DIR" checkout --quiet "$LLAMA_REF"
if [[ "$LLAMA_REF" == "master" ]]; then git -C "$LLAMA_DIR" pull --quiet --ff-only; fi
export PATH="$CUDA_HOME/bin:$PATH"
cmake -S "$LLAMA_DIR" -B "$LLAMA_DIR/build" -G Ninja \
  -DCMAKE_BUILD_TYPE=Release \
  -DGGML_CUDA=ON \
  -DCMAKE_CUDA_ARCHITECTURES=86 \
  -DLLAMA_CURL=OFF
cmake --build "$LLAMA_DIR/build" --target llama-server llama-bench llama-cli
echo "llama.cpp commit: $(git -C "$LLAMA_DIR" rev-parse --short HEAD)"

step "API key"
if [[ ! -s "$KEY_FILE" ]]; then
  mkdir -p "$(dirname "$KEY_FILE")"
  (umask 077; openssl rand -hex 32 > "$KEY_FILE")
  echo "created $KEY_FILE"
else
  echo "exists: $KEY_FILE"
fi
chmod 600 "$KEY_FILE"

step "Done. If Tailscale is not logged in yet: sudo tailscale up --operator=\$USER"
