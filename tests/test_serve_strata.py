import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SERVE = ROOT / "scripts" / "serve_strata.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "darwin", reason="serve_strata.sh needs bash 5 (Linux only)"
)

KEY = "sekrit-123"
QUANTS = ("UD-IQ4_XS", "UD-IQ3_XXS")


@pytest.fixture
def env_file(tmp_path):
    """A strata.env whose binaries, packs and source GGUFs are stand-ins under tmp_path."""
    for exe in ("strata", "strata-vision"):
        (tmp_path / exe).write_text("#!/bin/sh\n")
        (tmp_path / exe).chmod(0o755)
    (tmp_path / "server.py").write_text("x")
    src = tmp_path / "src"
    src.mkdir()
    (src / "mmproj-F16.gguf").write_text("x")
    for q in QUANTS:
        pack = tmp_path / "packs" / q
        (pack / "mtp-rt").mkdir(parents=True)
        (pack / "tokenizer").mkdir()
        (pack / ".done").write_text("")
        (src / q).mkdir()
        (src / q / f"Qwen4-35B-A3B-{q}-00002-of-00002.gguf").write_text("x")
    f = tmp_path / "strata.env"
    f.write_text(
        f"STRATA_BIN={tmp_path / 'strata'}\n"
        f"STRATA_VISION_BIN={tmp_path / 'strata-vision'}\n"
        f"STRATA_HTTP={tmp_path / 'server.py'}\n"
        f"STRATA_MODELS={tmp_path / 'packs'}\n"
        f"STRATA_GGUF_SRC={src}\n"
        f"STRATA_MMPROJ={src / 'mmproj-F16.gguf'}\n"
        'STRATA_MTP_FLAGS="--mtp-hnorm stream --mtp-q4 all"\n'
    )
    key = tmp_path / "key"
    key.write_text(KEY + "\n")
    key.chmod(0o600)
    return f


def run(args, env_file, **env):
    e = {
        **os.environ,
        "STRATA_ENV_FILE": str(env_file),
        "LLM_KEY_FILE": str(env_file.parent / "key"),
        "TMPDIR": str(env_file.parent),
        **env,
    }
    return subprocess.run([str(SERVE), *args], capture_output=True, text=True, env=e, timeout=60)


def val(tokens, flag):
    return tokens[tokens.index(flag) + 1]


def test_dry_run_binds_localhost_8081(env_file):
    r = run(["UD-IQ4_XS", "--dry-run"], env_file)
    assert r.returncode == 0, r.stderr
    assert "127.0.0.1" in r.stdout and "8081" in r.stdout
    assert "0.0.0.0" not in r.stdout
    t = r.stdout.split()
    assert val(t, "--host") == "127.0.0.1" and val(t, "--port") == "8081"


def test_dry_run_engine_args(env_file):
    r = run(["UD-IQ3_XXS", "--dry-run"], env_file)
    assert r.returncode == 0, r.stderr
    t = r.stdout.split()
    pack = env_file.parent / "packs" / "UD-IQ3_XXS"
    assert val(t, "--pack") == str(pack)
    assert val(t, "--native") == str(pack / "trunk40.gguf")
    assert val(t, "--native-dense-gguf") == str(pack / "trunk40.gguf")
    assert val(t, "--ple-gguf").endswith("UD-IQ3_XXS-00002-of-00002.gguf")
    assert val(t, "--mtp") == str(pack / "mtp-rt")
    assert val(t, "--max-context") == "32768"
    assert val(t, "--kv") == "int8"
    assert val(t, "--mtp-q4") == "all" and val(t, "--mtp-hnorm") == "stream"
    assert "--vision" in t  # CPU vision on


def test_key_not_in_argv(env_file):
    r = run(["UD-IQ4_XS", "--dry-run"], env_file)
    assert r.returncode == 0, r.stderr
    assert KEY not in r.stdout and KEY not in r.stderr
    assert "--api-key" not in r.stdout


def test_unknown_quant_exits_2(env_file):
    r = run(["Q4_K_M", "--dry-run"], env_file)
    assert r.returncode == 2
    assert "unknown quant" in r.stderr


