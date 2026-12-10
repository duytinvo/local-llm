"""bench.concurrency: the two parallel scenarios, against tests/fake_openai_server.py."""
import asyncio
import threading
from contextlib import contextmanager

import pytest
from aiohttp import web
from fake_openai_server import make_fake_app
from openai import OpenAI

from bench import concurrency, report


@contextmanager
def fake_server(**cfg):
    """Run the fake on an ephemeral port in its own thread; yields (base_url, app)."""
    app = make_fake_app()
    app["cfg"].update(cfg)
    loop = asyncio.new_event_loop()
    started = threading.Event()
    box: dict = {}

    async def serve():
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        box["port"] = site._server.sockets[0].getsockname()[1]
        box["runner"] = runner
        started.set()

    def thread_main():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(serve())
        loop.run_forever()

    t = threading.Thread(target=thread_main, daemon=True)
    t.start()
    assert started.wait(10)
    try:
        yield f"http://127.0.0.1:{box['port']}/v1", app
    finally:
        asyncio.run_coroutine_threadsafe(box["runner"].cleanup(), loop).result(10)
        loop.call_soon_threadsafe(loop.stop)
        t.join(10)


def factory(base_url):
    return lambda: OpenAI(base_url=base_url, api_key="x", max_retries=0)


LONG_CHARS = 100_000  # long100k's prompt is ~250K chars, prose's well under 1K


def long_vs_short(long_delay=0.3, long_prompt_tokens=96_000):
    """request_cfg: the long100k request is slow (10 x long_delay) and reports a full prompt."""
    def pick(req):
        size = sum(len(m.get("content") or "") for m in req.get("messages") or [])
        if size > LONG_CHARS:
            return {"chunks": 10, "delay": long_delay,
                    "stream_prompt_tokens": long_prompt_tokens}
        return {"chunks": 5, "delay": 0.02}
    return pick


# --- two_agents ---------------------------------------------------------------------------

def test_two_agents_overlap_on_parallel_server():
    with fake_server(chunks=10, delay=0.1) as (url, _):
        r = concurrency.run_scenario(factory(url), "fake-model", "two_agents", None)
    assert r["scenario"] == "two_agents"
    assert r["ok"] is True
    assert [q["workload"] for q in r["requests"]] == ["code", "code"]
    assert all(q["ok"] and q["error"] is None for q in r["requests"])
    assert all(0.9 <= q["total_s"] < 1.5 for q in r["requests"])
    assert 0.9 <= r["wall_s"] < 1.5


def test_two_agents_queue_on_serialized_server():
    with fake_server(chunks=10, delay=0.1, serialize=True) as (url, _):
        r = concurrency.run_scenario(factory(url), "fake-model", "two_agents", None)
    assert r["ok"] is True
    assert r["wall_s"] >= 1.8
    # One of the two waited for the other: its TTFT includes the whole first request.
    assert max(q["ttft_s"] for q in r["requests"]) >= 0.9


def test_request_fields():
    with fake_server(chunks=3, delay=0.01) as (url, _):
        r = concurrency.run_scenario(factory(url), "fake-model", "two_agents", None)
    for q in r["requests"]:
        assert {"workload", "ttft_s", "decode_tps", "total_s", "prompt_tokens",
                "ok", "error"} <= q.keys()
        assert q["prompt_tokens"] == 7


# --- chat_behind_doc ----------------------------------------------------------------------

def test_chat_behind_doc_short_waits_when_serialized():
    with fake_server(serialize=True, request_cfg=long_vs_short()) as (url, _):
        r = concurrency.run_scenario(factory(url), "fake-model", "chat_behind_doc", None,
                                     offset_s=0.5)
    long, short = r["requests"]
    assert (long["workload"], short["workload"]) == ("long100k", "prose")
    assert r["ok"] is True
    assert long["total_s"] >= 2.9
    # The short request queued behind the long one: it waited out the rest of it.
    assert short["ttft_s"] >= long["total_s"] - 0.5 - 0.2
    assert r["wall_s"] >= long["total_s"]


def test_chat_behind_doc_short_fast_when_parallel():
    with fake_server(request_cfg=long_vs_short()) as (url, _):
        r = concurrency.run_scenario(factory(url), "fake-model", "chat_behind_doc", None,
                                     offset_s=0.5)
    long, short = r["requests"]
    assert r["ok"] is True
    assert short["ttft_s"] < 0.5
    assert short["total_s"] < long["total_s"] / 2
    # The short one started offset_s after the long one, so it ends within the long one.
    assert long["total_s"] - 0.2 <= r["wall_s"] < long["total_s"] + 0.3


