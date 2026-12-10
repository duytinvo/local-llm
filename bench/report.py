"""Render bench/results/results.jsonl into docs/benchmarks.md."""
from __future__ import annotations

import json
from pathlib import Path

from bench.harness import RESULTS

REPORT = Path(__file__).resolve().parent.parent / "docs" / "benchmarks.md"


def _config_str(config: dict) -> str:
    return " ".join(f"{k}={v}" for k, v in sorted(config.items())) or "-"


def _key(r: dict) -> tuple:
    return (r["machine"], r["engine"], r["engine_version"], r["preset"],
            json.dumps(r["config"], sort_keys=True), r["workload"])


def latest_records(records: list[dict]) -> list[dict]:
    latest: dict[tuple, dict] = {}
    for r in records:
        latest[_key(r)] = r
    return list(latest.values())


def _fmt(v) -> str:
    return "—" if v is None else str(v)


def render_markdown(records: list[dict]) -> str:
    lines = [
        "# Benchmarks",
        "",
        "Generated from `bench/results/results.jsonl` (latest result per machine/engine/"
        "preset/config/workload). Greedy, thinking off, 512 max tokens, median of 3 runs.",
        "",
        "Mac full-workload rows were measured on the `long` preset; the router default is "
        "`max` (same speed, larger context).",
        "",
        "| machine | engine | preset | config | workload | decode t/s | prefill t/s | TTFT s | ok |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(latest_records(records), key=_key):
        lines.append(
            f"| {r['machine']} | {r['engine']} {r['engine_version']} | {r['preset']} | "
            f"{_config_str(r['config'])} | {r['workload']} | {_fmt(r.get('decode_tps'))} | "
            f"{_fmt(r.get('prefill_tps'))} | {_fmt(r.get('ttft_s'))} | "
            f"{'✓' if r.get('ok') else '✗'} |"
        )
    return "\n".join(lines) + "\n"


def load_records(path: Path = RESULTS) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_report(results: Path = RESULTS, out: Path = REPORT) -> str:
    md = render_markdown(load_records(results))
    Path(out).write_text(md)
    return md
