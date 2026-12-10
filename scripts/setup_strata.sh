#!/usr/bin/env bash
# Build upstream Strata (pinned), download UD-IQ3_XXS, and convert both quants into Strata packs, checked against
# their GGUFs' tensor types. Idempotent: a built engine is not rebuilt, a quant with models/strata/<Q>/.done is
# skipped. Linux/bash 5. Never uses sudo; nothing here needs the GPU.
# Usage: setup_strata.sh
# Env overrides: CUDA_BIN (default /usr/local/cuda/bin), STRATA_JOBS (build parallelism, default 12),
#                MIN_FREE_GIB (free-RAM guard before each conversion, default 20)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
# shellcheck source=../config/strata.env
source config/strata.env

CUDA_BIN="${CUDA_BIN:-/usr/local/cuda/bin}"
JOBS="${STRATA_JOBS:-12}"
MIN_FREE_GIB="${MIN_FREE_GIB:-20}"
PY="$ROOT/.venv/bin/python"
SRC="$ROOT/strata"
TOOLS="$SRC/terminal/tools"
MODELS_SRC="$ROOT/models/qwen4-35b-a3b"
QUANTS=(UD-IQ4_XS UD-IQ3_XXS)
DOWNLOAD_QUANT=UD-IQ3_XXS
REPO_URL=https://github.com/Niko1221/Strata

log() { echo "[setup_strata] $*"; }
die() { echo "[setup_strata] error: $*" >&2; exit 1; }

[[ -x "$PY" ]] || die "no .venv (run scripts/setup.sh first)"
[[ -x "$CUDA_BIN/nvcc" ]] || die "nvcc not found in $CUDA_BIN (set CUDA_BIN)"
export PATH="$CUDA_BIN:$PATH"

# --- Python deps of gguf-py and Strata's converter tools, into .venv -------------------------------------------
if ! "$PY" -c "import numpy, yaml, tqdm, regex" 2>/dev/null; then
  log "installing numpy, pyyaml, tqdm, regex into .venv"
  "$PY" -m pip install -q "numpy>=2.0" "pyyaml>=6" "tqdm>=4" "regex>=2024"
fi

# --- source at the pinned ref -----------------------------------------------------------------------------------
if [[ ! -d "$SRC/.git" ]]; then
  log "cloning $REPO_URL"
  git clone "$REPO_URL" "$SRC"
fi
if [[ "$(git -C "$SRC" rev-parse HEAD)" != "$STRATA_COMMIT" ]]; then
  git -C "$SRC" rev-parse -q --verify "$STRATA_REF^{commit}" >/dev/null || git -C "$SRC" fetch --tags origin
  git -C "$SRC" checkout -q --detach "$STRATA_REF"
fi
[[ "$(git -C "$SRC" rev-parse HEAD)" == "$STRATA_COMMIT" ]] \
  || die "$STRATA_REF is $(git -C "$SRC" rev-parse HEAD), expected $STRATA_COMMIT (tag moved?)"
log "source: $STRATA_REF ($STRATA_COMMIT)"

# --- build ------------------------------------------------------------------------------------------------------
# CUDA is off by default and the model shape is compile-time (#7832): -DSTRATA_ENABLE_CUDA=ON -DSTRATA_GEOMETRY=q4_lite.
# Only `--target strata`: a plain build fails linking strata-device (#7832).
if [[ ! -f "$SRC/build/build.ninja" ]]; then
  cmake -S "$SRC/engine" -B "$SRC/build" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DSTRATA_ENABLE_CUDA=ON -DSTRATA_GEOMETRY=q4_lite -DCMAKE_CUDA_ARCHITECTURES=86 \
    -DSTRATA_BUILD_TESTS=OFF -DCMAKE_CUDA_COMPILER="$CUDA_BIN/nvcc"
fi
cmake --build "$SRC/build" --target strata -j "$JOBS"
[[ -x "$ROOT/$STRATA_BIN" ]] || die "engine not at $STRATA_BIN after the build"

