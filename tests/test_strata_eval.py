import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

import strata_eval

ROOT = Path(__file__).resolve().parent.parent
EVAL_SH = ROOT / "scripts" / "strata_eval.sh"

linux_only = pytest.mark.skipif(sys.platform == "darwin",
                                reason="strata_eval.sh needs bash 5 (Linux only)")


# --- memory guard ---------------------------------------------------------------------------

def test_swap_growth_aborts():
    assert strata_eval.swap_exceeded(100, 2200) is True
    assert strata_eval.swap_exceeded(100, 2000) is False


def test_tree_pids_follows_descendants():
    ppids = {10: 1, 11: 10, 12: 11, 13: 1, 14: 12}
    assert strata_eval.tree_pids(10, ppids) == {10, 11, 12, 14}


def test_mem_monitor_kills_on_swap_growth():
    swap = iter([100, 100, 3000, 3000, 3000, 3000])
    killed = []
    mon = strata_eval.MemMonitor(
        root_pid=os.getpid(), interval=0.01, on_exceed=lambda: killed.append(True),
        read_swap=lambda: next(swap, 3000), read_vram=lambda: 5000, read_rss=lambda pid: 1234)
    with mon:
        deadline = time.monotonic() + 2
        while not mon.exceeded and time.monotonic() < deadline:
            time.sleep(0.01)
    assert mon.exceeded and killed == [True]
    assert mon.peak() == {"rss_mib": 1234, "vram_mib": 5000, "swap_growth_mib": 2900}


# --- sweep winner ---------------------------------------------------------------------------

def _rec(cfg, workload, decode, ok=True):
    return {"config": cfg, "workload": workload, "decode_tps": decode, "ok": ok}


def _cfg(spec, p):
    return {"quant": "UD-IQ4_XS", "ctx": 32768, "spec": spec, "spec_min_p": p,
            "kv": "int8", "vision": "cpu"}


def test_pick_winner_requires_tool_ok():
    fast, slow = _cfg(4, 0.35), _cfg(2, 0.25)
    rows = [_rec(fast, "code", 300), _rec(fast, "prose", 250), _rec(fast, "tool", 0, ok=False),
            _rec(slow, "code", 200), _rec(slow, "prose", 150), _rec(slow, "tool", 100)]
    assert strata_eval.pick_winner(rows) == slow
    assert strata_eval.pick_winner(rows[:3]) is None


def test_pick_winner_best_mean():
    a, b = _cfg(3, 0.25), _cfg(3, 0.35)
    rows = [_rec(a, "code", 300), _rec(a, "prose", 100), _rec(a, "tool", 1),   # mean 200
            _rec(b, "code", 220), _rec(b, "prose", 200), _rec(b, "tool", 1)]   # mean 210
    assert strata_eval.pick_winner(rows) == b


# --- criteria -------------------------------------------------------------------------------

LLAMA = {
    "fast/code": {"decode_tps": 100.0, "ok": True},
    "fast/prose": {"decode_tps": 100.0, "ok": True},
    "long/long32k": {"decode_tps": 100.0, "ttft_s": 10.0, "ok": True},
    "long/long100k": {"decode_tps": 100.0, "ttft_s": 50.0, "ok": True},
}
FEATURES = {"tools": True, "stream": True, "vision": True, "no_swap": True}


def _strata(code=1.10, prose=1.10, long_decode=1.0, ttft=1.0, tool_ok=True):
    return {
        "fast/code": {"decode_tps": 100.0 * code, "ok": True},
        "fast/prose": {"decode_tps": 100.0 * prose, "ok": True},
        "fast/tool": {"decode_tps": 300.0, "ok": tool_ok},
        "long/long32k": {"decode_tps": 100.0 * long_decode, "ttft_s": 10.0 * ttft, "ok": True,
                         "config": {"ctx": 131072}},
        "long/long100k": {"decode_tps": 100.0 * long_decode, "ttft_s": 50.0 * ttft, "ok": True,
                          "config": {"ctx": 131072}},
    }


def _passes(results):
    assert len(results) == 5
    return [ok for _, ok, _ in results]


