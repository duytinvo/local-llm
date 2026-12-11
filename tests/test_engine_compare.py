"""engine_compare.py: configs, verdict and summary (pure parts)."""
import copy
from pathlib import Path

import pytest

import engine_compare as ec

ROOT = Path(__file__).resolve().parent.parent


# --- fixtures ---------------------------------------------------------------------------------

def _wl(decode, ttft=0.5, prompt=1000, ok=True, error=None):
    rec = {"decode_tps": decode, "ttft_s": ttft, "prompt_tokens": prompt, "ok": ok}
    if error:
        rec["error"] = error
    return rec


def _scenario(name, wall, reqs, ok=True):
    return {"scenario": name, "wall_s": wall, "ok": ok, "requests": reqs}


def _req(workload, ttft, ok=True, error=None, prompt=1000):
    return {"workload": workload, "ttft_s": ttft, "decode_tps": 50.0, "total_s": 10.0,
            "prompt_tokens": prompt, "completion_tokens": 512, "ok": ok, "error": error}


LIVE_OK = {"multi_turn_tools": "ok", "parallel_tools": "ok", "stream_tools": "ok",
           "thinking_off": "ok", "long_sampled": "ok", "auth_required": "ok"}


def _result(name, decode=100.0, ttft100k=40.0, prompt100k=100_500, two_wall=20.0,
            chat_ttft=60.0, swap=0, live=None, error=None):
    workloads = {"code": _wl(decode), "prose": _wl(decode), "tool": _wl(decode),
                 "long32k": _wl(decode, ttft=10.0, prompt=30_000),
                 "long100k": _wl(decode, ttft=ttft100k, prompt=prompt100k)}
    scenarios = {
        "two_agents": _scenario("two_agents", two_wall, [_req("code", 0.3), _req("code", 0.3)]),
        "chat_behind_doc": _scenario("chat_behind_doc", 70.0,
                                     [_req("long100k", 40.0, prompt=100_500),
                                      _req("prose", chat_ttft)]),
    }
    return ec.ConfigResult(
        config=ec.CONFIGS[name], version="v1", workloads=workloads, scenarios=scenarios,
        live=dict(LIVE_OK if live is None else live),
        memory={"peak_vram_mib": 23000, "peak_rss_mib": 15000, "own_swap_mib": swap,
                "system_swap_growth_mib": 0},
        error=error, notes=[])


def _all_pass():
    """Strata baseline, plus an ollama-2 that passes every criterion."""
    return {"strata": _result("strata", decode=100.0, ttft100k=40.0, two_wall=20.0,
                              chat_ttft=60.0),
            "ollama-2": _result("ollama-2", decode=90.0, ttft100k=44.0, two_wall=14.0,
                                chat_ttft=3.0, swap=10)}


def _failed(v):
    return [k for k, c in v.criteria.items() if c.passed is False]


# --- configs ----------------------------------------------------------------------------------

def test_configs_exact():
    c = ec.CONFIGS
    assert list(c) == ["strata", "llama.cpp-max", "llama.cpp-np2", "ollama-1", "ollama-2"]
    assert (c["strata"].engine, c["strata"].port, c["strata"].ctx) == ("strata", 8081, 196608)
    assert dict(c["strata"].extra) == {"quant": "UD-IQ4_XS", "spec": 3, "spec_min_p": 0.35}
    assert (c["llama.cpp-max"].port, c["llama.cpp-max"].preset,
            c["llama.cpp-max"].parallel) == (8082, "max", 1)
    assert (c["llama.cpp-np2"].port, c["llama.cpp-np2"].preset,
            c["llama.cpp-np2"].parallel) == (8082, "long", 2)
    assert c["llama.cpp-np2"].ctx >= 131072
    assert (c["ollama-1"].port, c["ollama-1"].ctx, c["ollama-1"].parallel) == (11434, 196608, 1)
    assert (c["ollama-2"].port, c["ollama-2"].ctx, c["ollama-2"].parallel) == (11434, 131072, 2)
    assert [n for n, cfg in c.items() if cfg.candidate] == ["ollama-2"]
    assert all(cfg.port != 8080 for cfg in c.values())


def test_thresholds_exact():
    assert ec.THRESHOLDS == {"decode_min_ratio": 0.85, "long100k_ttft_max_ratio": 1.15,
                             "long100k_min_prompt_tokens": 90000,
                             "two_agents_wall_max_ratio": 0.75, "chat_ttft_max_s": 5.0,
                             "own_swap_max_mib": 64}


def test_ollama_server_env():
    env = ec.ollama_server_env(ec.CONFIGS["ollama-2"])
    assert env == {"OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_FLASH_ATTENTION": "1",
                   "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_NUM_PARALLEL": "2"}
    assert ec.ollama_server_env(ec.CONFIGS["ollama-1"])["OLLAMA_NUM_PARALLEL"] == "1"
    assert ec.OLLAMA_THINKING_OFF == {"reasoning_effort": "none"}


