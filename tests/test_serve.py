import http.server
import os
import re
import signal
import sys
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SERVE = ROOT / "scripts" / "serve.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "darwin", reason="serve.sh needs bash 5 (Linux only)"
)

PRESETS = (
    "FAST_CTX=32768\nFAST_KV=q8_0\nFAST_N_CPU_MOE=0\nFAST_MTP_N=0\nFAST_MOE_CACHE_MIB=0\n"
    "LONG_CTX=131072\nLONG_KV=q8_0\nLONG_N_CPU_MOE=6\nLONG_MTP_N=2\nLONG_MOE_CACHE_MIB=0\n"
    "MAX_CTX=196608\nMAX_KV=q4_0\nMAX_N_CPU_MOE=12\nMAX_MTP_N=1\nMAX_MOE_CACHE_MIB=0\n"
)


@pytest.fixture
def presets(tmp_path):
    (tmp_path / "m.gguf").write_text("x")
    (tmp_path / "mm.gguf").write_text("x")
    f = tmp_path / "presets.env"
    f.write_text(f"MODEL={tmp_path / 'm.gguf'}\nMMPROJ={tmp_path / 'mm.gguf'}\n" + PRESETS)
    return f


def run(args, presets, **env):
    e = {**os.environ, "PRESETS_FILE": str(presets), **env}
    return subprocess.run([str(SERVE), *args], capture_output=True, text=True, env=e)


def val(tokens, flag):
    return tokens[tokens.index(flag) + 1]


def test_fast_dry_run_core_args(presets):
    r = run(["fast", "--dry-run"], presets)
    assert r.returncode == 0, r.stderr
    t = r.stdout.split()
    assert val(t, "-c") == "32768"
    assert val(t, "-ctk") == "q8_0" and val(t, "-ctv") == "q8_0"
    assert val(t, "-ngl") == "99"
    assert val(t, "--n-cpu-moe") == "0"
    assert val(t, "-ot") == "per_layer_token_embd=CPU"
    assert val(t, "-fa") == "on"
    assert val(t, "--host") == "127.0.0.1" and val(t, "--port") == "8080"
    assert val(t, "--temp") == "1.0" and val(t, "--top-k") == "20"
    for flag in ["--jinja", "--metrics", "--mmproj", "--api-key-file"]:
        assert flag in t
    # engram table must be fully resident: no mmap, no on-demand disk reads
    assert val(t, "--load-mode") == "none"
    assert val(t, "--lazy-mode") == "off"
    assert "--no-mmap" not in t  # removed upstream (llama.cpp #28334)


def test_no_mtp_or_cache_flags_when_zero(presets):
    t = run(["fast", "--dry-run"], presets).stdout.split()
    assert "--spec-type" not in t
    assert "--moe-cache-mib" not in t


def test_mtp_flags_from_preset(presets):
    t = run(["long", "--dry-run"], presets).stdout.split()
    assert val(t, "--spec-type") == "draft-mtp"
    assert val(t, "--spec-draft-n-max") == "2"
    assert val(t, "--n-cpu-moe") == "6"


def test_overrides(presets):
    t = run(
        ["max", "--dry-run"], presets,
        N_CPU_MOE_OVERRIDE="3", MTP_N_OVERRIDE="2", MOE_CACHE_MIB_OVERRIDE="4096",
    ).stdout.split()
    assert val(t, "--n-cpu-moe") == "3"
    assert val(t, "--spec-draft-n-max") == "2"
    assert val(t, "--moe-cache-mib") == "4096"
    assert val(t, "-ctk") == "q4_0"


def test_unknown_preset_fails(presets):
    r = run(["huge", "--dry-run"], presets)
    assert r.returncode == 2
    assert "unknown preset" in r.stderr


def test_missing_model_fails(presets, tmp_path):
    (tmp_path / "m.gguf").unlink()
    r = run(["fast", "--dry-run"], presets)
    assert r.returncode == 2
    assert "model file not found" in r.stderr


