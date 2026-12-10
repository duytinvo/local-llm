#!/usr/bin/env python3
"""Could Ollama replace Strata on the 3090? Run by scripts/engine_compare.sh, not by hand.

Runs one engine config at a time on its own 127.0.0.1 port (Strata 8081, llama.cpp 8082,
Ollama 11434; never 8080, which is `llm`), on the same weights (UD-IQ4_XS) with thinking off,
and writes bench/results/engine-compare-summary.md with the verdict.

Design: docs/superpowers/specs/2026-12-10-ollama-3090-design.md ("Verdict bar"). Every
criterion is judged on ONE Ollama config (`ollama-2`, the one you would deploy); `ollama-1` and
`llama.cpp-np2` are judged against the same bar for information only.

This part is pure (configs, verdict, summary); the runtime that starts engines comes after it.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from strata_eval import _EPS, _fmt_ratio, _ratio, _v  # noqa: E402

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


CONFIGS: dict[str, EngineConfig] = {
    c.name: c for c in [
        EngineConfig("strata", "strata", 8081, 196608, 1, "max", False,
                     (("quant", "UD-IQ4_XS"), ("spec", 3), ("spec_min_p", 0.35))),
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
NEEDS_PROXY = "needs proxy"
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


def _absent(label: str, threshold: str, value: str, baseline: str, who: str,
            cand: ConfigResult | None, what: str) -> Criterion:
    """The judged config's value is missing. If it was attempted and errored (did not start, did
    not fit, died) that is a result: FAIL. With no ConfigResult at all: undecided."""
    if cand is not None and cand.error:
        return Criterion(label, threshold, value, baseline, None, False,
                         f"{who} did not run: {cand.error}")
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
                     f"{pt} prompt tokens with {cand.config.parallel} slot(s) of "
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
    if swap is None:
        return _absent(label, threshold, value, baseline, who, cand, "own swap")
    return Criterion(label, threshold, value, baseline, None, swap <= limit,
                     f"peak own swap {swap} MiB")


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
    value = f"{sum(v == 'ok' for v in live.values())}/{len(live)} ok" if live else "—"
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
                   error is None and all(c.passed is True for c in criteria.values()), error)


def _result_word(passed: bool | None) -> str:
    return "undecided" if passed is None else ("PASS" if passed else "FAIL")


def overall_line(v: Verdict) -> str:
    q = f"Could Ollama ({CANDIDATE}) replace Strata?"
    extra = f"; undecided: {', '.join(v.undecided)}" if v.undecided else ""
    if v.error:
        failed = f"; failed {', '.join(v.failed)}" if v.failed else ""
        return f"**{q} FAIL**: {CANDIDATE} did not run: {v.error}{failed}{extra}."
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
         f"{c.parallel} slot(s), preset {_v(c.preset)}"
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
    L += [f"- workloads: {' '.join(WORKLOADS)}, median of {RUNS}; scenarios: "
          f"{', '.join(SCENARIOS)}; UD-IQ4_XS, thinking off, one engine resident at a time",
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
