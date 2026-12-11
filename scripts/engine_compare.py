#!/usr/bin/env python3
"""Could Ollama replace Strata on the 3090? Run by scripts/engine_compare.sh, not by hand.

Runs one engine config at a time on its own 127.0.0.1 port (Strata 8081, llama.cpp 8082,
Ollama 11434; never 8080, which is `llm`), on the same weights (UD-IQ4_XS) with thinking off,
and writes bench/results/engine-compare-summary.md with the verdict.

Design: docs/superpowers/specs/2026-12-10-ollama-3090-design.md ("Verdict bar"). Every
criterion is judged on ONE Ollama config (`ollama-2`, the one you would deploy); `ollama-1` and
`llama.cpp-np2` are judged against the same bar for information only.

The first part is pure (configs, verdict, summary); the runtime that starts engines (adapters,
run_config, main) comes after it.

Usage (by engine_compare.sh, which owns `llm`):
  engine_compare.py [--only cfg,...] [--runs 3] [--skip-live]
Exit 0 when the run completed (verdict either way), 1 on a run error (Ollama does not support the
model's architecture, the GPU not freed between configs), 130 on SIGINT/SIGTERM (the engine that
is up is stopped first).
Env (tests): SERVE_SCRIPTS_DIR (serve.sh, serve_strata.sh), OLLAMA_BIN, ENGINE_COMPARE_STRATA_PORT,
ENGINE_COMPARE_LLAMA_PORT, ENGINE_COMPARE_OLLAMA_PORT (defaults 8081, 8082, 11434),
ENGINE_COMPARE_LOG_DIR (engine logs, default logs/engine-compare), ENGINE_COMPARE_VRAM_IDLE_MIB
(VRAM used must be below this before an engine starts, default 1500), ENGINE_COMPARE_PIDFILE (the
running engine's PID, for engine_compare.sh's cleanup).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from strata_eval import _EPS, _fmt_ratio, _ratio, _v  # noqa: E402
from strata_live_checks import NEEDS_PROXY  # noqa: E402

SUMMARY = ROOT / "bench" / "results" / "engine-compare-summary.md"
OLLAMA_ENV = ROOT / "config" / "ollama.env"
STRATA_CLIENT_ENV = ROOT / "config" / "client.strata.env"  # THINKING_OFF_JSON for llama.cpp/Strata

WORKLOADS = ["code", "prose", "tool", "long32k", "long100k"]
RUNS = 3
SCENARIOS = ["two_agents", "chat_behind_doc"]
CHAT_OFFSET_S = 2.0  # chat_behind_doc: prose starts this long after long100k


@dataclass(frozen=True)
class EngineConfig:
    name: str
    engine: str  # "strata" | "llama.cpp" | "ollama"
    port: int
    ctx: int  # context per request (per slot)
    parallel: int  # slots
    preset: str | None  # serve.sh / Strata preset label
    candidate: bool  # the config the verdict is judged on
    extra: tuple[tuple[str, object], ...] = ()  # (key, value) pairs; a tuple keeps it hashable

    @property
    def auto_slots(self) -> bool:
        """llama.cpp without -np: llama-server picks the slot count (4 in f7c9e791e)."""
        return self.engine == "llama.cpp" and self.parallel <= 1

    @property
    def slots_text(self) -> str:
        if self.auto_slots:
            return "slots auto (no -np: llama-server's default; see the log note)"
        return f"{self.parallel} slot(s)"


CONFIGS: dict[str, EngineConfig] = {
    c.name: c for c in [
        EngineConfig("strata", "strata", 8081, 196608, 1, "max", False,
                     (("quant", "UD-IQ4_XS"), ("spec", 3), ("spec_min_p", 0.35))),
        # No -np, as the rollback service: llama-server picks the slots (4, one unified KV pool).
        EngineConfig("llama.cpp-max", "llama.cpp", 8082, 196608, 1, "max", False),
        # serve.sh long with -np 2: each slot >= 131072 (unified KV if needed).
        EngineConfig("llama.cpp-np2", "llama.cpp", 8082, 131072, 2, "long", False),
        EngineConfig("ollama-1", "ollama", 11434, 196608, 1, None, False),
        EngineConfig("ollama-2", "ollama", 11434, 131072, 2, None, True),
    ]
}
BASELINE = "strata"
CANDIDATE = next(n for n, c in CONFIGS.items() if c.candidate)
INFORMATIONAL = ["ollama-1", "llama.cpp-np2"]  # judged against the same bar, for information

# The verdict bar, in one place.
THRESHOLDS = {
    "decode_min_ratio": 0.85,  # code, prose, long100k decode vs Strata
    "long100k_ttft_max_ratio": 1.15,  # long100k TTFT vs Strata
    "long100k_min_prompt_tokens": 90000,  # truncation check, in the parallel config
    "two_agents_wall_max_ratio": 0.75,  # vs Strata's wall
    "chat_ttft_max_s": 5.0,  # chat_behind_doc: the prose request's TTFT from its own start
    "own_swap_max_mib": 64,  # the engine's own swap (VmSwap of its process tree)
}
REQUIRED_LIVE = ["multi_turn_tools", "parallel_tools", "stream_tools", "thinking_off",
                 "long_sampled"]
# NEEDS_PROXY: what strata_live_checks.py --no-key prints for auth_required (one definition).
PROXY_OK_LIVE = {"auth_required"}  # Ollama has no API key: a proxy in front is needed

OLLAMA_THINKING_OFF = {"reasoning_effort": "none"}
OLLAMA_SERVER_ENV = {"OLLAMA_FLASH_ATTENTION": "1", "OLLAMA_KV_CACHE_TYPE": "q8_0"}


def ollama_server_env(cfg: EngineConfig) -> dict[str, str]:
    return {"OLLAMA_HOST": f"127.0.0.1:{cfg.port}", **OLLAMA_SERVER_ENV,
            "OLLAMA_NUM_PARALLEL": str(cfg.parallel)}


def modelfile_text(gguf_path: Path, num_ctx: int) -> str:
    return (f"FROM {gguf_path}\n"
            f"PARAMETER num_ctx {num_ctx}\n"
            "PARAMETER temperature 0\n")


@dataclass
class ConfigResult:
    """One config's run. workloads: workload -> median record (bench.harness shape; ok False and
    "error" when every run failed) or None if not run. scenarios: name -> bench.concurrency
    result or None. live: check -> "ok" | "FAIL <detail>" | "needs proxy". memory:
    peak_vram_mib, peak_rss_mib, own_swap_mib, system_swap_growth_mib."""
    config: EngineConfig
    version: str | None
    workloads: dict
    scenarios: dict
    live: dict
    memory: dict
    error: str | None
    notes: list[str]


@dataclass
class Criterion:
    label: str
    threshold: str
    value: str  # the judged config's value, as shown
    baseline: str  # Strata's value, as shown
    ratio: float | None
    passed: bool | None  # None: undecided (a needed value is missing)
    detail: str


@dataclass
class Verdict:
    criteria: dict[str, Criterion]  # the candidate's (ollama-2)
    informational: dict[str, dict[str, Criterion]]  # config -> criteria, not part of overall
    overall: bool  # True only if every criterion passed
    error: str | None = None  # the candidate's run error, if it was attempted and failed
    ran: bool = True  # False: the candidate errored before measuring anything

    @property
    def undecided(self) -> list[str]:
        return [k for k, c in self.criteria.items() if c.passed is None]

    @property
    def failed(self) -> list[str]:
        return [k for k, c in self.criteria.items() if c.passed is False]


# --- verdict ----------------------------------------------------------------------------------

def _missing(who: str, res: ConfigResult | None, what: str) -> str:
    why = f" (run error: {res.error})" if res is not None and res.error else ""
    return f"{who} {what} missing{why}"


def _measured(res: ConfigResult | None) -> bool:
    """Whether any workload or scenario of the config was measured."""
    return res is not None and bool(res.workloads or res.scenarios)


def _error_text(who: str, res: ConfigResult) -> str:
    return f"{who} {'errored' if _measured(res) else 'did not run'}: {res.error}"


def _absent(label: str, threshold: str, value: str, baseline: str, who: str,
            cand: ConfigResult | None, what: str) -> Criterion:
    """The judged config's value is missing. If it was attempted and errored (did not start, did
    not fit, died) that is a result: FAIL. With no ConfigResult at all: undecided."""
    if cand is not None and cand.error:
        return Criterion(label, threshold, value, baseline, None, False, _error_text(who, cand))
    return Criterion(label, threshold, value, baseline, None, None, f"{who} {what} missing")


def _record(res: ConfigResult | None, workload: str) -> dict | None:
    return None if res is None else (res.workloads or {}).get(workload)


def _scenario(res: ConfigResult | None, name: str) -> dict | None:
    return None if res is None else (res.scenarios or {}).get(name)


def _rec_error(rec: dict) -> str:
    return rec.get("error") or rec.get("problem") or "failed"


def _scenario_errors(s: dict) -> str:
    errs = [f"{r.get('workload')}: {r.get('error') or 'failed'}"
            for r in s.get("requests", []) if not r.get("ok")]
    return "; ".join(errs) or "scenario not ok"


def _relative(label: str, cand: ConfigResult | None, base: ConfigResult | None, who: str,
              workload: str, key: str, limit: float, at_most: bool) -> Criterion:
    """cand's workload `key` vs Strata's: ratio >= limit (or <= limit when at_most)."""
    threshold = f"{'≤' if at_most else '≥'} {limit:.2f}× Strata"
    c, b = _record(cand, workload), _record(base, workload)
    value, baseline = _v((c or {}).get(key)), _v((b or {}).get(key))
    if not c:
        return _absent(label, threshold, value, baseline, who, cand, f"{workload} {key}")
    if not b or not b.get("ok") or b.get(key) is None:
        return Criterion(label, threshold, value, baseline, None, None,
                         _missing("Strata baseline", base, f"{workload} {key}"))
    if not c.get("ok"):
        return Criterion(label, threshold, value, baseline, None, False,
                         f"{workload} failed: {_rec_error(c)}")
    r = _ratio(c, b, key)
    if r is None:
        return _absent(label, threshold, value, baseline, who, cand, f"{workload} {key}")
    ok = r <= limit + _EPS if at_most else r >= limit - _EPS
    return Criterion(label, threshold, value, baseline, r, ok,
                     f"{workload} {key} {value} vs {baseline} ({_fmt_ratio(r)})")


def _context(cand: ConfigResult | None, who: str) -> Criterion:
    floor = THRESHOLDS["long100k_min_prompt_tokens"]
    label, threshold = "long100k not truncated (parallel config)", f"≥ {floor} prompt tokens"
    c = _record(cand, "long100k")
    value = _v((c or {}).get("prompt_tokens"))
    if not c:
        return _absent(label, threshold, value, "—", who, cand, "long100k")
    pt = c.get("prompt_tokens")
    if not c.get("ok"):
        return Criterion(label, threshold, value, "—", None, False,
                         f"long100k failed: {_rec_error(c)}")
    if not pt or pt < floor:
        return Criterion(label, threshold, value, "—", None, False,
                         f"prompt truncated: {_v(pt)} < {floor} tokens")
    return Criterion(label, threshold, value, "—", None, True,
                     f"{pt} prompt tokens with {cand.config.slots_text} of "
                     f"{cand.config.ctx}")


def _two_agents(cand: ConfigResult | None, base: ConfigResult | None, who: str) -> Criterion:
    limit = THRESHOLDS["two_agents_wall_max_ratio"]
    label, threshold = "two_agents wall time", f"≤ {limit:.2f}× Strata"
    c, b = _scenario(cand, "two_agents"), _scenario(base, "two_agents")
    value, baseline = _v((c or {}).get("wall_s")), _v((b or {}).get("wall_s"))
    if not c:
        return _absent(label, threshold, value, baseline, who, cand, "two_agents")
    if not b or not b.get("ok") or not b.get("wall_s"):
        return Criterion(label, threshold, value, baseline, None, None,
                         _missing("Strata baseline", base, "two_agents"))
    if not c.get("ok"):
        return Criterion(label, threshold, value, baseline, None, False,
                         f"two_agents failed: {_scenario_errors(c)}")
    r = _ratio(c, b, "wall_s")
    if r is None:
        return _absent(label, threshold, value, baseline, who, cand, "two_agents wall_s")
    return Criterion(label, threshold, value, baseline, r, r <= limit + _EPS,
                     f"wall {value} s vs {baseline} s ({_fmt_ratio(r)})")


def _prose_ttft(s: dict | None) -> float | None:
    req = next((r for r in (s or {}).get("requests", []) if r.get("workload") == "prose"), None)
    return None if req is None else req.get("ttft_s")


def _chat(cand: ConfigResult | None, base: ConfigResult | None, who: str) -> Criterion:
    limit = THRESHOLDS["chat_ttft_max_s"]
    label, threshold = "chat_behind_doc short-request TTFT", f"≤ {limit:.1f} s"
    c, b = _scenario(cand, "chat_behind_doc"), _scenario(base, "chat_behind_doc")
    ttft = _prose_ttft(c)
    value, baseline = _v(ttft), _v(_prose_ttft(b))
    if not c:
        return _absent(label, threshold, value, baseline, who, cand, "chat_behind_doc")
    if not c.get("ok"):
        return Criterion(label, threshold, value, baseline, None, False,
                         f"chat_behind_doc failed: {_scenario_errors(c)}")
    if ttft is None:
        return _absent(label, threshold, value, baseline, who, cand,
                       "chat_behind_doc prose TTFT")
    return Criterion(label, threshold, value, baseline, None, ttft <= limit + _EPS,
                     f"prose TTFT {ttft} s (Strata {baseline} s)")


def _swap(cand: ConfigResult | None, base: ConfigResult | None, who: str) -> Criterion:
    limit = THRESHOLDS["own_swap_max_mib"]
    label, threshold = "engine's own swap", f"≤ {limit} MiB"
    swap = None if cand is None else (cand.memory or {}).get("own_swap_mib")
    value = _v(swap)
    baseline = _v(None if base is None else (base.memory or {}).get("own_swap_mib"))
    if swap is None or (cand.error and not _measured(cand)):
        # an engine that errored before any workload: its swap reading proves nothing
        return _absent(label, threshold, value, baseline, who, cand, "own swap")
    return Criterion(label, threshold, value, baseline, None, swap <= limit,
                     f"peak own swap {swap} MiB")


def _live_counts(live: dict[str, str]) -> str:
    """e.g. "5 ok, 1 needs proxy" (a needs-proxy check is neither ok nor a failure)."""
    if not live:
        return "—"
    ok = sum(v == "ok" for v in live.values())
    proxy = sum(v == NEEDS_PROXY for v in live.values())
    other = len(live) - ok - proxy
    return ", ".join([f"{ok} ok"] + ([f"{proxy} needs proxy"] if proxy else [])
                     + ([f"{other} not ok"] if other else []))


def _function(cand: ConfigResult | None, who: str) -> Criterion:
    """Function: the `tool` workload (if run) and the live checks."""
    label = "function: tool workload and live checks"
    threshold = "all ok (auth_required may need a proxy)"
    live = {} if cand is None else (cand.live or {})
    bad = {k: v for k, v in live.items()
           if v != "ok" and not (v == NEEDS_PROXY and k in PROXY_OK_LIVE)}
    tool = _record(cand, "tool")
    if tool and not tool.get("ok"):
        bad = {"tool workload": f"FAIL {_rec_error(tool)}", **bad}
    proxy = [k for k, v in live.items() if v == NEEDS_PROXY and k in PROXY_OK_LIVE]
    missing = ([] if tool else ["tool workload"]) + [k for k in REQUIRED_LIVE if k not in live]
    value = _live_counts(live)
    if bad:
        return Criterion(label, threshold, value, "—", None, False,
                         "; ".join(f"{k}: {v}" for k, v in bad.items()))
    if missing:
        return _absent(label, threshold, value, "—", who, cand, ", ".join(missing))
    detail = "all ok" + "".join(f"; {k}: {NEEDS_PROXY}" for k in proxy)
    return Criterion(label, threshold, value, "—", None, True, detail)


def evaluate(cand: ConfigResult | None, base: ConfigResult | None,
             who: str) -> dict[str, Criterion]:
    """The verdict bar for one config against Strata (who: the config's name, for details)."""
    dmin, tmax = THRESHOLDS["decode_min_ratio"], THRESHOLDS["long100k_ttft_max_ratio"]
    out = {f"decode_{w}": _relative(f"{w} decode", cand, base, who, w, "decode_tps", dmin, False)
           for w in ("code", "prose", "long100k")}
    out["ttft_long100k"] = _relative("long100k TTFT", cand, base, who, "long100k", "ttft_s",
                                     tmax, True)
    out["context_long100k"] = _context(cand, who)
    out["two_agents"] = _two_agents(cand, base, who)
    out["chat_behind_doc"] = _chat(cand, base, who)
    out["swap"] = _swap(cand, base, who)
    out["function"] = _function(cand, who)
    return out


def verdict(results: dict[str, ConfigResult]) -> Verdict:
    base = results.get(BASELINE)
    cand = results.get(CANDIDATE)
    criteria = evaluate(cand, base, CANDIDATE)
    info = {n: evaluate(results[n], base, n) for n in INFORMATIONAL if n in results}
    error = None if cand is None else cand.error
    # A run error fails the verdict even if every value was measured: the config did not run clean.
    return Verdict(criteria, info,
                   error is None and all(c.passed is True for c in criteria.values()), error,
                   cand is None or _measured(cand))


def _result_word(passed: bool | None) -> str:
    return "undecided" if passed is None else ("PASS" if passed else "FAIL")


def overall_line(v: Verdict) -> str:
    q = f"Could Ollama ({CANDIDATE}) replace Strata?"
    extra = f"; undecided: {', '.join(v.undecided)}" if v.undecided else ""
    if v.error:
        failed = f"; failed {', '.join(v.failed)}" if v.failed else ""
        how = "errored" if v.ran else "did not run"
        return f"**{q} FAIL**: {CANDIDATE} {how}: {v.error}{failed}{extra}."
    if v.overall:
        return f"**{q} PASS**: every criterion of the verdict bar holds."
    if v.failed:
        return f"**{q} FAIL**: failed {', '.join(v.failed)}{extra}."
    return f"**{q} undecided**: missing values for {', '.join(v.undecided)}."


# --- summary ----------------------------------------------------------------------------------

def _cell(x) -> str:
    return _v(x).replace("|", "\\|").replace("\n", " ")


def _config_section(res: ConfigResult) -> list[str]:
    c = res.config
    L = [f"## {c.name}", "",
         f"{c.engine} {_v(res.version)}, port {c.port}, ctx {c.ctx} per slot, "
         f"{c.slots_text}, preset {_v(c.preset)}"
         + (f", {', '.join(f'{k} {v}' for k, v in c.extra)}" if c.extra else "")
         + ("; **verdict config**" if c.candidate else "") + ".", ""]
    if res.error:
        L += [f"**Error:** {_cell(res.error)}", ""]
    for n in res.notes:
        L.append(f"- {_cell(n)}")
    if res.notes:
        L.append("")
    if res.workloads:
        L += ["| workload | decode t/s | TTFT s | prompt tokens | ok | error |",
              "|---|---|---|---|---|---|"]
        for w, r in res.workloads.items():
            r = r or {}
            L.append(f"| {w} | {_cell(r.get('decode_tps'))} | {_cell(r.get('ttft_s'))} | "
                     f"{_cell(r.get('prompt_tokens'))} | {_cell(r.get('ok'))} | "
                     f"{_cell(r.get('error') or r.get('problem'))} |")
        L.append("")
    if res.scenarios:
        L += ["| scenario | wall s | request | TTFT s | decode t/s | total s | prompt tokens | "
              "ok | error |", "|---|---|---|---|---|---|---|---|---|"]
        for name, s in res.scenarios.items():
            if not s:
                L.append(f"| {name} | — | not run | | | | | | |")
                continue
            for r in s.get("requests", []):
                L.append(f"| {name} | {_cell(s.get('wall_s'))} | {_cell(r.get('workload'))} | "
                         f"{_cell(r.get('ttft_s'))} | {_cell(r.get('decode_tps'))} | "
                         f"{_cell(r.get('total_s'))} | {_cell(r.get('prompt_tokens'))} | "
                         f"{_cell(r.get('ok'))} | {_cell(r.get('error'))} |")
        L.append("")
    if res.live:
        L += ["| live check | result |", "|---|---|"]
        L += [f"| {k} | {_cell(v)} |" for k, v in res.live.items()]
        L.append("")
    if res.memory:
        m = res.memory
        L += ["| peak VRAM MiB | peak RSS MiB | own swap MiB | system swap growth MiB |",
              "|---|---|---|---|",
              f"| {_cell(m.get('peak_vram_mib'))} | {_cell(m.get('peak_rss_mib'))} | "
              f"{_cell(m.get('own_swap_mib'))} | {_cell(m.get('system_swap_growth_mib'))} |", ""]
    return L


def _criteria_table(criteria: dict[str, Criterion], who: str) -> list[str]:
    L = [f"| criterion | threshold | {who} | Strata | ratio | result | detail |",
         "|---|---|---|---|---|---|---|"]
    for c in criteria.values():
        L.append(f"| {c.label} | {c.threshold} | {_cell(c.value)} | {_cell(c.baseline)} | "
                 f"{_fmt_ratio(c.ratio) if c.ratio is not None else '—'} | "
                 f"{_result_word(c.passed)} | {_cell(c.detail)} |")
    return L


def render_summary(results: dict[str, ConfigResult], v: Verdict, meta: dict) -> str:
    """bench/results/engine-compare-summary.md."""
    L = ["<!-- generated by engine_compare.py; do not hand-edit -->", "",
         "# Engine comparison on the 3090: could Ollama replace Strata?", "",
         f"- date: {_cell(meta.get('date'))}"]
    L += [f"- {k}: {_cell(val)}" for k, val in meta.items() if k != "date"]
    L += [f"- {n}: {_v(r.version)}" for n, r in results.items()]
    L += [f"- workloads: {' '.join(WORKLOADS)}, median of {meta.get('runs', RUNS)}; scenarios: "
          f"{', '.join(SCENARIOS)} (1 run each); UD-IQ4_XS, thinking off, one engine resident "
          "at a time",
          "", overall_line(v), ""]
    for name in CONFIGS:
        if name in results:
            L += _config_section(results[name])
    L += ["## Verdict", "", f"Judged on `{CANDIDATE}` only, against `{BASELINE}`.", ""]
    L += _criteria_table(v.criteria, CANDIDATE)
    L += ["", overall_line(v), ""]
    for name, crit in v.informational.items():
        L += [f"### {name} vs Strata (informational)", ""]
        L += _criteria_table(crit, name) + [""]
    return "\n".join(L)


# === runtime ==================================================================================
# One config at a time: wait until no engine is resident (ports closed, VRAM near idle) -> start
# -> ready -> workloads -> scenarios -> live checks -> stop. Reuses strata_eval's memory guard and
# process handling. Only passing records reach results.jsonl; everything else is in the summary.

from bench.concurrency import make_scenario_record, run_scenario  # noqa: E402
from bench.harness import RESULTS, append_record, bench_endpoint  # noqa: E402
from bench.report import write_report  # noqa: E402
from common import parse_env, read_key, thinking_off_body  # noqa: E402
from strata_eval import (STRATA_ENV, SWAP_ERROR, MemMonitor, Server,  # noqa: E402
                         llama_head, port_open, swap_used_mib, tree_swap_mib, vram_used_mib,
                         wait_until)

QUANT = "UD-IQ4_XS"
OLLAMA_STORE = ROOT / "models" / "ollama" / "store"  # OLLAMA_MODELS (git-ignored models/)
READY_TIMEOUT_S = 960  # serve_strata.sh gives up after 900 s; serve.sh after 300 s
OLLAMA_LOAD_TIMEOUT_S = 1200
GONE_TIMEOUT_S = 120  # port closed and VRAM back near idle, before any start
LIVE_TIMEOUT_S = 4 * 3600
REQUEST_TIMEOUT_S = 1800
PORT_ENV = {"strata": "ENGINE_COMPARE_STRATA_PORT", "llama.cpp": "ENGINE_COMPARE_LLAMA_PORT",
            "ollama": "ENGINE_COMPARE_OLLAMA_PORT"}
LONG_CTX_MIN = 131072  # over_128k only when the per-request context is larger than this


def log(msg: str) -> None:
    print(f"[engine_compare] {msg}", flush=True)


class ArchitectureUnsupported(RuntimeError):
    """Ollama cannot load this model's architecture: the comparison is moot; abort the run."""


class RunAbort(RuntimeError):
    """The run cannot go on safely (e.g. the GPU was not freed): no further config starts."""


class Interrupted(BaseException):
    """SIGINT/SIGTERM. A BaseException, so per-step `except Exception` handlers let it through."""


def runtime_config(name: str) -> EngineConfig:
    """CONFIGS[name] with its port from ENGINE_COMPARE_<ENGINE>_PORT if set (tests)."""
    cfg = CONFIGS[name]
    port = os.environ.get(PORT_ENV[cfg.engine])
    return replace(cfg, port=int(port)) if port else cfg


def engine_ports() -> list[int]:
    return sorted({runtime_config(n).port for n in CONFIGS})


def vram_idle_mib() -> int:
    return int(os.environ.get("ENGINE_COMPARE_VRAM_IDLE_MIB", "1500"))


def no_engine_resident(timeout: float | None = None) -> str | None:
    """Wait until every engine port is closed and VRAM used is below the idle threshold.
    None when that holds; otherwise why not (the run must not start another engine)."""
    t = GONE_TIMEOUT_S if timeout is None else timeout
    for port in engine_ports():
        if not wait_until(lambda: not port_open(port), t, f"127.0.0.1:{port} to close"):
            return f"127.0.0.1:{port} is still open"
    limit = vram_idle_mib()

    def idle() -> bool:
        used = vram_used_mib()
        return used is None or used < limit  # None: no nvidia-smi reading, nothing to wait for

    if not wait_until(idle, t, f"VRAM used to drop below {limit} MiB"):
        return (f"VRAM used is {vram_used_mib()} MiB, not below {limit} MiB after {t:.0f} s "
                "(another engine resident?; ENGINE_COMPARE_VRAM_IDLE_MIB overrides the limit)")
    return None


def scripts_dir() -> Path:
    return Path(os.environ.get("SERVE_SCRIPTS_DIR") or ROOT / "scripts")


def log_dir() -> Path:
    return Path(os.environ.get("ENGINE_COMPARE_LOG_DIR") or ROOT / "logs" / "engine-compare")


def _get_json(url: str, timeout: float = 5) -> dict | None:
    """GET url -> JSON body on 200, else None (no auth: /health and Ollama's /api need none)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read() or b"{}") if r.status == 200 else None
    except (urllib.error.URLError, OSError, ValueError):
        return None


class EngineProc(Server):
    """strata_eval.Server (own process group, TERM then group SIGKILL on stop), with extra env,
    output to a log file, and its PID in $ENGINE_COMPARE_PIDFILE for engine_compare.sh."""

    def __init__(self, argv: list[str], port: int, env: dict[str, str], log_path: Path):
        super().__init__(argv, port)
        self.env, self.log_path = env, log_path
        self.pidfile = os.environ.get("ENGINE_COMPARE_PIDFILE")

    def start(self) -> None:
        log("start: " + " ".join(self.argv) + "".join(f" {k}={v}" for k, v in self.env.items()))
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        # Inherited OLLAMA_* (OLLAMA_CONTEXT_LENGTH, OLLAMA_KEEP_ALIVE, ...) would change what is
        # measured: only the configured ones reach the engine.
        base = {k: v for k, v in os.environ.items() if not k.startswith("OLLAMA_")}
        with self.log_path.open("w") as out:
            self.proc = subprocess.Popen(self.argv, cwd=ROOT, stdin=subprocess.DEVNULL,
                                         stdout=out, stderr=subprocess.STDOUT,
                                         env={**base, **self.env}, start_new_session=True)
        if self.pidfile:
            Path(self.pidfile).write_text(f"{self.proc.pid}\n")


class Engine:
    """Adapter: start() / ready() / prepare() / version() / stop() for one config."""

    def __init__(self, cfg: EngineConfig):
        self.cfg = cfg
        self.proc: EngineProc | None = None
        self.log_path = log_dir() / f"{cfg.name}.log"
        self.model: str | None = None  # None: the first model the server lists

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.cfg.port}"

    def argv(self) -> list[str]:
        raise NotImplementedError

    def env(self) -> dict[str, str]:
        return {}

    def start(self) -> None:
        self.proc = EngineProc(self.argv(), self.cfg.port, self.env(), self.log_path)
        self.proc.start()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.alive()

    def ready(self) -> bool:
        return _get_json(f"{self.base_url}/health") is not None

    def prepare(self) -> None:
        """After ready, before any request (Ollama: create and load the model)."""

    def stop(self) -> None:
        if self.proc is not None:
            self.proc.stop()

    def version(self) -> str:
        raise NotImplementedError

    def api_key(self) -> str:
        return read_key()

    def extra_body(self) -> dict:
        return thinking_off_body()

    def context_notes(self) -> list[str]:
        return []

    def log_text(self) -> str:
        try:
            return self.log_path.read_text(errors="replace")
        except OSError:
            return ""

    def _ctx_check(self, per_slot: int | None, where: str) -> list[str]:
        if per_slot is None:
            return [f"context per slot not found ({where}); check it before trusting the "
                    "long-context rows"]
        if per_slot < self.cfg.ctx:
            return [f"WARNING: context per slot is {per_slot} ({where}), below the configured "
                    f"{self.cfg.ctx}: long-context results of this config are not comparable"]
        return []


class StrataEngine(Engine):
    def argv(self) -> list[str]:
        x = dict(self.cfg.extra)
        return [str(scripts_dir() / "serve_strata.sh"), x["quant"], "--ctx", str(self.cfg.ctx),
                "--spec", str(x["spec"]), "--spec-min-p", str(x["spec_min_p"])]

    def env(self) -> dict[str, str]:
        return {"STRATA_PORT": str(self.cfg.port)}

    def ready(self) -> bool:
        h = _get_json(f"{self.base_url}/health")
        return h is not None and h.get("loaded") is True  # as engine_compare.sh's restore

    def version(self) -> str:
        try:
            return parse_env(STRATA_ENV.read_text()).get("STRATA_COMMIT", "unknown")[:9]
        except OSError:
            return "unknown"

    def extra_body(self) -> dict:
        return thinking_off_body(STRATA_CLIENT_ENV)

    def context_notes(self) -> list[str]:
        h = _get_json(f"{self.base_url}/health") or {}
        ctx = h.get("max_context")
        notes = [] if ctx is None else [f"Strata /health max_context {ctx} (1 slot)"]
        return notes + self._ctx_check(ctx, "Strata /health max_context")


# llama.cpp f7c9e791e: "srv    load_model: initializing, n_slots = 4, n_ctx_slot = 196608,
# kv_unified = 'true'". Older builds: one "new slot, n_ctx = N" line per slot, or n_ctx_seq.
_LLAMA_INIT = re.compile(r"n_slots\s*=\s*(\d+),\s*n_ctx_slot\s*=\s*(\d+)"
                         r"(?:,\s*kv_unified\s*=\s*'?(true|false)'?)?")
_LLAMA_SLOT = re.compile(r"new slot.*?n_ctx(?:_slot)?\s*=\s*(\d+)")
_LLAMA_SEQ = re.compile(r"n_ctx_seq\s*=\s*(\d+)")


class LlamaCtx(NamedTuple):
    n_slots: int | None
    n_ctx_slot: int | None
    kv_unified: bool | None  # None: the log does not say


def parse_llama_ctx(text: str) -> LlamaCtx:
    """Slot count, per-slot context and KV layout from a llama-server log (last load wins)."""
    init = _LLAMA_INIT.findall(text)
    if init:
        n, ctx, unified = init[-1]
        return LlamaCtx(int(n), int(ctx), None if not unified else unified == "true")
    slots = [int(x) for x in _LLAMA_SLOT.findall(text)]
    if slots:
        return LlamaCtx(len(slots), min(slots), None)
    seq = _LLAMA_SEQ.findall(text)
    return LlamaCtx(None, int(seq[0]) if seq else None, None)


def llama_ctx_notes(c: LlamaCtx) -> str:
    q = lambda x: "?" if x is None else x  # noqa: E731
    note = f"llama-server log: {q(c.n_slots)} slot(s), n_ctx_slot {q(c.n_ctx_slot)} per slot"
    if c.kv_unified is True:
        note += (f"; kv_unified true: one KV pool shared by all slots, so {q(c.n_ctx_slot)} is "
                 "a per-request cap that concurrent requests share, not a reservation per slot")
    elif c.kv_unified is False:
        note += "; kv_unified false: each slot has its own KV cache"
    return note


class LlamaEngine(Engine):
    def argv(self) -> list[str]:
        return [str(scripts_dir() / "serve.sh"), str(self.cfg.preset)]

    def env(self) -> dict[str, str]:
        e = {"LLM_PORT": str(self.cfg.port)}
        if self.cfg.parallel > 1:
            e["LLM_PARALLEL"] = str(self.cfg.parallel)
        return e

    def version(self) -> str:
        return llama_head() or "unknown"

    def context_notes(self) -> list[str]:
        c = parse_llama_ctx(self.log_text())
        return [llama_ctx_notes(c)] + self._ctx_check(c.n_ctx_slot,
                                                      f"llama-server log {self.log_path}")


def ollama_settings() -> dict[str, str]:
    return parse_env(OLLAMA_ENV.read_text()) if OLLAMA_ENV.exists() else {}


def _repo_path(p: str) -> Path:
    path = Path(os.path.expanduser(p))
    return path if path.is_absolute() else ROOT / path


def ollama_bin() -> Path:
    if os.environ.get("OLLAMA_BIN"):
        return Path(os.environ["OLLAMA_BIN"])
    s = ollama_settings()
    d = s.get("OLLAMA_DIR", "").replace("<ver>", s.get("OLLAMA_VERSION", ""))
    return _repo_path(d) / "bin" / "ollama"


class OllamaEngine(Engine):
    def __init__(self, cfg: EngineConfig):
        super().__init__(cfg)
        self.name = f"qwen4-3090-{cfg.ctx}-p{cfg.parallel}"
        self.modelfile = log_dir() / f"{self.name}.Modelfile"
        self.created = False

    def argv(self) -> list[str]:
        return [str(ollama_bin()), "serve"]

    def env(self) -> dict[str, str]:
        return {**ollama_server_env(self.cfg), "OLLAMA_MODELS": str(OLLAMA_STORE)}

    def _cli_env(self) -> dict[str, str]:
        return {**os.environ, "OLLAMA_HOST": f"127.0.0.1:{self.cfg.port}"}

    def ready(self) -> bool:
        return _get_json(f"{self.base_url}/api/version") is not None

    def _arch_check(self, msg: str) -> None:
        text = f"{msg}\n{self.log_text()[-20000:]}"
        if re.search(r"(unknown|unsupported)[^\n]*architecture", text, re.I):
            line = next((l for l in text.splitlines()
                         if re.search(r"architecture", l, re.I)), msg)
            raise ArchitectureUnsupported(line.strip()[:300])

    def prepare(self) -> None:
        gguf = _repo_path(ollama_settings().get("OLLAMA_MODEL_FILE", ""))
        if not gguf.is_file():
            raise RuntimeError(f"merged GGUF not found: {gguf} (run scripts/setup_ollama.sh)")
        self.modelfile.parent.mkdir(parents=True, exist_ok=True)
        self.modelfile.write_text(modelfile_text(gguf, self.cfg.ctx))
        log(f"ollama create {self.name} -f {self.modelfile}")
        r = subprocess.run([str(ollama_bin()), "create", self.name, "-f", str(self.modelfile)],
                           cwd=ROOT, env=self._cli_env(), capture_output=True, text=True,
                           timeout=3600)
        if r.returncode != 0:
            out = " ".join((r.stdout + r.stderr).split())[-500:]
            self._arch_check(out)
            raise RuntimeError(f"ollama create failed (exit {r.returncode}): {out}")
        self.created = True
        log(f"loading {self.name}")
        req = urllib.request.Request(
            f"{self.base_url}/api/generate",
            data=json.dumps({"model": self.name, "keep_alive": "60m"}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=OLLAMA_LOAD_TIMEOUT_S) as resp:
                resp.read()
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            try:
                msg = json.loads(body).get("error") or body
            except ValueError:
                msg = body
            self._arch_check(msg)
            raise RuntimeError(f"model did not load: HTTP {e.code}: {msg[:300]}") from None
        listed = (_get_json(f"{self.base_url}/v1/models") or {}).get("data") or []
        ids = [m.get("id", "") for m in listed]
        self.model = next((i for i in ids if i.split(":")[0] == self.name), None)
        if self.model is None:
            raise RuntimeError(f"{self.name} not in /v1/models: {ids}")

    def version(self) -> str:
        v = (_get_json(f"{self.base_url}/api/version") or {}).get("version")
        return v or ollama_settings().get("OLLAMA_VERSION") or "unknown"

    def api_key(self) -> str:
        return "unused"  # Ollama has no key auth; the real key is never sent to it

    def extra_body(self) -> dict:
        return dict(OLLAMA_THINKING_OFF)

    def context_notes(self) -> list[str]:
        ps = (_get_json(f"{self.base_url}/api/ps") or {}).get("models") or []
        m = next((x for x in ps if str(x.get("name", "")).split(":")[0] == self.name), None)
        notes, ctx = [], None
        if m is not None:
            ctx = m.get("context_length")
            notes.append(f"ollama /api/ps context_length {ctx if ctx is not None else '?'} "
                         f"(num_ctx {self.cfg.ctx}, OLLAMA_NUM_PARALLEL {self.cfg.parallel})")
            size, vram = m.get("size"), m.get("size_vram")
            if size and vram is not None:
                mib = 1024 * 1024
                notes.append(f"ollama: {vram // mib} of {size // mib} MiB in VRAM"
                             + ("" if vram >= size else " (part of the model on the CPU)"))
        else:
            notes.append(f"ollama /api/ps does not list {self.name}")
        return notes + self._ctx_check(ctx, "ollama /api/ps")

    def stop(self) -> None:
        if self.created and self.alive():
            log(f"ollama stop {self.name}")
            try:
                subprocess.run([str(ollama_bin()), "stop", self.name], cwd=ROOT,
                               env=self._cli_env(), capture_output=True, timeout=120)
            except (OSError, subprocess.SubprocessError) as e:
                log(f"ollama stop failed: {type(e).__name__}: {e}")
        super().stop()


ENGINES = {"strata": StrataEngine, "llama.cpp": LlamaEngine, "ollama": OllamaEngine}


def make_engine(cfg: EngineConfig) -> Engine:
    return ENGINES[cfg.engine](cfg)


def live_argv(eng: Engine) -> list[str]:
    argv = [sys.executable, str(ROOT / "scripts" / "strata_live_checks.py"),
            "--base-url", f"{eng.base_url}/v1", "--extra-body", json.dumps(eng.extra_body())]
    if eng.cfg.ctx > LONG_CTX_MIN:
        argv += ["--long-ctx", str(eng.cfg.ctx)]
    if isinstance(eng, OllamaEngine):
        argv.append("--no-key")
    return argv


def parse_live(output: str) -> dict[str, str]:
    """strata_live_checks.py lines -> check: "ok" | "FAIL <detail>" | NEEDS_PROXY."""
    out = {}
    for line in output.splitlines():
        m = re.match(r"^([a-z0-9_]+): (ok|FAIL|needs proxy)\b(.*)$", line.strip())
        if m:
            name, word, rest = m.groups()
            out[name] = (f"FAIL{rest}" if word == "FAIL" else
                         NEEDS_PROXY if word == NEEDS_PROXY else "ok")
    return out


def _memory(peak: dict) -> dict:
    return {"peak_vram_mib": peak.get("vram_mib"), "peak_rss_mib": peak.get("rss_mib"),
            "own_swap_mib": peak.get("proc_swap_mib"),
            "system_swap_growth_mib": peak.get("swap_growth_mib")}


def _record_config(cfg: EngineConfig, extra_body: dict) -> dict:
    return {"compare": cfg.name, "quant": QUANT, "ctx": cfg.ctx, "parallel": cfg.parallel,
            **dict(cfg.extra), "thinking_off": json.dumps(extra_body, sort_keys=True)}


def _openai(eng: Engine):
    from openai import OpenAI
    return OpenAI(base_url=f"{eng.base_url}/v1", api_key=eng.api_key(),
                  timeout=REQUEST_TIMEOUT_S)


def _wait_ready(eng: Engine, mon: MemMonitor) -> bool:
    deadline = time.monotonic() + READY_TIMEOUT_S
    while time.monotonic() < deadline:
        if not eng.alive() or mon.exceeded:
            return False
        if eng.ready():
            return True
        time.sleep(1)
    return False


def run_config(cfg: EngineConfig, runs: int = RUNS, skip_live: bool = False) -> ConfigResult:
    """One config, start to stop. A failure becomes the result's error (the run goes on), except
    ArchitectureUnsupported / RunAbort / Interrupted, which end the run; the engine is stopped
    either way."""
    res = ConfigResult(cfg, None, {}, {}, {}, {}, None, [])
    busy = no_engine_resident()
    if busy:
        raise RunAbort(f"not starting {cfg.name}: {busy}")
    log(f"=== {cfg.name}: {cfg.engine}, ctx {cfg.ctx} per slot, {cfg.slots_text}, "
        f"port {cfg.port}")
    eng = make_engine(cfg)
    passing: list[dict] = []  # records for results.jsonl, written once the memory peaks are known
    mon: MemMonitor | None = None
    try:
        eng.start()
        mon = MemMonitor(eng.proc.pid, read_vram=lambda: vram_used_mib(),
                         read_swap=swap_used_mib, read_proc_swap=tree_swap_mib)
        with mon:
            if not _wait_ready(eng, mon):
                res.error = (SWAP_ERROR if mon.exceeded else
                             f"did not start (exit {eng.proc.exit_code()}); log {eng.log_path}")
                return res
            eng.prepare()
            res.version = eng.version()
            res.notes += eng.context_notes()
            for n in res.notes:
                log(n)
            extra = eng.extra_body()
            if not extra:
                res.notes.append("WARNING: no thinking-off field for this engine; thinking on")
            config = _record_config(cfg, extra)
            preset = cfg.preset or cfg.name

            def workloads() -> None:
                fd, tmp = tempfile.mkstemp(prefix="engine-compare-", suffix=".jsonl")
                os.close(fd)
                try:
                    recs = bench_endpoint(f"{eng.base_url}/v1", eng.api_key(), cfg.engine,
                                          res.version, preset, config, WORKLOADS, runs=runs,
                                          extra_body=extra, results_path=Path(tmp),
                                          model=eng.model)
                except Exception as e:  # nothing measured: every workload failed
                    for w in WORKLOADS:
                        res.workloads[w] = {"workload": w, "ok": False,
                                            "error": f"{type(e).__name__}: {e}"}
                    raise
                finally:
                    Path(tmp).unlink(missing_ok=True)
                for r in recs:
                    if not r.get("ok") and not r.get("error"):
                        r["error"] = r.get("problem") or "output check failed"
                    res.workloads[r["workload"]] = r
                    if r.get("ok"):
                        passing.append(r)

            def scenarios() -> None:
                model = eng.model or _openai(eng).models.list().data[0].id
                for name in SCENARIOS:
                    log(f"scenario {name}")
                    try:
                        s = run_scenario(lambda: _openai(eng), model, name, extra,
                                         offset_s=CHAT_OFFSET_S)
                    except Exception as e:
                        s = {"scenario": name, "wall_s": None, "ok": False, "requests": [
                            {"workload": name, "ok": False, "error": f"{type(e).__name__}: {e}"}]}
                    res.scenarios[name] = s
                    log(f"  {name}: wall {s.get('wall_s')} s ok={s.get('ok')}")
                    if s.get("ok"):
                        passing.append(make_scenario_record(cfg.engine, res.version, preset,
                                                            config, s))

            def live() -> None:
                r = subprocess.run(live_argv(eng), cwd=ROOT, capture_output=True, text=True,
                                   timeout=LIVE_TIMEOUT_S)
                print(r.stdout, end="", flush=True)
                res.live.update(parse_live(r.stdout))
                if not res.live:
                    res.notes.append(f"live checks printed nothing (exit {r.returncode}): "
                                     f"{' '.join(r.stderr.split())[-300:]}")

            steps = [("workloads", workloads), ("scenarios", scenarios)]
            if not skip_live:
                steps.append(("live checks", live))
            for name, step in steps:
                if mon.exceeded or not eng.alive():
                    break
                try:
                    step()
                except Exception as e:  # record it, go on with the next step
                    res.notes.append(f"{name}: {type(e).__name__}: {e}")
                    log(f"{name} failed: {type(e).__name__}: {e}")
            if mon.exceeded:
                res.error = SWAP_ERROR
            elif not eng.alive():
                res.error = f"engine exited during the run (exit {eng.proc.exit_code()})"
    except (ArchitectureUnsupported, RunAbort):
        raise
    except Exception as e:
        res.error = f"{type(e).__name__}: {e}"
    finally:
        log(f"stopping {cfg.name}")
        eng.stop()
        if mon is not None:
            res.memory = _memory(mon.peak())
        for rec in passing:
            rec["config"] = {**rec["config"], **res.memory}
            append_record(rec, RESULTS)
        if res.error:
            log(f"{cfg.name} failed: {res.error}")
    return res


def write_summary(results: dict[str, ConfigResult], meta: dict) -> None:
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text(render_summary(results, verdict(results), meta))


def run_meta(names: list[str], runs: int, skip_live: bool) -> dict:
    return {"date": dt.datetime.now().isoformat(timespec="seconds"),
            "machine": socket.gethostname(), "configs": ", ".join(names), "runs": runs,
            "live checks": "skipped" if skip_live else "run"}


def run_configs(names: list[str], runs: int = RUNS, skip_live: bool = False,
                results: dict | None = None, meta: dict | None = None) -> dict:
    """Each config in turn, into `results`; the summary is rewritten after each one, so a run
    that is cut short leaves the configs it finished."""
    meta = run_meta(names, runs, skip_live) if meta is None else meta
    results = {} if results is None else results
    for name in names:
        results[name] = run_config(runtime_config(name), runs, skip_live)
        write_summary(results, meta)
    return results


def parse_only(value: str) -> list[str]:
    wanted = [v.strip() for v in value.split(",") if v.strip()]
    unknown = [v for v in wanted if v not in CONFIGS]
    if unknown or not wanted:
        raise argparse.ArgumentTypeError(
            f"unknown config(s) {', '.join(unknown) or '(none)'}; known: {', '.join(CONFIGS)}")
    return [n for n in CONFIGS if n in wanted]  # always in CONFIGS order


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Strata vs llama.cpp vs Ollama on the 3090 "
                                             "(run by engine_compare.sh)")
    ap.add_argument("--only", type=parse_only, default=list(CONFIGS),
                    help=f"comma-separated configs, run in this order: {','.join(CONFIGS)}")
    ap.add_argument("--runs", type=int, default=RUNS, help="runs per workload (median)")
    ap.add_argument("--skip-live", action="store_true", help="skip strata_live_checks.py")
    args = ap.parse_args(argv)

    def on_signal(signum, _frame):
        # Once: a second signal must not cut the engine's stop (in run_config's finally) short.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise Interrupted(signum)

    previous = {s: signal.signal(s, on_signal) for s in (signal.SIGINT, signal.SIGTERM)}
    rc, aborted = 1, None
    results: dict[str, ConfigResult] = {}
    meta = run_meta(args.only, args.runs, args.skip_live)
    try:
        run_configs(args.only, args.runs, args.skip_live, results, meta)
        log(f"wrote {SUMMARY}")
        log(overall_line(verdict(results)))
        rc = 0
    except Interrupted as e:
        aborted = f"interrupted by signal {e.args[0]}"
        log(f"{aborted}; the engine that was up has been stopped")
        rc = 130
    except ArchitectureUnsupported as e:
        aborted = f"Ollama cannot load this model's architecture: {e}"
        # A result, not a gap: every Ollama config that didn't finish fails with this error.
        for n in args.only:
            if CONFIGS[n].engine == "ollama" and n not in results:
                results[n] = ConfigResult(CONFIGS[n], None, {}, {}, {}, {}, aborted, [])
        log(f"ABORT: {aborted}; it cannot replace Strata on this version")
        rc = 1
    except RunAbort as e:
        aborted = str(e)
        log(f"ABORT: {e}")
        rc = 1
    finally:
        for s, h in previous.items():
            signal.signal(s, h)
    if aborted:
        # Never leave an earlier run's summary in place: write what this run finished.
        try:
            write_summary(results, {**meta, "aborted": aborted})
            log(f"wrote {SUMMARY} (aborted run)")
        except Exception as e:
            log(f"summary not written: {type(e).__name__}: {e}")
    try:
        write_report()  # docs/benchmarks.md, from whatever results.jsonl now holds
    except Exception as e:
        log(f"bench.report failed: {type(e).__name__}: {e}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
