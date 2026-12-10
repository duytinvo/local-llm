import json

import pytest
from openai.types.chat import ChatCompletionChunk

from bench import harness
from bench.workloads import WORKLOADS, make_document


def test_compute_metrics_basic():
    m = harness.compute_metrics(0.0, [0.5, 1.5, 2.5], prompt_tokens=1000, completion_tokens=201)
    assert m == {"ttft_s": 0.5, "prefill_tps": 2000.0, "decode_tps": 100.0}


def test_compute_metrics_no_tokens():
    assert harness.compute_metrics(0.0, [], 10, 0) == {
        "ttft_s": None, "prefill_tps": None, "decode_tps": None,
    }


def test_compute_metrics_single_token_has_no_decode():
    m = harness.compute_metrics(0.0, [0.2], 10, 1)
    assert m["decode_tps"] is None and m["ttft_s"] == 0.2


def test_median_metrics_ignores_none():
    runs = [
        {"ttft_s": 0.1, "prefill_tps": None, "decode_tps": 100.0, "completion_tokens": 512},
        {"ttft_s": 0.3, "prefill_tps": None, "decode_tps": 120.0, "completion_tokens": 512},
        {"ttft_s": 0.2, "prefill_tps": None, "decode_tps": None, "completion_tokens": 512},
    ]
    m = harness.median_metrics(runs)
    assert m["ttft_s"] == 0.2
    assert m["decode_tps"] == 110.0
    assert m["prefill_tps"] is None
    assert m["completion_tokens"] == 512


def test_make_document_deterministic_and_sized():
    a = make_document(2000, seed=1)
    assert a == make_document(2000, seed=1)
    assert a != make_document(2000, seed=2)
    assert 4_500 <= len(a) <= 5_500


def test_make_document_matches_calibrated_char_budget():
    # ~2.5 chars/token measured on Qwen4 (128K chars -> ~51K tokens)
    assert 225_000 <= len(make_document(100_000)) <= 275_000
    assert 72_000 <= len(make_document(32_000)) <= 88_000


def test_workloads_defined_and_checks():
    assert set(WORKLOADS) == {"code", "prose", "tool", "long32k", "long100k"}
    tool = WORKLOADS["tool"]
    assert tool.check("", "get_weather", '{"city": "Paris"}') is True
    assert tool.check("", None, "") is False
    assert WORKLOADS["code"].check("def f(): pass", None, "") is True
    assert WORKLOADS["code"].check("   ", None, "") is False


def test_messages_include_nonce_to_defeat_prompt_cache():
    wl = WORKLOADS["code"]
    a = wl.messages("n1")[0]["content"]
    b = wl.messages("n2")[0]["content"]
    assert a != b and a.startswith("[run n1]")


def test_make_record_has_all_fields():
    r = harness.make_record("llama.cpp", "abc", "fast", {"mtp_n": 2}, "code",
                            {"decode_tps": 100.0, "ok": True})
    for k in ("ts", "machine", "engine", "engine_version", "preset", "config",
              "workload", "decode_tps", "ok"):
        assert k in r


def test_append_record(tmp_path):
    p = tmp_path / "sub" / "r.jsonl"
    harness.append_record({"a": 1}, p)
    harness.append_record({"a": 2}, p)
    assert [json.loads(line)["a"] for line in p.read_text().splitlines()] == [1, 2]


# --- fake OpenAI client (no server needed) -------------------------------------------

def _chunk(delta=None, usage=None):
    d = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m",
         "choices": [] if delta is None else [{"index": 0, "delta": delta, "finish_reason": None}]}
    if usage is not None:
        d["usage"] = usage
    return ChatCompletionChunk.model_validate(d)


def _usage(prompt, completion=1):
    return {"prompt_tokens": prompt, "completion_tokens": completion,
            "total_tokens": prompt + completion}


class FakeClient:
    """client.chat.completions.create(**kw) -> iter(chunks); client.models.list().data -> ids.

    models_used records the `model` kwarg of every create() call."""

    def __init__(self, chunks, model_ids=("fake-model",)):
        self._chunks = list(chunks)
        self.models_used: set[str] = set()
        outer = self

        class _Completions:
            def create(self, **kw):
                outer.models_used.add(kw["model"])
                return iter(list(outer._chunks))

        class _Chat:
            completions = _Completions()

        class _Models:
            def list(self):
                return type("Page", (), {"data": [type("M", (), {"id": i})() for i in model_ids]})()

        self.chat = _Chat()
        self.models = _Models()