def test_modelfile_text():
    text = ec.modelfile_text(Path("/m/Qwen4-35B-A3B-UD-IQ4_XS.gguf"), 131072)
    assert text == ("FROM /m/Qwen4-35B-A3B-UD-IQ4_XS.gguf\n"
                    "PARAMETER num_ctx 131072\n"
                    "PARAMETER temperature 0\n")


def test_ollama_env_pinned():
    from common import parse_env
    env = parse_env((ROOT / "config" / "ollama.env").read_text())
    assert env["OLLAMA_VERSION"] and len(env["OLLAMA_SHA256"]) == 64
    assert env["OLLAMA_ARCHIVE"].startswith("ollama-linux-amd64.")
    assert env["OLLAMA_DIR"] == "~/.local/ollama-<ver>"
    assert env["OLLAMA_MODEL_FILE"] == "models/ollama/Qwen4-35B-A3B-UD-IQ4_XS.gguf"


# --- verdict ----------------------------------------------------------------------------------

def test_verdict_all_pass():
    v = ec.verdict(_all_pass())
    assert v.overall is True
    assert all(c.passed is True for c in v.criteria.values()), v.criteria
    assert set(v.criteria) == {"decode_code", "decode_prose", "decode_long100k",
                               "ttft_long100k", "context_long100k", "two_agents",
                               "chat_behind_doc", "swap", "function"}


def test_decode_below_085_fails():
    r = _all_pass()
    r["ollama-2"].workloads["prose"]["decode_tps"] = 84.0  # 0.84x
    v = ec.verdict(r)
    assert _failed(v) == ["decode_prose"] and v.overall is False


def test_decode_exactly_085_passes():
    r = _all_pass()
    r["ollama-2"].workloads["code"]["decode_tps"] = 85.0
    assert ec.verdict(r).criteria["decode_code"].passed is True


def test_ttft_above_115_fails():
    r = _all_pass()
    r["ollama-2"].workloads["long100k"]["ttft_s"] = 46.4  # 1.16x
    v = ec.verdict(r)
    assert _failed(v) == ["ttft_long100k"] and v.overall is False


def test_truncated_long100k_in_ollama2_fails():
    r = _all_pass()
    r["ollama-2"].workloads["long100k"].update(prompt_tokens=65_536)
    v = ec.verdict(r)
    assert "context_long100k" in _failed(v) and v.overall is False
    assert "65536" in v.criteria["context_long100k"].detail


def test_failed_long100k_record_fails_context():
    r = _all_pass()
    r["ollama-2"].workloads["long100k"].update(ok=False, error="prompt truncated: 65536 < 90000")
    v = ec.verdict(r)
    assert v.criteria["context_long100k"].passed is False
    assert "prompt truncated" in v.criteria["context_long100k"].detail


def test_two_agents_076_fails():
    r = _all_pass()
    r["ollama-2"].scenarios["two_agents"]["wall_s"] = 15.2  # 0.76x of 20
    v = ec.verdict(r)
    assert _failed(v) == ["two_agents"] and v.overall is False


def test_two_agents_scenario_not_ok_fails():
    r = _all_pass()
    s = r["ollama-2"].scenarios["two_agents"]
    s["ok"] = False
    s["requests"][1].update(ok=False, error="APITimeoutError: boom")
    v = ec.verdict(r)
    assert v.criteria["two_agents"].passed is False
    assert "APITimeoutError" in v.criteria["two_agents"].detail


def test_chat_ttft_51_fails():
    r = _all_pass()
    r["ollama-2"].scenarios["chat_behind_doc"]["requests"][1]["ttft_s"] = 5.1
    v = ec.verdict(r)
    assert _failed(v) == ["chat_behind_doc"] and v.overall is False


def test_swap_65_fails():
    r = _all_pass()
    r["ollama-2"].memory["own_swap_mib"] = 65
    v = ec.verdict(r)
    assert _failed(v) == ["swap"] and v.overall is False


def test_live_check_fail_fails():
    r = _all_pass()
    r["ollama-2"].live["parallel_tools"] = "FAIL only one tool call"
    v = ec.verdict(r)
    assert _failed(v) == ["function"] and v.overall is False
    assert "parallel_tools" in v.criteria["function"].detail


def test_auth_required_is_needs_proxy_not_fail():
    r = _all_pass()
    r["ollama-2"].live["auth_required"] = "needs proxy"
    v = ec.verdict(r)
    assert v.criteria["function"].passed is True and v.overall is True
    assert "needs proxy" in v.criteria["function"].detail


def test_needs_proxy_only_allowed_for_auth_required():
    r = _all_pass()
    r["ollama-2"].live["stream_tools"] = "needs proxy"
    assert ec.verdict(r).criteria["function"].passed is False


def test_missing_required_live_check_is_undecided():
    r = _all_pass()
    del r["ollama-2"].live["thinking_off"]
    v = ec.verdict(r)
    assert v.criteria["function"].passed is None and v.overall is False
    assert "thinking_off" in v.criteria["function"].detail


