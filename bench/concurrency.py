"""Parallel scenarios: overlapping requests against one OpenAI-compatible endpoint.

two_agents       two `code` requests start together (through a barrier).
chat_behind_doc  a `long100k` request starts; offset_s later a short `prose` request starts.

Each request runs harness.run_once in its own thread with its own client (OpenAI clients
are not guaranteed thread-safe). wall_s runs from the first request's start to the last
one's end; a request's total_s from its own start to its end. A scenario is ok only if
every request is ok, including the long request's truncation check.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Literal

from bench.harness import _r, make_record, run_once
from bench.workloads import WORKLOADS

SCENARIOS: dict[str, list[str]] = {
    "two_agents": ["code", "code"],
    "chat_behind_doc": ["long100k", "prose"],
}


def _one(client, model: str, workload: str, extra_body: dict | None) -> tuple[dict, float, float]:
    """(request result, start, end). Exceptions become a failed result."""
    t0 = time.perf_counter()
    try:
        m = run_once(client, model, WORKLOADS[workload], extra_body)
        error = m.get("problem") or (None if m["ok"] else "output check failed")
    except Exception as e:  # record the failure, keep the scenario's other request
        m = {"ok": False}
        error = f"{type(e).__name__}: {e}"
    t1 = time.perf_counter()
    return ({"workload": workload, "ttft_s": m.get("ttft_s"),
             "decode_tps": m.get("decode_tps"), "total_s": _r(t1 - t0, 3),
             "prompt_tokens": m.get("prompt_tokens"),
             "completion_tokens": m.get("completion_tokens"),
             "ok": bool(m["ok"]), "error": error}, t0, t1)


def run_scenario(client_factory: Callable[[], object], model: str,
                 name: Literal["two_agents", "chat_behind_doc"], extra_body: dict | None,
                 offset_s: float = 2.0) -> dict:
    if name not in SCENARIOS:
        raise ValueError(f"unknown scenario {name!r}; known: {', '.join(SCENARIOS)}")
    workloads = SCENARIOS[name]
    clients = [client_factory() for _ in workloads]  # built before the clock starts
    out: list[tuple[dict, float, float] | None] = [None] * len(workloads)
    barrier = threading.Barrier(len(workloads))
    first_start = threading.Event()
    first_t0: list[float] = []

    def worker(i: int) -> None:
        if name == "two_agents":
            barrier.wait()
        elif i == 0:
            first_t0.append(time.perf_counter())
            first_start.set()
        else:
            first_start.wait()
            time.sleep(max(0.0, first_t0[0] + offset_s - time.perf_counter()))
        out[i] = _one(clients[i], model, workloads[i], extra_body)

    threads = [threading.Thread(target=worker, args=(i,), daemon=True)
               for i in range(len(workloads))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    requests = [o[0] for o in out]
    wall = max(o[2] for o in out) - min(o[1] for o in out)
    return {"scenario": name, "wall_s": _r(wall, 3), "requests": requests,
            "ok": all(r["ok"] for r in requests)}


def make_scenario_record(engine: str, engine_version: str, preset: str, config: dict,
                         result: dict) -> dict:
    """A results.jsonl row. workload is the scenario name, so readers keyed by workload
    (bench.report, strata_eval) tolerate it; bench.report tells the two apart by "scenario"."""
    return make_record(engine, engine_version, preset, config, result["scenario"], result)
