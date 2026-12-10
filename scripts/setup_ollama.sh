#!/usr/bin/env bash
# Pinned Ollama install in user space (no system service) plus the merged GGUF Ollama needs.
# Idempotent. Linux/bash 5. Reads config/ollama.env (OLLAMA_VERSION, OLLAMA_ARCHIVE,
# OLLAMA_SHA256, OLLAMA_DIR with <ver>, OLLAMA_MODEL_FILE).
#   1. Download the archive, verify SHA256 (mismatch: exit 2, nothing unpacked), unpack to OLLAMA_DIR.
#   2. Build llama-gguf-split unless llama.cpp/build/bin/llama-gguf-split exists.
#   3. Merge the two UD-IQ4_XS parts into OLLAMA_MODEL_FILE via a temp name + rename.
# Env (tests): OLLAMA_ENV_FILE, OLLAMA_URL, CURL, GGUF_SPLIT, MODEL_PARTS_DIR.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${OLLAMA_ENV_FILE:-$ROOT/config/ollama.env}"
CURL="${CURL:-curl}"
PARTS_DIR="${MODEL_PARTS_DIR:-$ROOT/models/qwen4-35b-a3b/UD-IQ4_XS}"

say() { printf '==> %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit "${2:-1}"; }

cfg() { sed -n "s/^$1=//p" "$ENV_FILE" | tail -n1; }
[[ -f "$ENV_FILE" ]] || die "missing $ENV_FILE"
VERSION="$(cfg OLLAMA_VERSION)"; ARCHIVE="$(cfg OLLAMA_ARCHIVE)"; SHA="$(cfg OLLAMA_SHA256)"
DIR="$(cfg OLLAMA_DIR)"; MODEL="$(cfg OLLAMA_MODEL_FILE)"
[[ -n "$VERSION" && -n "$ARCHIVE" && -n "$SHA" && -n "$DIR" && -n "$MODEL" ]] \
  || die "$ENV_FILE must set OLLAMA_VERSION, OLLAMA_ARCHIVE, OLLAMA_SHA256, OLLAMA_DIR, OLLAMA_MODEL_FILE"
DIR="${DIR//<ver>/$VERSION}"
DIR="${DIR/#\~/$HOME}"; MODEL="${MODEL/#\~/$HOME}"   # same resolution as engine_compare.py
[[ "$DIR" = /* ]] || DIR="$ROOT/$DIR"
[[ "$MODEL" = /* ]] || MODEL="$ROOT/$MODEL"
URL="${OLLAMA_URL:-https://github.com/ollama/ollama/releases/download/v$VERSION/$ARCHIVE}"

# --- 1. Ollama binary
if [[ -x "$DIR/bin/ollama" ]]; then
  say "Ollama $VERSION already installed at $DIR"
else
  case "$ARCHIVE" in
    *.tar.zst) command -v zstd >/dev/null || die "zstd is required to unpack $ARCHIVE (apt install zstd)"
               untar=(tar --zstd -xf) ;;
    *.tgz|*.tar.gz) untar=(tar -xzf) ;;
    *) die "unsupported archive type: $ARCHIVE" ;;
  esac
  mkdir -p "$(dirname "$DIR")"
  work="$(mktemp -d "$(dirname "$DIR")/.ollama-setup.XXXXXX")"
  trap 'rm -rf "$work"' EXIT
  say "Downloading $URL"
  "$CURL" -fL --retry 3 -o "$work/$ARCHIVE" "$URL"
  got="$(sha256sum "$work/$ARCHIVE" | cut -d' ' -f1)"
  [[ "$got" == "$SHA" ]] || die "SHA256 mismatch for $ARCHIVE: expected $SHA, got $got" 2
  mkdir "$work/unpack"
  "${untar[@]}" "$work/$ARCHIVE" -C "$work/unpack"
  [[ -x "$work/unpack/bin/ollama" ]] || die "archive has no bin/ollama"
  # Never delete a directory this script did not create: an empty one is fine, anything else is not.
  if [[ -e "$DIR" ]]; then
    [[ -d "$DIR" && -z "$(ls -A "$DIR")" ]] \
      || die "$DIR exists and has no bin/ollama; refusing to overwrite it (move it away)" 2
    rmdir "$DIR"
  fi
  mv "$work/unpack" "$DIR"
fi

# --- 2. llama-gguf-split
SPLIT="${GGUF_SPLIT:-$ROOT/llama.cpp/build/bin/llama-gguf-split}"
if [[ ! -x "$SPLIT" ]]; then
  say "Building llama-gguf-split"
  cmake --build "$ROOT/llama.cpp/build" --target llama-gguf-split -j"$(nproc)"
  [[ -x "$SPLIT" ]] || die "llama-gguf-split not built at $SPLIT"
fi

# --- 3. Merged GGUF
shopt -s nullglob
first=("$PARTS_DIR"/*-00001-of-0000*.gguf)
((${#first[@]} == 1)) || die "expected one *-00001-of-* part in $PARTS_DIR"
parts=("$PARTS_DIR"/*-0000[0-9]-of-0000[0-9].gguf)
sum=0; for p in "${parts[@]}"; do sum=$((sum + $(stat -c %s "$p"))); done
# Skip when the merged file exists and is within +-1% of the parts' sum (the merge only drops
# the duplicated per-part headers, far below 1%). A truncated merge never gets the final name.
size=0; [[ -f "$MODEL" ]] && size="$(stat -c %s "$MODEL")"
if ((size * 100 >= sum * 99 && size * 100 <= sum * 101)); then
  say "Merged GGUF already present: $MODEL"
else
  mkdir -p "$(dirname "$MODEL")"
  tmp="$MODEL.partial"
  rm -f "$tmp"
  say "Merging ${#parts[@]} parts into $MODEL"
  "$SPLIT" --merge "${first[0]}" "$tmp"
  mv "$tmp" "$MODEL"
fi

say "Ollama version"
"$DIR/bin/ollama" --version