def test_verdict_uses_single_config():
    """ollama-1 passes the speed bar, ollama-2 only the parallel bar: no mixing, overall False."""
    r = _all_pass()
    r["ollama-1"] = _result("ollama-1", decode=95.0, ttft100k=41.0, two_wall=40.0,
                            chat_ttft=60.0)
    for w in ("code", "prose", "long100k"):
        r["ollama-2"].workloads[w]["decode_tps"] = 60.0
    v = ec.verdict(r)
    assert v.overall is False
    assert {"decode_code", "decode_prose", "decode_long100k"} <= set(_failed(v))
    assert v.criteria["two_agents"].passed is True
    # ollama-1 is judged too, but only for information
    assert v.informational["ollama-1"]["decode_code"].passed is True
    assert v.informational["ollama-1"]["two_agents"].passed is False


def test_missing_strata_baseline_is_undecided():
    r = _all_pass()
    del r["strata"]
    v = ec.verdict(r)
    assert v.overall is False
    for k in ("decode_code", "decode_prose", "decode_long100k", "ttft_long100k", "two_agents"):
        assert v.criteria[k].passed is None, k
        assert "Strata" in v.criteria[k].detail and "missing" in v.criteria[k].detail
    # criteria that do not need Strata are still judged
    assert v.criteria["chat_behind_doc"].passed is True
    assert v.criteria["swap"].passed is True
    assert "undecided" in ec.overall_line(v).lower()


def test_missing_strata_workload_is_undecided():
    r = _all_pass()
    r["strata"].workloads["code"] = None
    v = ec.verdict(r)
    assert v.criteria["decode_code"].passed is None and v.overall is False


def test_ollama2_run_error_fails():
    """Not fitting / not starting is a result (spec Risks), not undecided."""
    r = _all_pass()
    r["ollama-2"] = ec.ConfigResult(config=ec.CONFIGS["ollama-2"], version=None, workloads={},
                                    scenarios={}, live={}, memory={},
                                    error="did not start: out of memory", notes=[])
    v = ec.verdict(r)
    assert v.overall is False
    assert all(c.passed is False for c in v.criteria.values()), v.criteria
    for c in v.criteria.values():
        assert c.detail == "ollama-2 did not run: did not start: out of memory"
    line = ec.overall_line(v)
    assert "FAIL" in line and "did not start: out of memory" in line


def test_ollama2_run_error_keeps_measured_values():
    """A run that errored late: values that were measured are still judged on their merits."""
    r = _all_pass()
    r["ollama-2"].error = "server died during live checks"
    r["ollama-2"].live = {}
    v = ec.verdict(r)
    assert v.criteria["decode_code"].passed is True
    assert v.criteria["function"].passed is False
    assert "server died during live checks" in v.criteria["function"].detail
    line = ec.overall_line(v)
    assert "errored: server died during live checks" in line and "did not run" not in line


def test_ollama2_absent_is_undecided():
    r = _all_pass()
    del r["ollama-2"]
    v = ec.verdict(r)
    assert v.overall is False
    assert all(c.passed is None for c in v.criteria.values())
    assert "undecided" in ec.overall_line(v).lower()


def test_missing_strata_baseline_with_ollama2_error():
    """Strata missing stays undecided only where the candidate value itself exists; an errored
    candidate fails regardless."""
    r = _all_pass()
    del r["strata"]
    r["ollama-2"] = ec.ConfigResult(config=ec.CONFIGS["ollama-2"], version=None, workloads={},
                                    scenarios={}, live={}, memory={}, error="boom", notes=[])
    v = ec.verdict(r)
    assert all(c.passed is False for c in v.criteria.values()), v.criteria


def test_tool_workload_failure_fails_function():
    r = _all_pass()
    r["ollama-2"].workloads["tool"].update(ok=False, error="no tool call in response")
    v = ec.verdict(r)
    assert _failed(v) == ["function"] and v.overall is False
    assert "tool" in v.criteria["function"].detail
    assert "no tool call in response" in v.criteria["function"].detail


def test_configs_hashable():
    assert hash(ec.CONFIGS["strata"]) == hash(ec.CONFIGS["strata"])
    assert len({c for c in ec.CONFIGS.values()}) == 5


def test_overall_line():
    v = ec.verdict(_all_pass())
    assert "PASS" in ec.overall_line(v)
    r = _all_pass()
    r["ollama-2"].memory["own_swap_mib"] = 65
    line = ec.overall_line(ec.verdict(r))
    assert "FAIL" in line and "swap" in line


# --- summary ----------------------------------------------------------------------------------

META = {"date": "2026-12-10T12:00:00", "gpu": "NVIDIA GeForce RTX 3090", "host": "box"}


def test_summary_has_header_meta_tables_and_verdict():
    r = _all_pass()
    r["llama.cpp-np2"] = _result("llama.cpp-np2", decode=95.0)
    r["llama.cpp-np2"].notes.append("per-slot ctx 131072")
    v = ec.verdict(r)
    text = ec.render_summary(r, v, META)
    assert "generated by engine_compare.py; do not hand-edit" in text
    assert "NVIDIA GeForce RTX 3090" in text and "2026-12-10T12:00:00" in text
    for name in ("strata", "ollama-2", "llama.cpp-np2"):
        assert f"## {name}" in text
    assert "per-slot ctx 131072" in text
    assert "| criterion | threshold | ollama-2 | Strata | ratio | result |" in text
    assert "0.90×" in text  # decode ratio 90/100
    assert ec.overall_line(v) in text
    assert "llama.cpp-np2" in text.split("## Verdict")[1]  # informational rows


