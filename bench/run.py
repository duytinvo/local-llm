#!/usr/bin/env python3
"""Benchmark any OpenAI-compatible endpoint and update docs/benchmarks.md.

Example:
  .venv/bin/python -m bench.run --engine llama.cpp \
      --engine-version $(git -C llama.cpp rev-parse --short HEAD) --preset fast
"""
from __future__ import annotations

import argparse
import json
import sys

from bench.harness import bench_endpoint
from bench.report import write_report


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, "scripts")
    from common import BASE_URL, KEY_PATH, read_key, thinking_off_body

    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=f"{BASE_URL}/v1")
    ap.add_argument("--api-key-file", default=str(KEY_PATH))
    ap.add_argument("--engine", required=True)
    ap.add_argument("--engine-version", default="unknown")
    ap.add_argument("--preset", required=True)
    ap.add_argument("--model", default=None,
                    help="model id to benchmark (default: the first one the server lists)")
    ap.add_argument("--config", default="{}", help="JSON describing the server config")
    ap.add_argument("--workloads", nargs="+", default=["code", "prose", "tool"])
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--extra-body", default=None,
                    help="JSON merged into each request (default: thinking-off from config/client.<host>.env, else config/client.env)")
    args = ap.parse_args(argv)

    extra = json.loads(args.extra_body) if args.extra_body else thinking_off_body()
    records = bench_endpoint(
        args.base_url, read_key(args.api_key_file), args.engine, args.engine_version,
        args.preset, json.loads(args.config), args.workloads, args.runs, extra,
        model=args.model,
    )
    print(write_report())
    return 0 if all(r.get("ok") for r in records) else 1


if __name__ == "__main__":
    sys.exit(main())
