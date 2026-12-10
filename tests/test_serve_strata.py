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
pid_file = os.environ.get("FAKE_PID_FILE")
if pid_file:
    open(pid_file, "w").write(str(os.getpid()))
term_log = os.environ.get("FAKE_TERM_LOG")
def bye():
    print("fake front: bye", flush=True)
    os._exit(0)
def on_term(*_):
    # Log every TERM; exit a little later so a second TERM would be logged too.
    if term_log:
        with open(term_log, "a") as f:
            f.write("TERM\n")
    threading.Timer(0.3, bye).start()
signal.signal(signal.SIGTERM, on_term)
signal.signal(signal.SIGUSR1, lambda *_: os._exit(2))  # the front dies with status 2
loaded_file = os.environ.get("FAKE_LOADED_FILE")  # "true" | "false" | "junk" (non-JSON); unset: loaded
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_response(404); self.end_headers(); return
        state = open(loaded_file).read().strip() if loaded_file else "true"
        body = b"not json" if state == "junk" else json.dumps({"loaded": state == "true"}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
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


# --- service mode (--service): port 8080, single TERM, engine watchdog ---
def test_8080_refused_without_service(env_file):
    r = run(["UD-IQ4_XS", "--dry-run"], env_file, STRATA_PORT="8080")
    assert r.returncode == 2
    assert "8080" in r.stderr


def test_8080_allowed_with_service(env_file):
    e = {k: v for k, v in os.environ.items() if k != "STRATA_PORT"}
    r = subprocess.run(
        [str(SERVE), "UD-IQ4_XS", "--ctx", "65536", "--spec", "3", "--spec-min-p", "0.35",
         "--service", "--dry-run"],
        capture_output=True, text=True, timeout=60,
        env={**e, "STRATA_ENV_FILE": str(env_file), "LLM_KEY_FILE": str(env_file.parent / "key"),
             "TMPDIR": str(env_file.parent)},
    )
    assert r.returncode == 0, r.stderr
    t = r.stdout.split()
    assert val(t, "--host") == "127.0.0.1" and val(t, "--port") == "8080"
    assert "strata-service.log" in r.stdout
    assert val(t, "--max-context") == "65536"


@pytest.mark.parametrize("var,value", [("STRATA_WATCHDOG_S", "0"), ("STRATA_WATCHDOG_S", "x"),
                                       ("STRATA_WATCHDOG_POLL_S", "-1"), ("STRATA_STOP_TIMEOUT_S", "0.0"),
                                       ("STRATA_READY_TIMEOUT_S", "0"), ("STRATA_READY_TIMEOUT_S", "x")])
def test_bad_watchdog_values_exit_2(env_file, var, value):
    r = run(["UD-IQ4_XS", "--service", "--dry-run"], env_file, **{var: value})
    assert r.returncode == 2
    assert var in r.stderr


def test_watchdog_values_ignored_without_service(env_file):
    r = run(["UD-IQ4_XS", "--dry-run"], env_file, STRATA_WATCHDOG_S="x", STRATA_WATCHDOG_POLL_S="0")
    assert r.returncode == 0, r.stderr


WATCHDOG_S = 1.0


class Service:
    """serve_strata.sh --service against the fake front on a free port, in its own session."""

    def __init__(self, env_file, tmp_path, loaded="true", **extra_env):
        (tmp_path / "server.py").write_text(FAKE_FRONT)
        self.tmp = tmp_path
        self.port = free_port()
        self.loaded = tmp_path / "loaded"
        self.set(loaded)
        self.term_log = tmp_path / "terms"
        self.pid_file = tmp_path / "front.pid"
        self.logs = tmp_path / "logs"
        self.out_path = tmp_path / "serve.out"
        self.out = open(self.out_path, "w+")
        self.p = subprocess.Popen(
            [str(SERVE), "UD-IQ4_XS", "--spec", "3", "--service"],
            stdout=self.out, stderr=subprocess.STDOUT, start_new_session=True,
            env={**os.environ, "STRATA_ENV_FILE": str(env_file), "LLM_KEY_FILE": str(tmp_path / "key"),
                 "TMPDIR": str(tmp_path), "STRATA_PORT": str(self.port), "STRATA_LOG_DIR": str(self.logs),
                 "STRATA_WATCHDOG_S": str(WATCHDOG_S), "STRATA_WATCHDOG_POLL_S": "0.1",
                 "STRATA_STOP_TIMEOUT_S": "1",
                 "FAKE_LOADED_FILE": str(self.loaded), "FAKE_TERM_LOG": str(self.term_log),
                 "FAKE_PID_FILE": str(self.pid_file), **extra_env},
        )

    def set(self, state):
        tmp = self.loaded.with_suffix(".tmp")
        tmp.write_text(state)
        tmp.replace(self.loaded)

    def text(self):
        return self.out_path.read_text()

    def wait_for(self, needle, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and needle not in self.text():
            assert self.p.poll() is None, self.text()
            time.sleep(0.05)
        assert needle in self.text(), self.text()

    def terms(self):
        return self.term_log.read_text().split() if self.term_log.exists() else []

    def close(self):
        if self.p.poll() is None:
            os.killpg(self.p.pid, signal.SIGKILL)
            self.p.wait(timeout=5)
        self.out.close()


@pytest.fixture
def service(env_file, tmp_path):
    made = []

    def start(**kw):
        s = Service(env_file, tmp_path, **kw)
        made.append(s)
        return s

    yield start
    for s in made:
        s.close()


def test_service_logs_to_service_log(service):
    s = service()
    s.wait_for("ready on")
    s.p.send_signal(signal.SIGTERM)
    assert s.p.wait(timeout=10) == 143
    log = (s.logs / "strata-service.log").read_text()
    assert "fake front: engine args" in log and "fake front: bye" in log
    assert KEY not in log


def test_watchdog_ignores_initial_load(service):
    s = service(loaded="false")
    time.sleep(3 * WATCHDOG_S)
    assert s.p.poll() is None, s.text()
    assert "ready on" not in s.text()
    s.set("true")
    s.wait_for("ready on")
    time.sleep(0.5)
    assert s.p.poll() is None, s.text()
    assert s.terms() == []


def test_watchdog_exits_3_when_engine_stays_down(service):
    s = service()
    s.wait_for("ready on")
    s.set("false")
    assert s.p.wait(timeout=10) == 3, s.text()
    assert "engine not loaded for" in s.text()
    assert s.terms() == ["TERM"]  # stopped through the single-TERM path
    assert not health_ok(s.port)
    assert "engine not loaded for" in (s.logs / "strata-service.log").read_text()


def test_watchdog_counts_non_json_polls(service):
    s = service()
    s.wait_for("ready on")
    s.set("junk")
    assert s.p.wait(timeout=10) == 3, s.text()
    assert s.terms() == ["TERM"]


def test_watchdog_kills_a_hung_front(service):
    s = service()
    s.wait_for("ready on")
    front = int(s.pid_file.read_text())
    os.kill(front, signal.SIGSTOP)  # accepts connections, never answers, ignores TERM until resumed
    try:
        assert s.p.wait(timeout=15) == 3, s.text()
    finally:
        try:
            os.kill(front, signal.SIGCONT)
        except ProcessLookupError:
            pass
    assert "did not stop" in s.text()
    with pytest.raises(ProcessLookupError):
        os.kill(front, 0)


def test_watchdog_recovers_from_blip(service):
    s = service()
    s.wait_for("ready on")
    s.set("false")
    time.sleep(WATCHDOG_S * 0.3)
    s.set("true")
    time.sleep(WATCHDOG_S * 1.5)
    assert s.p.poll() is None, s.text()
    # A second blip gets a fresh window: the first one's bad time does not carry over.
    s.set("false")
    time.sleep(WATCHDOG_S * 0.6)
    s.set("true")
    time.sleep(WATCHDOG_S * 0.5)
    assert s.p.poll() is None, s.text()
    assert s.terms() == []


def test_service_forwards_single_term(service):
    s = service()
    s.wait_for("ready on")
    s.p.send_signal(signal.SIGTERM)  # the script's PID only, as KillMode=mixed does
    assert s.p.wait(timeout=10) == 143, s.text()
    assert s.terms() == ["TERM"]
    assert not health_ok(s.port)
    assert list(s.tmp.glob("strata-run.*")) == []


def test_service_front_exit_while_serving_is_1(service):
    s = service()
    s.wait_for("ready on")
    os.kill(int(s.pid_file.read_text()), signal.SIGUSR1)  # the front exits with status 2
    assert s.p.wait(timeout=10) == 1, s.text()


def test_service_front_exit_during_load_passes_status_through(service):
    s = service(loaded="false")
    deadline = time.monotonic() + 20
    while not s.pid_file.exists():
        assert time.monotonic() < deadline and s.p.poll() is None, s.text()
        time.sleep(0.05)
    os.kill(int(s.pid_file.read_text()), signal.SIGUSR1)  # e.g. a config error: status 2
    assert s.p.wait(timeout=10) == 2, s.text()  # RestartPreventExitStatus stops the restart loop


def test_service_busy_port_exits_1(env_file, tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        r = run(["UD-IQ4_XS", "--service"], env_file, STRATA_PORT=str(port),
                STRATA_LOG_DIR=str(tmp_path / "logs"))
    assert r.returncode == 1, r.stderr
    assert "in use" in r.stderr


def test_ready_timeout_is_a_deadline_and_stops_the_front(service):
    s = service(loaded="false", STRATA_READY_TIMEOUT_S="1.5")
    t0 = time.monotonic()
    assert s.p.wait(timeout=15) == 1, s.text()
    assert time.monotonic() - t0 < 10
    assert "not ready after 1.5s, stopping" in s.text() and "ready on" not in s.text()
    assert s.terms() == ["TERM"]  # stopped through stop_front's single TERM
    assert not health_ok(s.port)