def test_summary_lists_failures_with_reason():
    r = _all_pass()
    r["ollama-1"] = ec.ConfigResult(config=ec.CONFIGS["ollama-1"], version=None, workloads={},
                                    scenarios={}, live={}, memory={},
                                    error="did not start: CUDA out of memory", notes=[])
    r["ollama-2"].workloads["long100k"].update(ok=False,
                                               error="prompt truncated: 65536 < 90000 tokens")
    r["ollama-2"].live["parallel_tools"] = "FAIL only one tool call"
    s = r["ollama-2"].scenarios["two_agents"]
    s["ok"] = False
    s["requests"][1].update(ok=False, error="APITimeoutError: boom")
    text = ec.render_summary(r, ec.verdict(r), META)
    assert "did not start: CUDA out of memory" in text
    assert "prompt truncated: 65536 < 90000 tokens" in text
    assert "FAIL only one tool call" in text
    assert "APITimeoutError: boom" in text
    assert "FAIL" in ec.overall_line(ec.verdict(r))


def test_summary_escapes_meta_date():
    r = _all_pass()
    text = ec.render_summary(r, ec.verdict(r), {**META, "date": "a|b"})
    assert "- date: a\\|b" in text


def test_summary_undecided_shown():
    r = _all_pass()
    del r["strata"]
    text = ec.render_summary(r, ec.verdict(r), META)
    assert "undecided" in text


def test_verdict_does_not_mutate_results():
    r = _all_pass()
    before = copy.deepcopy(r)
    ec.render_summary(r, ec.verdict(r), META)
    assert r == before


def test_ollama2_error_with_all_values_still_fails():
    """Everything measured and passing, but the run errored: overall False, line FAIL."""
    r = _all_pass()
    r["ollama-2"].error = "server crashed at shutdown"
    v = ec.verdict(r)
    assert v.overall is False
    line = ec.overall_line(v)
    assert "FAIL" in line and "server crashed at shutdown" in line and "PASS" not in line


def test_missing_tool_record_on_errored_candidate_fails_function():
    r = _all_pass()
    r["ollama-2"].error = "died before tool"
    del r["ollama-2"].workloads["tool"]
    c = ec.verdict(r).criteria["function"]
    assert c.passed is False and c.detail == "ollama-2 errored: died before tool"


def test_swap_of_errored_config_with_nothing_measured_fails():
    """A config that errored before any workload: its swap reading (0) is no PASS."""
    r = _all_pass()
    r["ollama-2"] = ec.ConfigResult(config=ec.CONFIGS["ollama-2"], version=None, workloads={},
                                    scenarios={}, live={}, memory={"own_swap_mib": 0},
                                    error="did not start (exit 1)", notes=[])
    c = ec.verdict(r).criteria["swap"]
    assert c.passed is False and c.detail == "ollama-2 did not run: did not start (exit 1)"


def test_swap_of_errored_config_with_workloads_is_judged():
    r = _all_pass()
    r["ollama-2"].error = "died during live checks"
    assert ec.verdict(r).criteria["swap"].passed is True


def test_function_value_counts_needs_proxy_separately():
    r = _all_pass()
    r["ollama-2"].live["auth_required"] = "needs proxy"
    assert ec.verdict(r).criteria["function"].value == "5 ok, 1 needs proxy"
    r["ollama-2"].live["parallel_tools"] = "FAIL 1 tool call(s)"
    assert ec.verdict(r).criteria["function"].value == "4 ok, 1 needs proxy, 1 not ok"
    assert ec.verdict(_all_pass()).criteria["function"].value == "6 ok"


def test_summary_runs_from_meta():
    r = _all_pass()
    text = ec.render_summary(r, ec.verdict(r), {**META, "runs": 1})
    assert "median of 1;" in text and f"median of {ec.RUNS};" not in text
    assert "scenarios: two_agents, chat_behind_doc (1 run each)" in text
    assert f"median of {ec.RUNS};" in ec.render_summary(r, ec.verdict(r), META)


def test_summary_llama_without_np_says_slots_auto():
    r = _all_pass()
    r["llama.cpp-max"] = _result("llama.cpp-max")
    text = ec.render_summary(r, ec.verdict(r), META)
    line = next(l for l in text.splitlines() if l.startswith("llama.cpp v1, port 8082, ctx 196608"))
    assert "1 slot(s)" not in line and "slots auto" in line and "-np" in line, line
    np2 = _result("llama.cpp-np2")
    text = ec.render_summary({**r, "llama.cpp-np2": np2}, ec.verdict(r), META)
    assert "ctx 131072 per slot, 2 slot(s), preset long" in text


# A verbatim line from logs/engine-compare/llama.cpp-max.log (llama.cpp f7c9e791e).
REAL_LLAMA_LINE = ("0.19.141.604 I srv    load_model: initializing, n_slots = 4, "
                   "n_ctx_slot = 196608, kv_unified = 'true'")


