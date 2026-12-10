#!/usr/bin/env bash
# Mac setup: venv deps, llama.cpp Metal build, API key, models, GPU limit, Tailscale.
# Idempotent, bash 3.2-safe, never runs sudo (prints the commands instead).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.local/bin:$PATH"  # arm64 uv; never /usr/local/bin

LLAMA_REF="${LLAMA_REF:-master}"
GIT="${GIT:-/Library/Developer/CommandLineTools/usr/bin/git}"
PY=".venv/bin/python"
KEY_DIR="$HOME/.config/local-llm"
TODO=""

say() { echo "[setup] $*"; }
todo() { TODO="${TODO}  - $*"$'\n'; }

say "step 1: check platform (arm64) and Command Line Tools git"
if [ "$(uname -m)" != "arm64" ]; then
  echo "[setup] ERROR: this setup is for Apple silicon (arm64); got $(uname -m)." >&2
  exit 1
fi
if [ ! -x "$GIT" ]; then
  echo "[setup] ERROR: git not found at $GIT. Install Command Line Tools: xcode-select --install" >&2
  exit 1
fi

say "step 2: venv and Python dependencies"
if [ ! -x "$PY" ]; then
  uv venv --python cpython-3.12-macos-aarch64-none .venv
fi
uv pip install --python "$PY" -r requirements.txt cmake

say "step 3: llama.cpp Metal build (ref: $LLAMA_REF)"
if [ ! -d llama.cpp/.git ]; then
  "$GIT" clone https://github.com/ggml-org/llama.cpp llama.cpp
else
  "$GIT" -C llama.cpp fetch --tags origin
fi
"$GIT" -C llama.cpp checkout "$LLAMA_REF"
if "$GIT" -C llama.cpp symbolic-ref -q HEAD >/dev/null 2>&1; then
  "$GIT" -C llama.cpp pull --ff-only origin "$LLAMA_REF" || true
fi
(
  cd llama.cpp
  # Some Command Line Tools installs leave a stale partial usr/include/c++/v1
  # that shadows the SDK's libc++ (<mutex> not found). Detect and work around.
  CXXFLAGS_EXTRA=""
  if ! printf '#include <mutex>\nint main(){}\n' | c++ -x c++ -fsyntax-only - >/dev/null 2>&1; then
    SDK="$(xcrun --show-sdk-path)"
    CXXFLAGS_EXTRA="-nostdinc++ -isystem $SDK/usr/include/c++/v1"
    echo "[setup] CLT libc++ headers shadowed; using SDK libc++ via CMAKE_CXX_FLAGS"
  fi
  "$ROOT/.venv/bin/cmake" -B build -DGGML_METAL=ON -DCMAKE_BUILD_TYPE=Release \
    ${CXXFLAGS_EXTRA:+-DCMAKE_CXX_FLAGS="$CXXFLAGS_EXTRA"}
  "$ROOT/.venv/bin/cmake" --build build -j --target llama-server
)
LLAMA_SERVER="llama.cpp/build/bin/llama-server" scripts/check_flags.sh

say "step 4: API key in $KEY_DIR"
mkdir -p "$KEY_DIR"
chmod 700 "$KEY_DIR"
if [ ! -s "$KEY_DIR/key" ]; then
  # Generate into a temp file (umask 077 => 0600 from creation), then move into place,
  # so a failed generation never leaves an empty key behind.
  KEY_TMP="$KEY_DIR/key.tmp.$$"
  if ! ( umask 077; "$PY" -c 'import secrets;print(secrets.token_urlsafe(32))' > "$KEY_TMP" ); then
    rm -f "$KEY_TMP"
    echo "[setup] ERROR: key generation failed" >&2
    exit 1
  fi
  chmod 600 "$KEY_TMP"
  mv -f "$KEY_TMP" "$KEY_DIR/key"
  say "generated a new key. Copy it to the Linux box before running its setup.sh:"
  echo "  scp ~/.config/local-llm/key <linux-host>:.config/local-llm/key"
  todo "copy the API key to the Linux box (scp line above)"
else
  say "key already exists, leaving it alone"
fi

say "step 5: model files for config/presets.mac.env"
# The quant and mmproj come from the preset the router actually loads.
if ! SPEC="$("$PY" -m router.presets download-spec)"; then
  echo "[setup] ERROR: cannot read MODEL/MMPROJ from config/presets.mac.env (see above)" >&2
  exit 1
fi
QUANT="${SPEC%% *}"
MMPROJ="${SPEC#* }"
MODEL_DIR="models/qwen4-35b-a3b/$QUANT"
say "preset model: $QUANT, mmproj: $MMPROJ"
mkdir -p "$MODEL_DIR"
for f in models/Qwen4-35B-A3B-"$QUANT"-0000?-of-0000?.gguf; do
  [ -e "$f" ] || continue
  if [ -e "$MODEL_DIR/$(basename "$f")" ]; then
    say "skipping $f: $MODEL_DIR/$(basename "$f") already exists (not overwriting)"
    continue
  fi
  say "moving $f -> $MODEL_DIR/"
  mv -n "$f" "$MODEL_DIR/"