def test_missing_preset_key_fails(presets):
    presets.write_text(presets.read_text().replace("FAST_MTP_N=0\n", ""))
    r = run(["fast", "--dry-run"], presets)
    assert r.returncode == 2
    assert "FAST_MTP_N not set" in r.stderr


def test_unknown_option_fails(presets):
    r = run(["fast", "--dryrun"], presets)
    assert r.returncode == 2
    assert "unknown option" in r.stderr


def test_parallel_unset_has_no_np(presets):
    t = run(["long", "--dry-run"], presets).stdout.split()
    assert "-np" not in t and "--kv-unified" not in t
    assert val(t, "-c") == "131072"


def test_parallel_two_keeps_full_ctx_per_slot(presets):
    r = run(["long", "--dry-run"], presets, LLM_PARALLEL="2")
    assert r.returncode == 0, r.stderr
    t = r.stdout.split()
    assert val(t, "-np") == "2"
    assert val(t, "-c") == str(2 * 131072)
    assert "--kv-unified" in t
    assert val(t, "--kv-unified-per-slot") == "131072"


def test_parallel_one(presets):
    t = run(["long", "--dry-run"], presets, LLM_PARALLEL="1").stdout.split()
    assert val(t, "-np") == "1" and val(t, "-c") == "131072"
    assert "--kv-unified" not in t


@pytest.mark.parametrize("bad", ["0", "-1", "abc", "1.5", ""])
def test_parallel_invalid_fails(presets, bad):
    r = run(["long", "--dry-run"], presets, LLM_PARALLEL=bad)
    if bad == "":
        assert r.returncode == 0 and "-np" not in r.stdout.split()
    else:
        assert r.returncode == 2 and "LLM_PARALLEL" in r.stderr


@pytest.mark.parametrize("bad", ["08", "x", "-1"])
def test_non_integer_override_fails(presets, bad):
    r = run(["long", "--dry-run"], presets, MTP_N_OVERRIDE=bad)
    assert r.returncode == 2
    assert "MTP_N must be a non-negative integer" in r.stderr


def test_missing_model_var_fails(presets):
    presets.write_text("\n".join(l for l in presets.read_text().splitlines() if not l.startswith("MODEL=")))
    r = run(["fast", "--dry-run"], presets)
    assert r.returncode == 2
    assert "MODEL not set" in r.stderr


# --- live tests against tests/fake_llama_server.py (no GPU) ---
FAKE = ROOT / "tests" / "fake_llama_server.py"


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


