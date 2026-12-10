#!/usr/bin/env python3
"""Download the chosen GGUF quant + mmproj from Hugging Face and verify sizes.

Usage: models.py [--quant UD-IQ4_XS] [--mmproj mmproj-F16.gguf] [--verify-only]
"""
from __future__ import annotations

import argparse
import fnmatch
import sys
from pathlib import Path

from common import ROOT

REPO = "unsloth/Qwen4-35B-A3B-GGUF"
DEST = ROOT / "models" / "qwen4-35b-a3b"


def match_files(listing: dict[str, int], patterns: list[str]) -> dict[str, int]:
    return {
        path: size
        for path, size in listing.items()
        if any(fnmatch.fnmatch(path, pat) for pat in patterns)
    }


def check_files(local_dir: Path, expected: dict[str, int]) -> list[str]:
    problems = []
    for rel, size in sorted(expected.items()):
        p = Path(local_dir) / rel
        if not p.is_file():
            problems.append(f"missing: {rel}")
        elif p.stat().st_size != size:
            problems.append(f"size mismatch: {rel} (have {p.stat().st_size}, want {size})")
    return problems


def remote_listing(repo: str) -> dict[str, int]:
    from huggingface_hub import HfApi
    from huggingface_hub.hf_api import RepoFile

    tree = HfApi().list_repo_tree(repo, recursive=True)
    return {f.path: f.size for f in tree if isinstance(f, RepoFile)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quant", default="UD-IQ4_XS")
    ap.add_argument("--mmproj", default="mmproj-F16.gguf")
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args(argv)

    patterns = [f"{args.quant}/*", args.mmproj]
    expected = match_files(remote_listing(REPO), patterns)
    if not expected:
        print(f"no files in {REPO} match {patterns}", file=sys.stderr)
        return 1
    print(f"{len(expected)} files, {sum(expected.values()) / 1e9:.1f} GB -> {DEST}")

    if not args.verify_only:
        from huggingface_hub import snapshot_download

        DEST.mkdir(parents=True, exist_ok=True)
        snapshot_download(REPO, allow_patterns=patterns, local_dir=DEST)

    problems = check_files(DEST, expected)
    for p in problems:
        print(p, file=sys.stderr)
    if problems:
        return 1
    print("verified OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