def test_chat_behind_doc_flags_truncated_long():
    with fake_server(request_cfg=long_vs_short(long_delay=0.02, long_prompt_tokens=5000)) as (url, _):
        r = concurrency.run_scenario(factory(url), "fake-model", "chat_behind_doc", None,
                                     offset_s=0.1)
    long, short = r["requests"]
    assert long["ok"] is False
    assert long["error"] == "prompt truncated: 5000 < 90000 tokens"
    assert short["ok"] is True
    assert r["ok"] is False


def test_request_exception_is_recorded_not_raised():
    with fake_server(chunks=3, delay=0.01) as (url, _):
        def bad_factory():
            return OpenAI(base_url=url, api_key="x", max_retries=0,
                          default_headers={"X-Fake-Status": "500"})
        r = concurrency.run_scenario(bad_factory, "fake-model", "two_agents", None)
    assert r["ok"] is False
    assert all(q["ok"] is False and "InternalServerError" in q["error"] for q in r["requests"])
    assert all(q["total_s"] is not None for q in r["requests"])


def test_unknown_scenario_rejected():
    with pytest.raises(ValueError):
        concurrency.run_scenario(lambda: None, "m", "three_agents", None)


def test_extra_body_is_sent():
    seen = []

    def spy(req):
        seen.append(req.get("chat_template_kwargs"))
        return {}

    with fake_server(chunks=2, delay=0.01, request_cfg=spy) as (url, _):
        concurrency.run_scenario(factory(url), "fake-model", "two_agents",
                                 {"chat_template_kwargs": {"enable_thinking": False}})
    assert seen == [{"enable_thinking": False}] * 2


# --- records and report -------------------------------------------------------------------

RESULT = {"scenario": "two_agents", "wall_s": 1.234, "ok": True, "requests": [
    {"workload": "code", "ttft_s": 0.12, "decode_tps": 50.0, "total_s": 1.1,
     "prompt_tokens": 40, "ok": True, "error": None},
    {"workload": "code", "ttft_s": 0.15, "decode_tps": 49.0, "total_s": 1.23,
     "prompt_tokens": 40, "ok": True, "error": None},
]}


def test_make_scenario_record():
    rec = concurrency.make_scenario_record("ollama", "0.13", "fast", {"np": 2}, RESULT)
    for k in ("ts", "machine", "engine", "engine_version", "preset", "config",
              "scenario", "wall_s", "requests", "ok"):
        assert k in rec
    assert rec["scenario"] == "two_agents" and rec["engine"] == "ollama"
    # Readers that key rows by workload (report, strata_eval) still find one.
    assert rec["workload"] == "two_agents"


def test_report_scenario_table_separate():
    wl = dict(machine="desk", engine="llama.cpp", engine_version="abc", preset="fast",
              config={"np": 2}, workload="code", decode_tps=150.2, prefill_tps=2500.0,
              ttft_s=0.4, ok=True, ts="2026-12-10T09:00:00")
    sc = {**concurrency.make_scenario_record("llama.cpp", "abc", "fast", {"np": 2}, RESULT),
          "machine": "desk"}
    md = report.render_markdown([wl, sc])
    assert "### Parallel scenarios" in md
    assert "| llama.cpp abc | fast | np=2 | two_agents | 1.234 | " in md
    assert "code 0.12 / 1.1 s" in md and "code 0.15 / 1.23 s" in md
    all_results = md.split("### All results")[1].split("### Parallel scenarios")[0]
    assert "two_agents" not in all_results
    assert "| code |" in all_results


def test_report_without_scenarios_has_no_scenario_table():
    wl = dict(machine="desk", engine="llama.cpp", engine_version="abc", preset="fast",
              config={}, workload="code", decode_tps=1.0, prefill_tps=1.0, ttft_s=0.4,
              ok=True, ts="t")
    assert "Parallel scenarios" not in report.render_markdown([wl])


def test_report_failed_scenario_shows_error():
    bad = {**RESULT, "ok": False, "requests": [
        {**RESULT["requests"][0], "workload": "long100k", "ok": False,
         "error": "prompt truncated: 5000 < 90000 tokens"},
        RESULT["requests"][1]]}
    sc = {**concurrency.make_scenario_record("ollama", "v", "fast", {}, bad), "machine": "desk"}
    md = report.render_markdown([sc])
    row = next(line for line in md.splitlines() if "| two_agents |" in line)
    assert row.endswith("| ✗ |")
    assert "long100k ✗" in row