# --- Task 1: truncation check ---------------------------------------------------------

def test_long_workloads_declare_floors():
    assert WORKLOADS["long32k"].min_prompt_tokens == 28_000
    assert WORKLOADS["long100k"].min_prompt_tokens == 90_000
    assert all(WORKLOADS[w].min_prompt_tokens is None for w in ("code", "prose", "tool"))


def test_prompt_problem_floor():
    wl = WORKLOADS["long32k"]
    assert harness.prompt_problem(wl, 30_902) is None
    assert harness.prompt_problem(wl, 28_000) is None
    assert harness.prompt_problem(wl, 27_999) == "prompt truncated: 27999 < 28000 tokens"
    assert harness.prompt_problem(WORKLOADS["code"], None) is None


def test_prompt_problem_zero_counts_as_missing():
    assert "no prompt_tokens" in harness.prompt_problem(WORKLOADS["long100k"], 0)
    assert "no prompt_tokens" in harness.prompt_problem(WORKLOADS["long100k"], None)


def test_truncated_long_run_is_not_ok():
    c = FakeClient([_chunk({"content": "In 1801 ..."}), _chunk(usage=_usage(4096))])
    r = harness.run_once(c, "m", WORKLOADS["long32k"], None)
    assert r["ok"] is False and r["problem"] == "prompt truncated: 4096 < 28000 tokens"


def test_full_long_run_is_ok():
    c = FakeClient([_chunk({"content": "In 1801 ..."}), _chunk(usage=_usage(30_902))])
    r = harness.run_once(c, "m", WORKLOADS["long32k"], None)
    assert r["ok"] is True and r["problem"] is None


def test_long_workload_without_usage_fails():
    r = harness.run_once(FakeClient([_chunk({"content": "x"})]), "m", WORKLOADS["long32k"], None)
    assert r["ok"] is False and "no prompt_tokens" in r["problem"]


def test_short_workload_without_usage_still_ok():
    r = harness.run_once(FakeClient([_chunk({"content": "x"})]), "m", WORKLOADS["code"], None)
    assert r["ok"] is True and r["problem"] is None


def test_run_workload_surfaces_prompt_problem():
    c = FakeClient([_chunk({"content": "x"}), _chunk(usage=_usage(100))])
    m = harness.run_workload(c, "m", WORKLOADS["long100k"], None, runs=2)
    assert m["ok"] is False and m["error"] == "prompt truncated: 100 < 90000 tokens"


def test_run_workload_without_problem_has_no_error():
    c = FakeClient([_chunk({"content": "x"}), _chunk(usage=_usage(10))])
    m = harness.run_workload(c, "m", WORKLOADS["code"], None, runs=1)
    assert m["ok"] is True and "error" not in m


# --- Task 2: thinking output under either field name -----------------------------------

def _delta(fields):
    return _chunk(fields).choices[0].delta


def test_reasoning_text_reads_both_names():
    assert harness.reasoning_text(_delta({"reasoning_content": "a"})) == "a"
    assert harness.reasoning_text(_delta({"reasoning": "b"})) == "b"
    assert harness.reasoning_text(_delta({"content": "c"})) == ""
    assert harness.reasoning_text(_delta({"reasoning": None})) == ""