def test_missing_pack_exits_2(env_file):
    (env_file.parent / "packs" / "UD-IQ4_XS" / ".done").unlink()
    r = run(["UD-IQ4_XS", "--dry-run"], env_file)
    assert r.returncode == 2
    assert "setup_strata.sh" in r.stderr


def test_refuses_busy_port(env_file):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 8081))
    except OSError:
        s.close()
        pytest.skip("127.0.0.1:8081 is already in use on this box")
    s.listen()
    try:
        r = run(["UD-IQ4_XS"], env_file)
    finally:
        s.close()
    assert r.returncode == 2
    assert "8081" in r.stderr


def test_spec_flags_passed(env_file):
    r = run(["UD-IQ4_XS", "--ctx", "131072", "--spec", "3", "--spec-min-p", "0.25", "--dry-run"], env_file)
    assert r.returncode == 0, r.stderr
    assert "--spec 3" in r.stdout and "--spec-min-p 0.25" in r.stdout
    assert "--max-context 131072" in r.stdout


@pytest.mark.parametrize("args", [
    ["--ctx", "32k"], ["--spec", "1"], ["--spec", "x"], ["--spec-min-p", "2"], ["--bogus"], ["--ctx"],
])
def test_bad_options_exit_2(env_file, args):
    r = run(["UD-IQ4_XS", *args, "--dry-run"], env_file)
    assert r.returncode == 2, r.stdout


# --- live test against a stand-in HTTP front (no GPU) ---
FAKE_FRONT = r'''
import http.server, json, os, signal, stat, sys, threading, time
cfg_path = sys.argv[sys.argv.index("--config") + 1]
port = int(sys.argv[sys.argv.index("--port") + 1])
cfg = json.load(open(cfg_path))
mode = stat.S_IMODE(os.stat(cfg_path).st_mode)
key_ok = os.environ.get("STRATA_API_KEY") == "sekrit-123"
print(f"fake front: key_ok={key_ok} cfg_mode={mode:o} key_in_cfg={'sekrit-123' in open(cfg_path).read()}", flush=True)
print("fake front: engine args " + " ".join(cfg["args"]), flush=True)
def bye(*_):
    print("fake front: bye", flush=True)
    os._exit(0)
signal.signal(signal.SIGTERM, bye)
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404); self.end_headers()
    def log_message(self, *a): pass
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
'''


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def health_ok(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as r:
            return r.status == 200
    except OSError:
        return False


def test_killpg_after_ready_cleans_up(env_file, tmp_path):
    (tmp_path / "server.py").write_text(FAKE_FRONT)
    port = free_port()
    logs = tmp_path / "logs"
    out = open(tmp_path / "serve.out", "w+")
    p = subprocess.Popen(
        [str(SERVE), "UD-IQ4_XS", "--spec", "3"], stdout=out, stderr=subprocess.STDOUT,
        env={**os.environ, "STRATA_ENV_FILE": str(env_file), "LLM_KEY_FILE": str(tmp_path / "key"),
             "TMPDIR": str(tmp_path), "STRATA_PORT": str(port), "STRATA_LOG_DIR": str(logs)},
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and "ready on" not in (tmp_path / "serve.out").read_text():
            assert p.poll() is None, (tmp_path / "serve.out").read_text()
            time.sleep(0.1)
        text = (tmp_path / "serve.out").read_text()
        assert "ready on" in text, text
        assert health_ok(port)
        assert "key_ok=True cfg_mode=600 key_in_cfg=False" in text
        assert "--spec 3" in text
        os.killpg(p.pid, signal.SIGTERM)
        assert p.wait(timeout=10) == 143
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait(timeout=5)
        out.close()
    assert not health_ok(port)
    assert list(tmp_path.glob("strata-run.*")) == []  # temp run config removed
    log = (logs / "strata-UD-IQ4_XS-32768.log").read_text()
    assert "fake front: engine args" in log and "fake front: bye" in log
    assert KEY not in log


def test_missing_python_reported_before_port(env_file):
    r = run(["UD-IQ4_XS"], env_file, STRATA_PYTHON=str(env_file.parent / "nope" / "python"))
    assert r.returncode == 2
    assert "python" in r.stderr.lower() and "in use" not in r.stderr
