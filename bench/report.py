"""Render bench/results/results.jsonl into docs/benchmarks.md."""
from __future__ import annotations

import json
from pathlib import Path

from bench.harness import RESULTS

REPORT = Path(__file__).resolve().parent.parent / "docs" / "benchmarks.md"


def _config_str(config: dict) -> str:
    return " ".join(f"{k}={v}" for k, v in sorted(config.items())) or "-"


# Memory peaks that strata_eval and engine_compare store in config: measurements, not settings,
# so they don't make a re-run a distinct config.
MEASURED_CONFIG_KEYS = {"rss_mib", "vram_mib", "swap_growth_mib", "proc_swap_mib",
                        "peak_rss_mib", "peak_vram_mib", "own_swap_mib", "system_swap_growth_mib"}


def _key(r: dict) -> tuple:
    config = {k: v for k, v in r["config"].items() if k not in MEASURED_CONFIG_KEYS}
    return (r["machine"], r["engine"], r["engine_version"], r["preset"],
            json.dumps(config, sort_keys=True), r["workload"])


def latest_records(records: list[dict]) -> list[dict]:
    latest: dict[tuple, dict] = {}
    for r in records:
        latest[_key(r)] = r
    return list(latest.values())


def _fmt(v) -> str:
    return "—" if v is None else str(v)


# Summary rows, in order, with their labels. Other workloads appear only in the details.
SUMMARY_WORKLOADS = [
    ("code", "code"), ("prose", "prose"), ("tool", "tool call"),
    ("long32k", "~32K-token document"), ("long100k", "~100K-token document"),
]
LONG_WORKLOADS = {"long32k", "long100k"}
MIN_SUMMARY_WORKLOADS = 4  # a run with fewer of the summary workloads stays in the details only
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _run_key(r: dict) -> tuple:
    return _key(r)[:-1]


def _when(ts: str) -> str:
    """'2026-12-10T09:39:22' -> 'Dec 10 09:39'."""
    try:
        date, time = ts.split("T")
        _, month, day = date.split("-")
        return f"{MONTHS[int(month) - 1]} {int(day)} {time[:5]}"
    except (ValueError, IndexError):
        return ts


def _cell(r: dict | None) -> str:
    if r is None:
        return "—"
    if not r.get("ok") or r.get("ttft_s") is None:
        return "✗"
    ttft = r["ttft_s"]
    # A passing run can lack a decode rate (e.g. a tool call sent as one chunk).
    decode = _fmt(r.get("decode_tps"))
    cell = f"{decode} / {ttft:.1f} s" if ttft >= 1 else f"{decode} / {ttft:.2f} s"
    if r["workload"] in LONG_WORKLOADS and r.get("prefill_tps"):
        cell += f" ({r['prefill_tps']:,.0f} tok/s read)"
    return cell


def _summary(records: list[dict]) -> list[str]:
    runs: dict[tuple, dict[str, dict]] = {}
    for r in records:
        runs.setdefault(_run_key(r), {})[r["workload"]] = r
    names = {w for w, _ in SUMMARY_WORKLOADS}
    full = [by_w for by_w in runs.values() if len(names & by_w.keys()) >= MIN_SUMMARY_WORKLOADS]
    if not full:
        return []
    full.sort(key=lambda by_w: min(r.get("ts", "") for r in by_w.values()), reverse=True)
    labels = []
    for by_w in full:
        r = next(iter(by_w.values()))
        first = min(x.get("ts", "") for x in by_w.values())
        labels.append(f"{r['engine']} {r['engine_version']} · {r['preset']} · {_when(first)}")
    lines = [
        "### Summary",
        "",
        "Each cell: decode tok/s / time to first token; long documents also show how fast "
        "the prompt was read.",
        "",
        "| workload | " + " | ".join(labels) + " |",
        "|---|" + "---|" * len(labels),
    ]
    for workload, label in SUMMARY_WORKLOADS:
        lines.append(f"| {label} | " + " | ".join(_cell(by_w.get(workload)) for by_w in full) + " |")
    lines.append("")
    for label, by_w in zip(labels, full):
        lines.append(f"- {label}: {_config_str(next(iter(by_w.values()))['config'])}")
    lines.append("")
    return lines


def _request_cell(q: dict) -> str:
    if not q.get("ok"):
        return f"{q.get('workload')} ✗"
    return f"{q.get('workload')} {_fmt(q.get('ttft_s'))} / {_fmt(q.get('total_s'))} s"


def _scenarios(records: list[dict]) -> list[str]:
    """Parallel scenario rows (bench.concurrency): wall time and per-request TTFT / total."""
    if not records:
        return []
    lines = [
        "### Parallel scenarios",
        "",
        "two_agents: two `code` requests start together. chat_behind_doc: a `long100k` "
        "request starts, a short `prose` request follows. Per request: TTFT / total time.",
        "",
        "| engine | preset | config | scenario | wall s | requests | ok |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in records:
        reqs = "; ".join(_request_cell(q) for q in r.get("requests") or [])
        lines.append(
            f"| {r['engine']} {r['engine_version']} | {r['preset']} | "
            f"{_config_str(r['config'])} | {r['scenario']} | {_fmt(r.get('wall_s'))} | "
            f"{reqs or '—'} | {'✓' if r.get('ok') else '✗'} |"
        )
    lines.append("")
    return lines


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
    ]
    latest = latest_records(records)
    for machine in sorted({r["machine"] for r in latest}):
        here = sorted((r for r in latest if r["machine"] == machine), key=_key)
        mine = [r for r in here if "scenario" not in r]
        scenarios = [r for r in here if "scenario" in r]
        lines += [f"## {machine}", ""]
        lines += _summary(mine)
        lines += [
            "### All results",
            "",
            "| engine | preset | config | workload | decode t/s | prefill t/s | TTFT s | ok |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in mine:
            lines.append(
                f"| {r['engine']} {r['engine_version']} | {r['preset']} | "
                f"{_config_str(r['config'])} | {r['workload']} | {_fmt(r.get('decode_tps'))} | "
                f"{_fmt(r.get('prefill_tps'))} | {_fmt(r.get('ttft_s'))} | "
                f"{'✓' if r.get('ok') else '✗'} |"
            )
        lines.append("")
        lines += _scenarios(scenarios)
    return "\n".join(lines).rstrip("\n") + "\n"


def load_records(path: Path = RESULTS) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_report(results: Path = RESULTS, out: Path = REPORT) -> str:
    md = render_markdown(load_records(results))
    Path(out).write_text(md)
    return md
