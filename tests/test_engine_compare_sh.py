"""engine_compare.sh: refuses unsafe starts, owns llm, and always restores it.

Stubs only: systemctl (logs its args), engine_compare.py (a bash stand-in), an ollama binary and a
GGUF in tmp_path, and HEALTH_URL as a file:// URL (curl reads it like the /health body).
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SH = ROOT / "scripts" / "engine_compare.sh"

linux_only = pytest.mark.skipif(sys.platform == "darwin",
                                reason="engine_compare.sh needs bash 5 (Linux only)")
pytestmark = linux_only


@pytest.fixture
def env(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    syslog = tmp_path / "systemctl.log"
    systemctl = bin_dir / "systemctl"
    systemctl.write_text(f'#!/bin/sh\necho "$*" >> "{syslog}"\n')
    systemctl.chmod(0o755)
    ollama_dir = tmp_path / "ollama-0.0.fake"
    (ollama_dir / "bin").mkdir(parents=True)
    ollama = ollama_dir / "bin" / "ollama"
    ollama.write_text("#!/bin/sh\necho 'ollama version is 0.0.fake'\n")
    ollama.chmod(0o755)
    gguf = tmp_path / "merged.gguf"
    gguf.write_text("gguf")
    ollama_env = tmp_path / "ollama.env"
    ollama_env.write_text(f"OLLAMA_VERSION=0.0.fake\nOLLAMA_DIR={tmp_path}/ollama-<ver>\n"
                          f"OLLAMA_MODEL_FILE={gguf}\n")
    llm_env = tmp_path / "llm.env"
    llm_env.write_text("ENGINE=llama.cpp\nPRESET=fast\n")
    presets = tmp_path / "presets.env"
    presets.write_text("FAST_CTX=32768\n")
    health = tmp_path / "health.json"
    health.write_text('{"status": "ok"}')
    e = {**os.environ, "SYSTEMCTL": str(systemctl), "OLLAMA_ENV_FILE": str(ollama_env),
         "LLM_ENV_FILE": str(llm_env), "PRESETS_FILE": str(presets),
         "HEALTH_URL": f"file://{health}", "ENGINE_COMPARE_RESTORE_TIMEOUT": "3"}
    e.pop("ENGINE_COMPARE_PIDFILE", None)
    return {"tmp": tmp_path, "env": e, "syslog": syslog, "ollama": ollama, "gguf": gguf,
            "llm_env": llm_env, "health": health}


def _py(env, body: str) -> Path:
    """A stand-in for engine_compare.py: logs its args, then runs body."""
    calls = env["tmp"] / "py.log"
    py = env["tmp"] / "engine_compare_py"
    py.write_text(f'#!/bin/bash\necho "$*" >> "{calls}"\n{body}\n')
    py.chmod(0o755)
    env["env"]["ENGINE_COMPARE_PY"] = str(py)
    return calls


def _run(env, *args, timeout=60):
    return subprocess.run([str(SH), *args], env=env["env"], capture_output=True, text=True,
                          timeout=timeout)


def _syslog(env) -> list[str]:
    return env["syslog"].read_text().splitlines() if env["syslog"].exists() else []


def _wait_for(path: Path, text: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and text in path.read_text():
            return True
        time.sleep(0.1)
    return False


def test_success_stops_and_restores_llm(env):
    calls = _py(env, "exit 0")
    r = _run(env, "--only", "ollama-2", "--runs", "1")
    assert r.returncode == 0, r.stderr
    assert _syslog(env) == ["--user stop llm", "--user start llm"]
    assert calls.read_text().splitlines() == ["--only ollama-2 --runs 1"]
    assert "systemctl --user start llm" in r.stdout  # the manual restore command is printed


def test_restores_llm_on_failure_and_signal(env):
    _py(env, "exit 1")
    r = _run(env)
    assert r.returncode == 1  # the run's status is preserved
    assert _syslog(env) == ["--user stop llm", "--user start llm"]

    env["syslog"].unlink()
    _py(env, "exec sleep 30")
    p = subprocess.Popen([str(SH)], env=env["env"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    try:
        assert _wait_for(env["syslog"], "--user stop llm", 10)
        time.sleep(0.5)
        p.send_signal(signal.SIGTERM)
        assert _wait_for(env["syslog"], "--user start llm", 10)
        assert p.wait(timeout=20) != 0
        assert _syslog(env) == ["--user stop llm", "--user start llm"]  # restored once
    finally:
        p.kill()
        p.wait()


def test_restores_llm_on_sigint(env):
    _py(env, "exec sleep 30")
    p = subprocess.Popen([str(SH)], env=env["env"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    try:
        assert _wait_for(env["syslog"], "--user stop llm", 10)
        time.sleep(0.5)
        p.send_signal(signal.SIGINT)
        assert p.wait(timeout=20) == 130
        assert _syslog(env) == ["--user stop llm", "--user start llm"]
    finally:
        p.kill()
        p.wait()


def test_signal_exit_3_when_llm_does_not_come_back(env):
    _py(env, "exec sleep 30")
    env["health"].unlink()
    p = subprocess.Popen([str(SH)], env=env["env"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    try:
        assert _wait_for(env["syslog"], "--user stop llm", 10)
        time.sleep(0.5)
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=30) == 3  # the endpoint is down: that outranks the signal
    finally:
        p.kill()
        p.wait()


def test_refuses_when_ollama_missing(env):
    calls = _py(env, "exit 0")
    env["ollama"].unlink()
    r = _run(env)
    assert r.returncode == 2
    assert "ollama" in r.stderr and "setup_ollama.sh" in r.stderr
    assert _syslog(env) == [] and not calls.exists()  # llm never stopped, nothing ran


def test_ollama_bin_override(env):
    _py(env, "exit 0")
    env["ollama"].unlink()
    other = env["tmp"] / "other-ollama"
    other.write_text("#!/bin/sh\n")
    other.chmod(0o755)
    env["env"]["OLLAMA_BIN"] = str(other)
    assert _run(env).returncode == 0


def test_refuses_when_gguf_missing(env):
    _py(env, "exit 0")
    env["gguf"].unlink()
    r = _run(env)
    assert r.returncode == 2 and "GGUF" in r.stderr
    assert _syslog(env) == []


def test_refuses_when_llm_config_invalid(env):
    _py(env, "exit 0")
    env["llm_env"].write_text("ENGINE=bogus\n")
    r = _run(env)
    assert r.returncode == 2 and "serve_llm.sh" in r.stderr
    assert _syslog(env) == []


def test_waits_for_loaded_when_llm_runs_strata(env):
    _py(env, "exit 0")
    sp = env["tmp"] / "strata.presets.env"
    sp.write_text("STRATA_QUANT=UD-IQ4_XS\nSTRATA_SPEC=3\nSTRATA_SPEC_MIN_P=0.35\n"
                  "STRATA_DEFAULT_PRESET=max\nSTRATA_MAX_CTX=196608\n")
    env["env"]["STRATA_PRESETS_FILE"] = str(sp)
    env["llm_env"].write_text("ENGINE=strata\nPRESET=max\n")
    env["health"].write_text('{"status": "ok", "loaded": false}')
    r = _run(env)
    assert r.returncode == 3  # llm answered but never loaded: the endpoint is down
    assert "NOT healthy" in r.stderr
    env["syslog"].unlink()
    env["health"].write_text('{"status": "ok", "loaded": true}')
    r = _run(env)
    assert r.returncode == 0, r.stderr


def test_loud_message_when_llm_does_not_come_back(env):
    _py(env, "exit 0")
    env["health"].unlink()
    r = _run(env)
    assert r.returncode == 3
    assert "--user start llm" in _syslog(env)
    assert "NOT healthy" in r.stderr


def test_restore_kills_engine_group_left_behind(env):
    child = env["tmp"] / "child.pid"
    # The "engine" leads its own group, leaves a member running; engine_compare.py then dies.
    _py(env, f"setsid bash -c 'echo $$ > \"$ENGINE_COMPARE_PIDFILE\"; "
             f"sleep 300 & echo $! > \"{child}\"; exit 0'\nsleep 0.5\nexit 1")
    r = _run(env)
    assert r.returncode == 1
    pid = int(child.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except OSError:
            break
        if state == "Z":
            break
        time.sleep(0.1)
    else:
        os.kill(pid, signal.SIGKILL)
        pytest.fail("the engine's process group survived the restore")
    assert "killing what is left of the engine process group" in r.stdout


def test_no_sudo():
    assert "sudo" not in SH.read_text()