def test_parse_llama_ctx_real_line():
    assert ec.parse_llama_ctx("noise\n" + REAL_LLAMA_LINE + "\nmore") == ec.LlamaCtx(4, 196608, True)


def test_parse_llama_ctx_not_unified():
    line = REAL_LLAMA_LINE.replace("n_slots = 4", "n_slots = 2").replace(
        "196608", "131072").replace("'true'", "'false'")
    assert ec.parse_llama_ctx(line) == ec.LlamaCtx(2, 131072, False)


def test_parse_llama_ctx_old_slot_lines_and_nothing():
    old = "\n".join(f"slot load_model: id  {i} | task -1 | new slot, n_ctx = 65536"
                    for i in range(2))
    assert ec.parse_llama_ctx(old) == ec.LlamaCtx(2, 65536, None)
    assert ec.parse_llama_ctx("nothing here") == ec.LlamaCtx(None, None, None)


def test_llama_ctx_notes():
    unified = ec.llama_ctx_notes(ec.LlamaCtx(4, 196608, True))
    assert "4 slot(s)" in unified and "196608 per slot" in unified
    assert "unified" in unified and "shared by all slots" in unified
    separate = ec.llama_ctx_notes(ec.LlamaCtx(2, 131072, False))
    assert "2 slot(s)" in separate and "own KV" in separate
    assert "?" in ec.llama_ctx_notes(ec.LlamaCtx(None, None, None))


def test_missing_tool_record_without_error_is_undecided():
    r = _all_pass()
    del r["ollama-2"].workloads["tool"]
    c = ec.verdict(r).criteria["function"]
    assert c.passed is None and "tool" in c.detail


# --- runtime: engines against stub serve scripts / a stub ollama --------------------------------
# Every engine here is tests/fake_engine.py on an ephemeral port; nothing touches 8080-8082/11434,
# nvidia-smi, systemctl or a real ollama.

import json  # noqa: E402
import os  # noqa: E402
import signal  # noqa: E402
import socket  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402

import strata_eval  # noqa: E402

TESTS = Path(__file__).resolve().parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _script(path: Path, body: str) -> None:
    path.write_text("#!/usr/bin/env bash\n" + body)
    path.chmod(0o755)