def test_evaluate_criteria_thresholds():
    assert _passes(strata_eval.evaluate_criteria(LLAMA, _strata(), FEATURES)) == [True] * 5
    # decode at 32K: 1.09x on either workload fails criterion 1 only
    assert _passes(strata_eval.evaluate_criteria(LLAMA, _strata(code=1.09), FEATURES))[0] is False
    assert _passes(strata_eval.evaluate_criteria(LLAMA, _strata(prose=1.09), FEATURES))[0] is False
    # long decode: 0.91x passes, 0.89x fails; TTFT 1.09x passes, 1.11x fails
    assert _passes(strata_eval.evaluate_criteria(LLAMA, _strata(long_decode=0.91), FEATURES))[2]
    assert not _passes(strata_eval.evaluate_criteria(LLAMA, _strata(long_decode=0.89), FEATURES))[2]
    assert _passes(strata_eval.evaluate_criteria(LLAMA, _strata(ttft=1.09), FEATURES))[2]
    assert not _passes(strata_eval.evaluate_criteria(LLAMA, _strata(ttft=1.11), FEATURES))[2]
    # tool workload not ok, or a feature false, fails its criterion
    assert not _passes(strata_eval.evaluate_criteria(LLAMA, _strata(tool_ok=False), FEATURES))[1]
    for feat, idx in (("tools", 1), ("stream", 1), ("no_swap", 3), ("vision", 4)):
        res = _passes(strata_eval.evaluate_criteria(LLAMA, _strata(), {**FEATURES, feat: False}))
        assert res[idx] is False and res.count(False) == 1


def test_evaluate_criteria_missing_data_fails():
    res = strata_eval.evaluate_criteria(LLAMA, {}, {})
    assert _passes(res) == [False] * 5


# --- baseline selection, smoke parsing ------------------------------------------------------

def test_llama_baseline_picks_latest_tuned_rows():
    presets = {"FAST_CTX": "32768", "FAST_KV": "q8_0", "LONG_CTX": "131072", "MODEL": "x"}
    tuned_fast = {"FAST_CTX": "32768", "FAST_KV": "q8_0"}
    rows = [
        {"machine": "box", "engine": "llama.cpp", "preset": "fast", "config": tuned_fast,
         "workload": "code", "decode_tps": 1, "ts": "1"},
        {"machine": "box", "engine": "llama.cpp", "preset": "fast", "config": tuned_fast,
         "workload": "code", "decode_tps": 2, "ts": "2"},
        {"machine": "box", "engine": "llama.cpp", "preset": "fast", "config": {"mtp_n": 1},
         "workload": "code", "decode_tps": 3, "ts": "3"},
        {"machine": "other", "engine": "llama.cpp", "preset": "fast", "config": tuned_fast,
         "workload": "code", "decode_tps": 4, "ts": "4"},
        {"machine": "box", "engine": "llama.cpp", "preset": "long",
         "config": {"LONG_CTX": "131072"}, "workload": "long100k", "decode_tps": 5, "ts": "5"},
    ]
    got = strata_eval.llama_baseline(rows, presets, "box")
    assert set(got) == {"fast/code", "long/long100k"}
    assert got["fast/code"]["decode_tps"] == 2
    assert got["long/long100k"]["decode_tps"] == 5


def test_parse_smoke():
    out = "PASS  basic    hello\nFAIL  vision   blue\nPASS  stream   1..10\n"
    assert strata_eval.parse_smoke(out) == {"basic": True, "vision": False, "stream": True}


def test_same_version_accepts_short_shas():
    assert strata_eval.same_version("f7c9e791e", "f7c9e79")
    assert not strata_eval.same_version("f7c9e791e", "abc1234")


# --- strata_eval.sh: llm.service always comes back -------------------------------------------