# The CPU picture reader (strata-vision), a separate CMake project.
if [[ ! -f "$SRC/build-vision/build.ninja" ]]; then
  cmake -S "$SRC/terminal/tools/vision" -B "$SRC/build-vision" -G Ninja -DCMAKE_BUILD_TYPE=Release -DSTRATA_PORTABLE=OFF
fi
cmake --build "$SRC/build-vision" --target strata-vision -j "$JOBS"
[[ -x "$ROOT/$STRATA_VISION_BIN" ]] || die "vision reader not at $STRATA_VISION_BIN after the build"

# --- weights ----------------------------------------------------------------------------------------------------
if [[ ! -f "$ROOT/$STRATA_MODELS/$DOWNLOAD_QUANT/.done" ]]; then
  "$ROOT/scripts/download.sh" --quant "$DOWNLOAD_QUANT"
fi

# --- packs ------------------------------------------------------------------------------------------------------
mem_guard() {
  local kib
  kib="$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)"
  ((kib >= MIN_FREE_GIB * 1024 * 1024)) \
    || die "only $((kib / 1024 / 1024)) GiB of RAM available, need $MIN_FREE_GIB GiB before a conversion"
}

# convert <quant>: trunk view, pack, MTP drafter, expert profile, then the type check. A type mismatch is added to
# `failed` (no .done); any other error ends the script. Not called in an `||` list, which would turn off set -e inside.
failed=()
convert() {
  local q="$1" out="$ROOT/$STRATA_MODELS/$1"
  local shards=("$MODELS_SRC/$q"/Qwen4-35B-A3B-"$q"-0000*-of-0000*.gguf)
  [[ -f "${shards[0]}" ]] || die "no GGUF shards in $MODELS_SRC/$q (run scripts/download.sh --quant $q)"
  mkdir -p "$out"

  if [[ ! -f "$out/trunk40.gguf" ]]; then
    mem_guard
    log "$q: trunk view"
    "$PY" "$TOOLS/qwen4_split_gguf.py" --gguf "${shards[0]}" --out "$out/trunk40.gguf.tmp"
    mv "$out/trunk40.gguf.tmp" "$out/trunk40.gguf"
  fi

  mem_guard
  log "$q: pack"
  "$PY" "$TOOLS/iq_pack.py" --gguf "$out/trunk40.gguf" --out "$out" --compat-bf16

  log "$q: MTP drafter (in-file blk.40) and expert profile"
  rm -rf "$out/mtp-rt.tmp"
  "$PY" "$TOOLS/qwen4_mtp_rt.py" --gguf "${shards[0]}" --out "$out/mtp-rt.tmp" --experts native
  cp "$SRC/terminal/data/$STRATA_DRAFT_VOCAB" "$out/mtp-rt.tmp/draft_vocab.bin"
  rm -rf "$out/mtp-rt"
  mv "$out/mtp-rt.tmp" "$out/mtp-rt"
  "$PY" "$TOOLS/make_profile.py" --no-base --n-layer 40 --n-expert 256 --out "$out/expert-profile-40x256.bin"

  log "$q: tensor type check"
  local rc=0
  "$PY" "$ROOT/scripts/strata_pack_check.py" "${shards[@]}" --pack "$out" >"$out/pack-check.txt" || rc=$?
  case "$rc" in
    0)
      tail -n 1 "$out/pack-check.txt"
      touch "$out/.done"
      ;;
    1)
      grep -m 1 -E ': (type differs|missing from pack)' "$out/pack-check.txt" || true
      tail -n 1 "$out/pack-check.txt"
      log "$q: pack types differ from the GGUF; full list in $out/pack-check.txt (no .done written)"
      failed+=("$q")
      ;;
    *)
      cat "$out/pack-check.txt" >&2
      die "$q: the pack check could not run (exit $rc)"
      ;;
  esac
}

for q in "${QUANTS[@]}"; do
  if [[ -f "$ROOT/$STRATA_MODELS/$q/.done" ]]; then
    log "$q: done (remove $STRATA_MODELS/$q/.done to redo)"
    continue
  fi
  convert "$q"
done

((${#failed[@]} == 0)) || die "type check failed for: ${failed[*]}"
log "all done"
