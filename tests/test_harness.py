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