def port_free(port, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return True
        time.sleep(0.1)
    return False


@pytest.fixture
def live(presets, tmp_path):
    """Start serve.sh against the fake server; yields a handle, always cleans up."""
    key = tmp_path / "key"
    key.write_text("sk-test\n")
    port = free_port()
    procs = []

    def start(preset="fast", new_session=False, **env):
        out = open(tmp_path / f"serve{len(procs)}.out", "w+")
        err = open(tmp_path / f"serve{len(procs)}.err", "w+")
        e = {
            **os.environ,
            "PRESETS_FILE": str(presets),
            "LLAMA_SERVER": str(FAKE),
            "LLM_KEY_FILE": str(key),
            "LLM_PORT": str(port),
            "TMPDIR": str(tmp_path),
            **env,
        }
        p = subprocess.Popen(
            [str(SERVE), preset], stdout=out, stderr=err, env=e,
            start_new_session=new_session,
        )
        p.out, p.err, p.new_session = out, err, new_session
        procs.append(p)
        return p

    def read(f):
        f.flush()
        f.seek(0)
        return f.read()

    def wait_ready(p, timeout=10.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if "ready on" in read(p.out):
                return
            if p.poll() is not None:
                break
            time.sleep(0.1)
        pytest.fail(f"serve.sh not ready (rc={p.poll()}):\n{read(p.out)}\n{read(p.err)}")

    class H:
        pass

    h = H()
    h.port, h.tmp, h.start, h.wait_ready, h.read = port, tmp_path, start, wait_ready, read
    try:
        yield h
    finally:
        for p in procs:
            if p.poll() is None:
                try:
                    if p.new_session:
                        os.killpg(p.pid, signal.SIGKILL)
                    else:
                        p.kill()
                except ProcessLookupError:
                    pass
                p.wait(timeout=5)
            p.out.close()
            p.err.close()
        # reap any fake server still holding the port
        if not port_free(port, timeout=0.5):
            subprocess.run(["pkill", "-KILL", "-f", f"{FAKE} .*--port {port}( |$)"])


def leftover_logs(tmp_path):
    return list(tmp_path.glob("llm-serve.*"))


def test_sigterm_after_ready(live):
    p = live.start()
    live.wait_ready(p)
    assert health_ok(live.port)
    assert len(leftover_logs(live.tmp)) == 1
    p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=10) == 143, live.read(p.err)
    assert port_free(live.port)
    assert not health_ok(live.port)
    assert leftover_logs(live.tmp) == []
    # tee was drained: the server's shutdown lines made it to stdout
    assert "fake llama-server: bye" in live.read(p.out)


def test_killpg_after_ready(live):
    p = live.start(new_session=True)
    live.wait_ready(p)
    os.killpg(p.pid, signal.SIGTERM)
    assert p.wait(timeout=10) == 143, live.read(p.err)
    assert port_free(live.port)
    assert leftover_logs(live.tmp) == []


def test_sigint_after_ready(live):
    p = live.start()
    live.wait_ready(p)
    p.send_signal(signal.SIGINT)
    assert p.wait(timeout=10) == 130, live.read(p.err)
    assert port_free(live.port)
    assert leftover_logs(live.tmp) == []


def test_oom_hint(live):
    p = live.start(FAKE_OOM="1")
    rc = p.wait(timeout=10)
    err = live.read(p.err)
    assert rc != 0
    assert "CUDA out of memory" in err
    assert "exited during load" in err
    assert leftover_logs(live.tmp) == []


def test_port_already_serving(live):
    class Health(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", live.port), Health)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        p = live.start()
        assert p.wait(timeout=10) == 2
        assert "already serving" in live.read(p.err)
    finally:
        srv.shutdown()
        srv.server_close()
    assert leftover_logs(live.tmp) == []


@pytest.mark.parametrize("group", [False, True])
def test_sigterm_during_load(live, group):
    p = live.start(new_session=group, FAKE_LOAD_DELAY="30")
    deadline = time.monotonic() + 10
    while "loading model" not in live.read(p.out) and time.monotonic() < deadline:
        time.sleep(0.1)
    time.sleep(0.3)
    if group:
        os.killpg(p.pid, signal.SIGTERM)
    else:
        p.send_signal(signal.SIGTERM)
    assert p.wait(timeout=10) == 143, live.read(p.err)
    assert port_free(live.port)
    assert leftover_logs(live.tmp) == []


ERROR_RE = re.compile(r"out of memory|cudamalloc failed|failed to allocate", re.I)


def test_log_keeps_only_error_lines(live):
    # The temp log only feeds oom_hint; under systemd a full copy would grow for the
    # service's lifetime and duplicate journald.
    p = live.start()
    live.wait_ready(p)
    (log,) = leftover_logs(live.tmp)
    lines = [l for l in log.read_text().splitlines() if l.strip()]
    assert all(ERROR_RE.search(l) for l in lines), lines
    assert "listening" in live.read(p.out)  # normal output still reaches stdout


def test_stale_logs_removed_at_start(live):
    stale = live.tmp / "llm-serve.OLD123"
    stale.write_text("from a SIGKILLed run\n")
    p = live.start()
    live.wait_ready(p)
    assert not stale.exists()


def test_crash_after_ready_exits_nonzero(live):
    # systemd must see a failure (and restart) when llama-server dies on its own.
    p = live.start(FAKE_DIE_AFTER="2")
    live.wait_ready(p)
    assert p.wait(timeout=10) != 0
    assert leftover_logs(live.tmp) == []
