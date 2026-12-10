"""Engine-agnostic streaming benchmark against any OpenAI-compatible endpoint."""
from __future__ import annotations

import datetime as dt
import json
import secrets
import socket
import statistics
import time
from pathlib import Path

from bench.workloads import WORKLOADS, Workload

RESULTS = Path(__file__).resolve().parent / "results" / "results.jsonl"


def _r(x: float | None, nd: int = 1) -> float | None:
    return None if x is None else round(x, nd)


def compute_metrics(t_start: float, token_times: list[float],
                    prompt_tokens: int | None, completion_tokens: int | None) -> dict:
    if not token_times:
        return {"ttft_s": None, "prefill_tps": None, "decode_tps": None}
    ttft = token_times[0] - t_start
    span = token_times[-1] - token_times[0]
    decode = ((completion_tokens - 1) / span
              if completion_tokens and completion_tokens > 1 and span > 0 else None)
    prefill = prompt_tokens / ttft if prompt_tokens and ttft > 0 else None
    return {"ttft_s": _r(ttft, 3), "prefill_tps": _r(prefill), "decode_tps": _r(decode)}


def median_metrics(runs: list[dict]) -> dict:
    out = {}
    for key, nd in (("ttft_s", 3), ("prefill_tps", 1), ("decode_tps", 1), ("completion_tokens", 0)):
        vals = [r[key] for r in runs if r.get(key) is not None]
        out[key] = None if not vals else _r(statistics.median(vals), nd)
    if out["completion_tokens"] is not None:
        out["completion_tokens"] = int(out["completion_tokens"])
    return out


def prompt_problem(wl: Workload, prompt_tokens: int | None) -> str | None:
    """Why the server's prompt count fails wl's floor, or None. Missing or 0 fails too."""
    floor = wl.min_prompt_tokens
    if floor is None:
        return None
    if not prompt_tokens:
        return "server reported no prompt_tokens; cannot confirm the document was not truncated"
    if prompt_tokens < floor:
        return f"prompt truncated: {prompt_tokens} < {floor} tokens"
    return None


def reasoning_text(delta) -> str:
    """Thinking output in a stream delta: llama.cpp/Strata say reasoning_content, Ollama reasoning."""
    extra = delta.model_extra or {}
    return extra.get("reasoning_content") or extra.get("reasoning") or ""


def completion_tokens_from(usage_ct: int | None, timings: dict | None,
                           chunk_count: int) -> tuple[int | None, str]:
    """Best available completion-token count and where it came from."""
    if usage_ct is not None:
        return usage_ct, "usage"
    if timings and timings.get("predicted_n") is not None:
        return timings["predicted_n"], "timings"
    return chunk_count, "chunks"


def run_once(client, model: str, wl: Workload, extra_body: dict | None) -> dict:
    kwargs = dict(
        model=model,
        messages=wl.messages(secrets.token_hex(4)),
        max_tokens=wl.max_tokens,
        temperature=0,
        stream=True,
        stream_options={"include_usage": True},
    )
    if wl.tools:
        kwargs["tools"] = wl.tools
    if extra_body:
        kwargs["extra_body"] = extra_body

    t0 = time.perf_counter()
    times: list[float] = []
    text: list[str] = []
    tool_name: str | None = None
    tool_args: list[str] = []
    usage = None
    timings = None
    for ch in client.chat.completions.create(**kwargs):
        now = time.perf_counter()
        extra = ch.model_extra or {}
        if extra.get("timings"):
            timings = extra["timings"]
        if ch.usage:
            usage = ch.usage
        if not ch.choices:
            continue
        d = ch.choices[0].delta
        reasoning = reasoning_text(d)
        if d.content or reasoning or d.tool_calls:
            times.append(now)
        if d.content:
            text.append(d.content)
        for tc in d.tool_calls or []:
            if tc.function and tc.function.name:
                tool_name = tool_name or tc.function.name
            if tc.function and tc.function.arguments:
                tool_args.append(tc.function.arguments)

    pt = usage.prompt_tokens if usage else None
    if pt is None and timings:
        pt = timings.get("prompt_n")
    ct, token_source = completion_tokens_from(
        usage.completion_tokens if usage else None, timings, len(times))
    m = compute_metrics(t0, times, pt, ct)
    problem = prompt_problem(wl, pt)
    m.update(
        prompt_tokens=pt,
        completion_tokens=ct,
        token_source=token_source,
        server_timings=timings,
        ok=wl.check("".join(text), tool_name, "".join(tool_args)) and problem is None,
        problem=problem,
    )
    return m


def run_workload(client, model: str, wl: Workload, extra_body: dict | None,
                 runs: int = 3, warmup: bool = True) -> dict:
    if warmup:
        run_once(client, model, wl, extra_body)
    results = [run_once(client, model, wl, extra_body) for _ in range(runs)]
    m = median_metrics(results)
    m["ok"] = all(r["ok"] for r in results)
    m["prompt_tokens"] = results[-1]["prompt_tokens"]
    m["token_source"] = results[-1]["token_source"]
    m["server_timings"] = results[-1]["server_timings"]
    problem = next((r["problem"] for r in results if r.get("problem")), None)
    if problem:
        m["error"] = problem
    return m


def make_record(engine: str, engine_version: str, preset: str, config: dict,
                workload: str, metrics: dict) -> dict:
    return {
        "ts": dt.datetime.now().isoformat(timespec="seconds"),
        "machine": socket.gethostname(),
        "engine": engine,
        "engine_version": engine_version,
        "preset": preset,
        "config": config,
        "workload": workload,
        **metrics,
    }


def append_record(rec: dict, path: Path = RESULTS) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(rec) + "\n")


def pick_model(available: list[str], wanted: str | None) -> str:
    """wanted if the server lists it; None means the first listed model."""
    if wanted is None:
        return available[0]
    if wanted not in available:
        raise ValueError(f"model {wanted!r} not served; available: {', '.join(available)}")
    return wanted


def bench_endpoint(base_url: str, api_key: str, engine: str, engine_version: str,
                   preset: str, config: dict, workloads: list[str], runs: int = 3,
                   extra_body: dict | None = None, results_path: Path = RESULTS,
                   model: str | None = None, client=None) -> list[dict]:
    """client is for tests; by default an OpenAI client for base_url is built."""
    if client is None:
        from openai import OpenAI
        client = OpenAI(base_url=base_url, api_key=api_key, timeout=1800)
    model = pick_model([m.id for m in client.models.list().data], model)
    records = []
    for name in workloads:
        try:
            m = run_workload(client, model, WORKLOADS[name], extra_body, runs)
        except Exception as e:  # record the failure, keep benchmarking
            m = {"ok": False, "error": f"{type(e).__name__}: {e}",
                 "ttft_s": None, "prefill_tps": None, "decode_tps": None}
        rec = make_record(engine, engine_version, preset, config, name, m)
        append_record(rec, results_path)
        records.append(rec)
        print(f"  {name:<9} decode={m.get('decode_tps')} prefill={m.get('prefill_tps')} "
              f"ttft={m.get('ttft_s')} ok={m.get('ok')}", flush=True)
    return records