done
if ! scripts/download.sh --quant "$QUANT" --mmproj "$MMPROJ" --verify-only; then
  say "model files for the preset are missing or incomplete (not fatal)"
  todo "fetch the preset's model: scripts/download.sh --quant $QUANT --mmproj $MMPROJ"
fi

say "step 5b: Strata (the router's local engine; llama.cpp is the fallback)"
STRATA="$HOME/.local/bin/strata"
STRATA_OK=1
if [ ! -x "$STRATA" ]; then
  STRATA_TMP="$(mktemp -d)"
  if curl -fsSL --connect-timeout 15 --max-time 120 \
       -o "$STRATA_TMP/install.sh" \
       https://github.com/Niko1221/Strata/releases/latest/download/install.sh \
     && sh "$STRATA_TMP/install.sh"; then
    say "installed Strata"
  else
    STRATA_OK=0
    say "Strata install failed (not fatal: the router falls back to llama.cpp)"
    todo "install Strata: https://github.com/Niko1221/Strata/releases/latest/download/install.sh"
  fi
  rm -rf "$STRATA_TMP"
fi
if [ "$STRATA_OK" = 1 ]; then
  if ! "$PY" -m router.strata fetch-mmproj "$MODEL_DIR"; then
    todo "fetch Strata's picture reader: $PY -m router.strata fetch-mmproj $MODEL_DIR"
  fi
  if ! STRATA_WHY="$("$PY" -m router.strata check 2>&1)"; then
    say "Strata profile: $STRATA_WHY"
    # Never load Strata beside the router's running engine (two engines do not fit in
    # memory), nor rewrite the prepared files a running Strata uses.
    LOCAL_PORT="$("$PY" -c 'from router.config import load_config; print(load_config().local_port)' 2>/dev/null || echo 8081)"
    LOCAL_PID="$(head -n 1 logs/local-server.pid 2>/dev/null || true)"
    if curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$LOCAL_PORT/health" \
       || { [ -n "$LOCAL_PID" ] && kill -0 "$LOCAL_PID" 2>/dev/null; }; then
      say "the router's local engine is running (port $LOCAL_PORT); not preparing Strata beside it"
      todo "stop the router's local engine first (e.g. stop the router service), then re-run scripts/setup_mac.sh"
    else
      say "preparing the Strata profile (a short launch, then stop)"
      STRATA_MODEL="$(printf '%s' "$QUANT" | tr '[:upper:]' '[:lower:]')"
      if MAX_CTX="$("$PY" -c 'from router.presets import load_preset, ROOT; print(load_preset(ROOT / "config" / "presets.mac.env", "max").ctx)')" \
         && "$STRATA" launch --model "$STRATA_MODEL" --family qwen4-35b-a3b \
              --model-path "$ROOT/$MODEL_DIR" --context "$MAX_CTX" --kv int8 \
              --vision gpu --mtp on --effort off --tune skip --access local \
              --port "${STRATA_PREP_PORT:-8092}" --no-api-key --no-tui --yes; then
        "$STRATA" launch --stop || true
        if ! "$PY" -m router.strata generate --model-dir "$ROOT/$MODEL_DIR"; then
          todo "generate the Strata profile: $PY -m router.strata generate --model-dir $ROOT/$MODEL_DIR"
        fi
      else
        "$STRATA" launch --stop >/dev/null 2>&1 || true
        todo "prepare Strata: strata launch (see step 5b in scripts/setup_mac.sh), then router.strata generate"
      fi
    fi
  else
    say "Strata profile is current"
  fi
  "$PY" -m router.strata scrub-keys || todo "scrub stored keys: $PY -m router.strata scrub-keys"
  say "Strata $("$STRATA" --version 2>&1 || true)"
fi

say "step 6: GPU wired-memory limit"
if ! "$PY" scripts/gpu_limit.py check; then
  todo "raise the GPU wired limit (sudo commands printed above)"
fi

say "step 7: Tailscale"
TS=""
if command -v tailscale >/dev/null 2>&1; then
  TS="$(command -v tailscale)"
elif [ -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ]; then
  TS="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
fi
if [ -z "$TS" ]; then
  say "Tailscale not found. Install the macOS app (https://tailscale.com/download/mac) and log in."
  todo "install Tailscale and log in"
elif ! "$TS" status >/dev/null 2>&1; then
  say "Tailscale is installed but not logged in or not running. Open the app and log in."
  todo "log in to Tailscale"
else
  say "Tailscale is up"
fi

say "step 8: summary"
if [ -z "$TODO" ]; then
  say "nothing left to do manually"
else
  say "left to do manually:"
  printf '%s' "$TODO"
fi