@pytest.fixture
def rt(tmp_path, monkeypatch):
    """Stub serve.sh, serve_strata.sh and ollama; ports, logs, results and summary in tmp_path."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    events = tmp_path / "events.log"
    fe = f'"$STUB_PY" "{TESTS}/fake_engine.py"'
    _script(scripts / "serve.sh",
            f'echo "argv serve.sh $* LLM_PORT=$LLM_PORT LLM_PARALLEL=${{LLM_PARALLEL:-}}" >> "$FAKE_EVENTS"\n'
            '[[ "${STUB_FAIL_PRESET:-}" == "$1" ]] && { echo "[serve] stub: preset $1 fails"; exit 1; }\n'
            f'exec {fe} llama "$LLM_PORT"\n')
    _script(scripts / "serve_strata.sh",
            f'echo "argv serve_strata.sh $* STRATA_PORT=$STRATA_PORT" >> "$FAKE_EVENTS"\n'
            f'exec {fe} strata "$STRATA_PORT"\n')
    _script(scripts / "ollama",
            f'if [[ "$1" == serve ]]; then exec {fe} ollama-serve; fi\n'
            f'exec {fe} ollama-cli "$@"\n')
    gguf = tmp_path / "merged.gguf"
    gguf.write_text("gguf")
    ollama_env = tmp_path / "ollama.env"
    ollama_env.write_text(f"OLLAMA_VERSION=0.0.fake\nOLLAMA_DIR={tmp_path}/nowhere\n"
                          f"OLLAMA_MODEL_FILE={gguf}\n")
    key = tmp_path / "key"
    key.write_text("sekret\n")
    ports = {"STRATA": _free_port(), "LLAMA": _free_port(), "OLLAMA": _free_port()}
    for k, p in ports.items():
        monkeypatch.setenv(f"ENGINE_COMPARE_{k}_PORT", str(p))
    monkeypatch.setenv("SERVE_SCRIPTS_DIR", str(scripts))
    monkeypatch.setenv("OLLAMA_BIN", str(scripts / "ollama"))
    monkeypatch.setenv("ENGINE_COMPARE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("FAKE_EVENTS", str(events))
    monkeypatch.setenv("STUB_PY", sys.executable)
    monkeypatch.setenv("LLM_KEY_FILE", str(key))  # strata_live_checks.py (a subprocess)
    monkeypatch.delenv("ENGINE_COMPARE_PIDFILE", raising=False)
    monkeypatch.setattr(ec, "OLLAMA_ENV", ollama_env)
    monkeypatch.setattr(ec, "OLLAMA_STORE", tmp_path / "store")
    monkeypatch.setattr(ec, "vram_used_mib", lambda: 300)
    monkeypatch.setattr(strata_eval, "vram_used_mib", lambda: 300)  # Server.stop's wait
    monkeypatch.setattr(ec, "read_key", lambda: "sekret")
    monkeypatch.setattr(ec, "RESULTS", tmp_path / "results.jsonl")
    monkeypatch.setattr(ec, "SUMMARY", tmp_path / "summary.md")
    monkeypatch.setattr(ec, "write_report", lambda: None)
    # code passes on the fake; long32k fails its truncation floor (the fake reports 7 tokens)
    monkeypatch.setattr(ec, "WORKLOADS", ["code", "long32k"])
    monkeypatch.setattr(ec, "CHAT_OFFSET_S", 0.1)
    monkeypatch.setattr(ec, "GONE_TIMEOUT_S", 15)
    return {"tmp": tmp_path, "events": events, "ports": ports, "scripts": scripts}


def _events(rt) -> list[str]:
    return rt["events"].read_text().splitlines() if rt["events"].exists() else []


def _cfg(name):
    return ec.runtime_config(name)


def _up(eng, timeout=20):
    eng.start()
    assert strata_eval.wait_until(eng.ready, timeout, "stub engine ready")


def test_runtime_config_ports_overridable(rt):
    assert _cfg("strata").port == rt["ports"]["STRATA"]
    assert _cfg("llama.cpp-np2").port == rt["ports"]["LLAMA"]
    assert _cfg("ollama-2").port == rt["ports"]["OLLAMA"]
    assert _cfg("ollama-2").ctx == 131072 and _cfg("ollama-2").parallel == 2


def test_runtime_config_defaults(monkeypatch):
    for k in ("STRATA", "LLAMA", "OLLAMA"):
        monkeypatch.delenv(f"ENGINE_COMPARE_{k}_PORT", raising=False)
    assert [ec.runtime_config(n).port for n in ec.CONFIGS] == [8081, 8082, 8082, 11434, 11434]


def test_llama_adapter_start_ready_stop(rt):
    eng = ec.make_engine(_cfg("llama.cpp-np2"))
    _up(eng)
    try:
        assert eng.version()
        port = rt["ports"]["LLAMA"]
        assert f"argv serve.sh long LLM_PORT={port} LLM_PARALLEL=2" in _events(rt)
        notes = eng.context_notes()
        assert any("131072 per slot" in n for n in notes), notes
    finally:
        eng.stop()
    assert not strata_eval.port_open(rt["ports"]["LLAMA"])


def test_llama_max_has_no_parallel(rt, monkeypatch):
    monkeypatch.setenv("FAKE_SLOT_CTX", "196608")
    eng = ec.make_engine(_cfg("llama.cpp-max"))
    _up(eng)
    eng.stop()
    port = rt["ports"]["LLAMA"]
    assert f"argv serve.sh max LLM_PORT={port} LLM_PARALLEL=" in _events(rt)
    notes = eng.context_notes()  # the fake, like llama-server, picks 4 slots without -np
    assert any("4 slot(s)" in n and "196608 per slot" in n and "unified" in n
               for n in notes), notes
    assert not any("WARNING" in n or "not found" in n for n in notes), notes


def test_np2_slot_below_128k_is_noted(rt, monkeypatch):
    monkeypatch.setenv("FAKE_SLOT_CTX", "65536")
    eng = ec.make_engine(_cfg("llama.cpp-np2"))
    _up(eng)
    eng.stop()
    notes = eng.context_notes()
    assert any("65536" in n and "131072" in n and "WARNING" in n for n in notes), notes


def test_strata_adapter_start_ready_stop(rt):
    eng = ec.make_engine(_cfg("strata"))
    _up(eng)
    try:
        port = rt["ports"]["STRATA"]
        assert (f"argv serve_strata.sh UD-IQ4_XS --ctx 196608 --spec 3 --spec-min-p 0.35 "
                f"STRATA_PORT={port}") in _events(rt)
        assert any("196608" in n for n in eng.context_notes())
    finally:
        eng.stop()
    assert not strata_eval.port_open(rt["ports"]["STRATA"])


def test_ollama_adapter_start_ready_stop(rt):
    eng = ec.make_engine(_cfg("ollama-2"))
    _up(eng)
    try:
        eng.prepare()
        assert eng.model == "qwen4-3090-131072-p2:latest"
        assert eng.version() == "0.0.fake"
        assert any("131072" in n for n in eng.context_notes())
        mf = Path(eng.modelfile).read_text()
        assert "PARAMETER num_ctx 131072" in mf and "PARAMETER temperature 0" in mf
    finally:
        eng.stop()
    port = rt["ports"]["OLLAMA"]
    ev = _events(rt)
    start = next(e for e in ev if e.startswith("start ollama"))
    assert f"OLLAMA_HOST=127.0.0.1:{port}" in start
    assert "OLLAMA_NUM_PARALLEL=2" in start and "OLLAMA_FLASH_ATTENTION=1" in start
    assert "OLLAMA_KV_CACHE_TYPE=q8_0" in start and f"OLLAMA_MODELS={rt['tmp']}/store" in start
    assert ev.index("stop qwen4-3090-131072-p2") < ev.index(f"exit ollama-serve {port}")
    assert not strata_eval.port_open(port)


def test_ollama_stopped_and_port_free_before_next_config(rt):
    assert ec.main(["--only", "ollama-1,ollama-2", "--runs", "1", "--skip-live"]) == 0
    port = rt["ports"]["OLLAMA"]
    ev = [e for e in _events(rt) if not e.startswith("argv")]
    starts = [i for i, e in enumerate(ev) if e.startswith("start ollama")]
    assert len(starts) == 2
    first, second = ev[:starts[1]], ev[starts[1]:]
    assert "OLLAMA_NUM_PARALLEL=1" in first[0] and "OLLAMA_NUM_PARALLEL=2" in second[0]
    # model stopped, then the server gone, all before the second server starts
    assert first.index("stop qwen4-3090-196608-p1") < first.index(f"exit ollama-serve {port}")
    assert "stop qwen4-3090-131072-p2" in second and second[-1] == f"exit ollama-serve {port}"
    assert not strata_eval.port_open(port)


def test_config_failure_recorded_and_run_continues(rt, monkeypatch):
    monkeypatch.setenv("STUB_FAIL_PRESET", "max")
    results = ec.run_configs(["llama.cpp-max", "llama.cpp-np2"], runs=1, skip_live=True)
    assert list(results) == ["llama.cpp-max", "llama.cpp-np2"]
    assert results["llama.cpp-max"].error and "did not start" in results["llama.cpp-max"].error
    np2 = results["llama.cpp-np2"]
    assert np2.error is None and np2.workloads["code"]["ok"] is True
    summary = rt["tmp"].joinpath("summary.md").read_text()
    assert "## llama.cpp-max" in summary and "did not start" in summary
    assert "## llama.cpp-np2" in summary


def test_only_passing_records_appended(rt):
    results = ec.run_configs(["llama.cpp-np2"], runs=1, skip_live=True)
    res = results["llama.cpp-np2"]
    # every run of long32k failed: kept as a record with ok False and an error
    assert res.workloads["long32k"]["ok"] is False and res.workloads["long32k"]["error"]
    assert res.scenarios["two_agents"]["ok"] is True
    assert res.scenarios["chat_behind_doc"]["ok"] is False  # long100k truncated on the fake
    rows = [json.loads(l) for l in rt["tmp"].joinpath("results.jsonl").read_text().splitlines()]
    assert sorted(r["workload"] for r in rows) == ["code", "two_agents"]
    assert all(r["ok"] for r in rows)
    assert all(r["engine"] == "llama.cpp" and r["config"]["parallel"] == 2 for r in rows)
    m = res.memory
    assert set(m) == {"peak_vram_mib", "peak_rss_mib", "own_swap_mib", "system_swap_growth_mib"}
    assert m["own_swap_mib"] is not None


def test_results_jsonl_is_appended_not_rewritten(rt):
    path = rt["tmp"] / "results.jsonl"
    path.write_text('{"old": 1}\n')
    ec.run_configs(["llama.cpp-np2"], runs=1, skip_live=True)
    assert path.read_text().startswith('{"old": 1}\n')


def test_architecture_unsupported_aborts_run(rt, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_ARCH_FAIL", "1")
    assert ec.main(["--only", "ollama-1,ollama-2", "--runs", "1", "--skip-live"]) == 1
    out = capsys.readouterr()
    assert "architecture" in (out.out + out.err)
    assert len([e for e in _events(rt) if e.startswith("start ollama")]) == 1  # no ollama-2
    assert not strata_eval.port_open(rt["ports"]["OLLAMA"])
    summary = (rt["tmp"] / "summary.md").read_text()  # written even though the run aborted
    assert "aborted: Ollama cannot load this model's architecture" in summary
    # Not fitting the architecture is a result: the candidate fails instead of "undecided".
    assert "replace Strata? FAIL" in summary
    assert "undecided" not in summary.split("## ")[0]


def test_vram_not_freed_aborts_before_starting(rt, monkeypatch, capsys):
    monkeypatch.setattr(ec, "vram_used_mib", lambda: 20000)
    monkeypatch.setattr(ec, "GONE_TIMEOUT_S", 1)
    assert ec.main(["--only", "llama.cpp-np2", "--runs", "1", "--skip-live"]) == 1
    assert _events(rt) == []  # nothing started while the GPU was busy
    assert "VRAM" in capsys.readouterr().out


def test_live_checks_ollama_needs_proxy(rt):
    results = ec.run_configs(["ollama-2"], runs=1, skip_live=False)
    live = results["ollama-2"].live
    assert {k: live[k] for k in ec.REQUIRED_LIVE} == {k: "ok" for k in ec.REQUIRED_LIVE}
    assert live["auth_required"] == ec.NEEDS_PROXY
    assert "over_128k" not in live  # 131072 per request: no --long-ctx


def test_live_argv_long_ctx_only_past_128k(rt):
    def argv(name):
        return ec.live_argv(ec.make_engine(_cfg(name)))
    assert "--long-ctx" not in argv("llama.cpp-np2") and "--long-ctx" not in argv("ollama-2")
    for name in ("strata", "llama.cpp-max", "ollama-1"):
        a = argv(name)
        assert a[a.index("--long-ctx") + 1] == "196608"
    assert "--no-key" in argv("ollama-1") and "--no-key" not in argv("strata")
    extra = json.loads(argv("ollama-2")[argv("ollama-2").index("--extra-body") + 1])
    assert extra == ec.OLLAMA_THINKING_OFF


def test_parse_live_output():
    out = ("multi_turn_tools: ok\nparallel_tools: FAIL 1 tool call(s)\n"
           "over_128k: ok prompt_tokens=150000\nauth_required: needs proxy\nnoise\n")
    assert ec.parse_live(out) == {"multi_turn_tools": "ok",
                                  "parallel_tools": "FAIL 1 tool call(s)",
                                  "over_128k": "ok", "auth_required": ec.NEEDS_PROXY}


def test_signal_stops_engine_and_returns_130(rt, monkeypatch):
    monkeypatch.setattr(ec, "WORKLOADS", ["code"] * 50)  # long enough to be interrupted
    t = threading.Timer(3.0, os.kill, (os.getpid(), signal.SIGTERM))
    t.start()
    try:
        assert ec.main(["--only", "llama.cpp-np2", "--runs", "1", "--skip-live"]) == 130
    finally:
        t.cancel()
    assert not strata_eval.port_open(rt["ports"]["LLAMA"])
    assert signal.getsignal(signal.SIGTERM) is not None
    assert f"exit llama {rt['ports']['LLAMA']}" in _events(rt)


def test_pidfile_holds_engine_pid_while_running(rt, monkeypatch, tmp_path):
    pidfile = tmp_path / "pid"
    pidfile.write_text("")
    monkeypatch.setenv("ENGINE_COMPARE_PIDFILE", str(pidfile))
    eng = ec.make_engine(_cfg("llama.cpp-np2"))
    _up(eng)
    assert int(pidfile.read_text()) == eng.proc.pid
    eng.stop()
    assert pidfile.read_text().strip() == ""


def test_main_writes_summary_with_meta(rt):
    assert ec.main(["--only", "llama.cpp-np2", "--runs", "1", "--skip-live"]) == 0
    text = (rt["tmp"] / "summary.md").read_text()
    assert text.startswith("<!-- generated by engine_compare.py")
    assert "## llama.cpp-np2" in text and "## Verdict" in text


def test_only_keeps_config_order(rt):
    assert ec.parse_only("ollama-2,strata,llama.cpp-np2") == ["strata", "llama.cpp-np2",
                                                              "ollama-2"]
    with pytest.raises(SystemExit):
        ec.main(["--only", "nope"])


def test_aborted_run_replaces_stale_summary(rt, monkeypatch):
    summary = rt["tmp"] / "summary.md"
    summary.write_text("stale summary from an earlier run\n")
    monkeypatch.setattr(ec, "vram_used_mib", lambda: 20000)
    monkeypatch.setattr(ec, "GONE_TIMEOUT_S", 1)
    assert ec.main(["--only", "llama.cpp-np2", "--runs", "1", "--skip-live"]) == 1
    text = summary.read_text()
    assert "stale summary" not in text and "aborted: not starting llama.cpp-np2" in text


def test_interrupted_run_summary_says_aborted(rt, monkeypatch):
    monkeypatch.setattr(ec, "WORKLOADS", ["code"] * 50)
    t = threading.Timer(3.0, os.kill, (os.getpid(), signal.SIGTERM))
    t.start()
    try:
        assert ec.main(["--only", "llama.cpp-np2", "--runs", "1", "--skip-live"]) == 130
    finally:
        t.cancel()
    assert "aborted: interrupted by signal" in (rt["tmp"] / "summary.md").read_text()


def test_inherited_ollama_env_not_passed_to_engine(rt, monkeypatch):
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "4096")
    monkeypatch.setenv("OLLAMA_KEEP_ALIVE", "1s")
    monkeypatch.setenv("OLLAMA_NUM_PARALLEL", "7")
    eng = ec.make_engine(_cfg("ollama-2"))
    _up(eng)
    eng.stop()
    start = next(e for e in _events(rt) if e.startswith("start ollama"))
    assert "OLLAMA_CONTEXT_LENGTH= " in start and start.endswith("OLLAMA_KEEP_ALIVE=")
    assert "OLLAMA_NUM_PARALLEL=2" in start  # the configured value wins


@pytest.mark.parametrize("health,ready", [({"loaded": True}, True), ({"loaded": False}, False),
                                          ({"status": "ok"}, False), (None, False)])
def test_strata_ready_requires_loaded_true(monkeypatch, health, ready):
    monkeypatch.setattr(ec, "_get_json", lambda url, timeout=5: health)
    assert ec.StrataEngine(ec.CONFIGS["strata"]).ready() is ready


def test_needs_proxy_defined_once():
    import strata_live_checks
    assert ec.NEEDS_PROXY is strata_live_checks.NEEDS_PROXY
    assert "NEEDS_PROXY =" not in (ROOT / "scripts" / "engine_compare.py").read_text()