@pytest.fixture
def stubs(tmp_path):
    """Stub systemctl (logs its args) and curl (healthy) ahead of the real ones on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "systemctl.log"
    (bin_dir / "systemctl").write_text(f'#!/bin/sh\necho "$*" >> "{log}"\n')
    (bin_dir / "curl").write_text("#!/bin/sh\nexit ${CURL_RC:-0}\n")
    for f in bin_dir.iterdir():
        f.chmod(0o755)
    return tmp_path, bin_dir, log


def _eval_py(tmp_path, strata_body, baseline_rc=0):
    """A stand-in for strata_eval.py: logs each phase, then acts per phase."""
    calls = tmp_path / "py.log"
    py = tmp_path / "eval_py"
    py.write_text(
        "#!/bin/bash\n"
        f'echo "$*" >> "{calls}"\n'
        f'if [[ "$1 $2" == "--phase baseline" ]]; then exit {baseline_rc}; fi\n'
        f"{strata_body}\n")
    py.chmod(0o755)
    return py, calls


def _env(bin_dir, py, **extra):
    return {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "STRATA_EVAL_PY": str(py), **extra}


def _wait_for(path: Path, text: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and text in path.read_text():
            return True
        time.sleep(0.1)
    return False


@linux_only
def test_restores_service_on_failure(stubs):
    tmp_path, bin_dir, log = stubs
    py, calls = _eval_py(tmp_path, "exit 1")
    r = subprocess.run([str(EVAL_SH), "--only", "S1"], env=_env(bin_dir, py),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode != 0
    lines = log.read_text().splitlines()
    assert lines == ["--user stop llm", "--user start llm"]
    assert "systemctl --user start llm" in r.stdout  # the manual restore command is printed
    # baseline first (llm still up), then the Strata phase; both get the user's arguments
    assert calls.read_text().splitlines() == ["--phase baseline --only S1",
                                              "--phase strata --only S1"]


@linux_only
def test_baseline_failure_leaves_service_running(stubs):
    tmp_path, bin_dir, log = stubs
    py, _ = _eval_py(tmp_path, "exit 0", baseline_rc=3)
    r = subprocess.run([str(EVAL_SH)], env=_env(bin_dir, py),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode != 0
    assert not log.exists()  # llm was never stopped


def _signal_case(stubs, sig):
    tmp_path, bin_dir, log = stubs
    py, _ = _eval_py(tmp_path, "exec sleep 30")
    p = subprocess.Popen([str(EVAL_SH)], env=_env(bin_dir, py),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert _wait_for(log, "--user stop llm", 10)
        time.sleep(1)
        p.send_signal(sig)
        assert _wait_for(log, "--user start llm", 10)
        assert p.wait(timeout=10) != 0
        assert log.read_text().splitlines() == ["--user stop llm", "--user start llm"]  # once
    finally:
        p.kill()
        p.wait()


@linux_only
def test_restores_service_on_sigint(stubs):
    _signal_case(stubs, signal.SIGINT)


@linux_only
def test_restores_service_on_sigterm(stubs):
    _signal_case(stubs, signal.SIGTERM)


@linux_only
def test_loud_message_when_service_does_not_come_back(stubs):
    tmp_path, bin_dir, log = stubs
    py, _ = _eval_py(tmp_path, "exit 0")
    r = subprocess.run([str(EVAL_SH)], env=_env(bin_dir, py, CURL_RC="7",
                                                STRATA_RESTORE_TIMEOUT="2"),
                       capture_output=True, text=True, timeout=60)
    assert r.returncode != 0
    assert "--user start llm" in log.read_text()
    assert "NOT healthy" in r.stderr


def _session(ctx, started=True, error=None, records=(), smoke=None, swap=0):
    return {"config": strata_eval.strata_config("UD-IQ4_XS", ctx, 3, 0.25), "started": started,
            "error": error, "notes": [], "records": list(records), "smoke": smoke or {},
            "peaks": {"rss_mib": 34000, "vram_mib": 22600, "swap_growth_mib": swap}}


def test_render_summary_flags_and_criteria():
    fast = [{"preset": "fast", "workload": w, "decode_tps": 220.0, "ok": True,
             "config": {"ctx": 32768}} for w in ("code", "prose", "tool")]
    long_ = [{"preset": "long", "workload": w, "decode_tps": 95.0, "ttft_s": 10.0, "ok": True,
              "config": {"ctx": 98304}} for w in ("long32k", "long100k")]
    smoke = {"basic": True, "stream": True, "tools": True, "vision": True}
    runs = {
        "S1": {"run": "S1", "quant": "UD-IQ4_XS", "preset": "fast", "ctx_requested": 32768,
               "attempts": [s := _session(32768, records=fast, smoke=smoke)], "final": s},
        "S2": {"run": "S2", "quant": "UD-IQ4_XS", "preset": "long", "ctx_requested": 131072,
               "attempts": [_session(131072, started=False, error="did not start at ctx 131072"),
                            t := _session(98304, records=long_, smoke=smoke)], "final": t},
    }
    md = strata_eval.render_summary(
        strata_ref="v0.2.29", version="3f72fa282", thinking="on", version_note="HEAD moved",
        sweep=[_session(32768, records=fast)], winner=(3, 0.25, "this sweep"), runs=runs,
        llama=LLAMA, quality={"llama.cpp-UD-IQ4_XS": 90.0, "strata-UD-IQ4_XS": 88.0})
    assert "thinking was NOT disabled" in md and "HEAD moved" in md
    assert "ctx 131072: did not start at ctx 131072" in md
    assert "ran at ctx 98304: 128K did not fit" in md
    assert "UD-IQ3_XXS" not in md.split("## Quality")[0]  # no S3/S4 runs, no IQ3 section
    assert "Quality score: 88.0% (llama.cpp UD-IQ4_XS: 90.0%)" in md
    section = md.split("## UD-IQ4_XS")[1].split("\n## ")[0]
    criteria = [ln for ln in section.splitlines() if ln.startswith("| ") and ln[2].isdigit()]
    assert [("PASS" in ln) for ln in criteria] == [True, True, True, True, True]