def test_reasoning_field_counts_toward_ttft(monkeypatch):
    ticks = iter([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
    monkeypatch.setattr(harness.time, "perf_counter", lambda: next(ticks))
    c = FakeClient([_chunk({"reasoning": "think"}), _chunk({"content": "x"}),
                    _chunk(usage=_usage(10, 2))])
    r = harness.run_once(c, "m", WORKLOADS["code"], None)
    assert r["ttft_s"] == 1.0  # the first chunk, which is thinking output


def test_reasoning_only_stream_times_but_fails_check():
    c = FakeClient([_chunk({"reasoning": "hm"}), _chunk({"reasoning": "hm"}),
                    _chunk(usage=_usage(10, 2))])
    r = harness.run_once(c, "m", WORKLOADS["code"], None)
    assert r["ttft_s"] is not None and r["ok"] is False


# --- Task 3: --model --------------------------------------------------------------------

def test_pick_model():
    assert harness.pick_model(["a", "b"], None) == "a"
    assert harness.pick_model(["a", "b"], "b") == "b"
    with pytest.raises(ValueError, match=r"'c' not served; available: a, b"):
        harness.pick_model(["a", "b"], "c")


def test_bench_endpoint_unknown_model_appends_nothing(tmp_path):
    p = tmp_path / "r.jsonl"
    with pytest.raises(ValueError):
        harness.bench_endpoint("http://x/v1", "k", "e", "v", "long", {}, ["code"],
                               runs=1, results_path=p, model="nope",
                               client=FakeClient([], model_ids=("a", "b")))
    assert not p.exists()


def test_bench_endpoint_uses_requested_model(tmp_path):
    c = FakeClient([_chunk({"content": "x"}), _chunk(usage=_usage(10))], model_ids=("a", "b"))
    harness.bench_endpoint("http://x/v1", "k", "e", "v", "long", {}, ["code"], runs=1,
                           results_path=tmp_path / "r.jsonl", model="b", client=c)
    assert c.models_used == {"b"}


def test_bench_endpoint_defaults_to_first_model(tmp_path):
    c = FakeClient([_chunk({"content": "x"}), _chunk(usage=_usage(10))], model_ids=("a", "b"))
    harness.bench_endpoint("http://x/v1", "k", "e", "v", "long", {}, ["code"], runs=1,
                           results_path=tmp_path / "r.jsonl", client=c)
    assert c.models_used == {"a"}


def test_run_cli_passes_model(monkeypatch):
    from bench import run
    seen = {}
    monkeypatch.setattr(run, "bench_endpoint", lambda *a, **kw: seen.update(kw) or [])
    monkeypatch.setattr(run, "write_report", lambda: "")
    monkeypatch.setattr("common.read_key", lambda path: "k")
    run.main(["--engine", "e", "--preset", "long", "--model", "qwen4-gguf", "--extra-body", "{}"])
    assert seen["model"] == "qwen4-gguf"


from bench.harness import completion_tokens_from


def test_prefers_usage():
    assert completion_tokens_from(200, {"predicted_n": 190}, 150) == (200, "usage")


def test_counts_from_timings_when_no_usage():
    assert completion_tokens_from(None, {"predicted_n": 190}, 150) == (190, "timings")


def test_counts_chunks_as_last_resort():
    assert completion_tokens_from(None, None, 150) == (150, "chunks")


def _run_once_against_fake(usage: bool) -> dict:
    import asyncio
    import threading

    from aiohttp import web
    from fake_openai_server import make_fake_app
    from openai import OpenAI

    loop = asyncio.new_event_loop()
    started = threading.Event()
    box: dict = {}

    async def serve():
        runner = web.AppRunner(make_fake_app(chunks=6, delay=0.01, usage=usage))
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
        client = OpenAI(base_url=f"http://127.0.0.1:{box['port']}/v1", api_key="x")
        return harness.run_once(client, "fake-model", WORKLOADS["prose"], None)
    finally:
        asyncio.run_coroutine_threadsafe(box["runner"].cleanup(), loop).result(10)
        loop.call_soon_threadsafe(loop.stop)
        t.join(10)


def test_run_once_falls_back_to_chunk_count_without_usage():
    r = _run_once_against_fake(usage=False)
    assert r["token_source"] == "chunks"
    assert r["completion_tokens"] == 6
    assert r["decode_tps"] is not None


def test_run_once_uses_usage_when_present():
    r = _run_once_against_fake(usage=True)
    assert r["token_source"] == "usage"
    assert r["completion_tokens"] == 6 and r["prompt_tokens"] == 7


# --- merge of #11 and #13: prompt count fallback feeds the truncation check -------------

def test_long_run_without_usage_uses_timings_prompt_n():
    # llama.cpp-style timings with no usage chunk: #11's fallback supplies the prompt count.
    full = _chunk({"content": "x"}).model_copy(update={"timings": {"prompt_n": 30_902, "predicted_n": 1}})
    r = harness.run_once(FakeClient([full]), "m", WORKLOADS["long32k"], None)
    assert r["prompt_tokens"] == 30_902 and r["ok"] is True and r["problem"] is None


def test_long_run_with_truncated_timings_prompt_n_fails():
    short = _chunk({"content": "x"}).model_copy(update={"timings": {"prompt_n": 4096, "predicted_n": 1}})
    r = harness.run_once(FakeClient([short]), "m", WORKLOADS["long32k"], None)
    assert r["ok"] is False and r["problem"] == "prompt truncated: 4096 < 28000 tokens"
