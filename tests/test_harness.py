import json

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
