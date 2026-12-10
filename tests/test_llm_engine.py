import shutil
import subprocess
import time
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "llm_engine.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "darwin", reason="llm_engine.sh needs bash 5 (Linux only)"
)

LLAMA_PRESETS = "FAST_CTX=32768\nLONG_CTX=131072\nMAX_CTX=262144\n"
STRATA_PRESETS = (
    "# generated\n"
    "STRATA_QUANT=UD-IQ4_XS\n"
    "STRATA_SPEC=3\n"
    "STRATA_SPEC_MIN_P=0.35\n"
    "STRATA_DEFAULT_PRESET=max\n"
    "STRATA_MAX_CTX=196608\n"
    "STRATA_LONG_CTX=131072\n"
)
LLM_ENV = "# Engine for the llm service.\nENGINE=llama.cpp\nPRESET=fast\n"

# Stubs: never the real systemctl/curl/journalctl. Each logs its argv.
SYSTEMCTL = """#!/bin/bash
echo "$*" >> "$STUB_DIR/systemctl.log"
if [[ "$*" == *is-active* ]]; then echo "${STUB_ACTIVE:-active}"; [[ "${STUB_ACTIVE:-active}" == active ]]; exit; fi
exit "${STUB_SYSTEMCTL_RC:-0}"
"""
# Responses: one "CODE BODY" per line; call n uses line n (the last line repeats).
CURL = """#!/bin/bash
echo "$*" >> "$STUB_DIR/curl.log"
n=$(( $(cat "$STUB_DIR/curl.count" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$STUB_DIR/curl.count"
total=$(wc -l < "$STUB_DIR/curl.responses")
(( n > total )) && n=$total
line=$(sed -n "${n}p" "$STUB_DIR/curl.responses")
code=${line%% *}; body=${line#* }
[[ "$code" == 000 ]] && { printf '000'; exit 7; }
printf '%s\\n%s' "$body" "$code"
"""
JOURNALCTL = """#!/bin/bash
echo "$*" >> "$STUB_DIR/journalctl.log"
[[ -n "${STUB_JOURNAL_FAIL:-}" ]] && exit 1
echo "log line from llm"
"""


@pytest.fixture
def env(tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, body in (("systemctl", SYSTEMCTL), ("curl", CURL), ("journalctl", JOURNALCTL)):
        p = stubs / name
        p.write_text(body)
        p.chmod(0o755)
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "llm.env").write_text(LLM_ENV)
    (cfg / "strata.presets.env").write_text(STRATA_PRESETS)
    (cfg / "presets.env").write_text(LLAMA_PRESETS)
    unit_dir = tmp_path / "units"
    unit_dir.mkdir()
    # Installed unit identical to the rendered template, so no reinstall by default.
    rendered = (ROOT / "systemd" / "llm.service").read_text().replace("@ROOT@", str(ROOT))
    (unit_dir / "llm.service").write_text(rendered)
    e = {
        "PATH": f"{stubs}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "STUB_DIR": str(stubs),
        "LLM_ENV_FILE": str(cfg / "llm.env"),
        "LLM_LOCAL_ENV_FILE": str(cfg / "llm.local.env"),
        "STRATA_PRESETS_FILE": str(cfg / "strata.presets.env"),
        "PRESETS_FILE": str(cfg / "presets.env"),
        "UNIT_DIR": str(unit_dir),
        "LLM_HEALTH_URL": "http://127.0.0.1:1/health",
        "LLM_READY_TIMEOUT_S": "10",
        "LLM_POLL_S": "0",
    }
    return tmp_path, e


def responses(tmp_path, *lines):
    (tmp_path / "stubs" / "curl.responses").write_text("".join(l + "\n" for l in lines))


def run(env, *args, **extra):
    e = dict(env[1])
    e.update(extra)
    return subprocess.run(
        [str(SCRIPT), *args], env=e, capture_output=True, text=True, timeout=60
    )


def log(tmp_path, name):
    p = tmp_path / "stubs" / f"{name}.log"
    return p.read_text() if p.exists() else ""


def llm_env(tmp_path):
    return (tmp_path / "config" / "llm.env").read_text()


def local_env(tmp_path):
    p = tmp_path / "config" / "llm.local.env"
    return p.read_text() if p.exists() else None


def no_temp_left(tmp_path):
    return not [p for p in (tmp_path / "config").iterdir() if p.name.startswith(".llm")]


def test_bad_engine_leaves_config(env):
    tmp_path, _ = env
    r = run(env, "vllm")
    assert r.returncode == 2
    assert "vllm" in r.stderr
    assert llm_env(tmp_path) == LLM_ENV
    assert log(tmp_path, "systemctl") == ""


def test_bad_preset_leaves_config(env):
    tmp_path, _ = env
    r = run(env, "strata", "huge")
    assert r.returncode == 2
    assert "huge" in r.stderr
    assert llm_env(tmp_path) == LLM_ENV and local_env(tmp_path) is None
    assert log(tmp_path, "systemctl") == ""
    assert no_temp_left(tmp_path)


def test_bad_llama_preset_leaves_config(env):
    tmp_path, _ = env
    r = run(env, "llama.cpp", "huge")
    assert r.returncode == 2
    assert llm_env(tmp_path) == LLM_ENV
    assert log(tmp_path, "systemctl") == ""


def test_too_many_args(env):
    tmp_path, _ = env
    r = run(env, "strata", "max", "extra")
    assert r.returncode == 2
    assert log(tmp_path, "systemctl") == ""


def test_switch_to_strata_writes_and_restarts(env):
    tmp_path, _ = env
    responses(tmp_path, '200 {"status":"ok","loaded":true}')
    r = run(env, "strata", "max")
    assert r.returncode == 0, r.stdout + r.stderr
    assert local_env(tmp_path) == "ENGINE=strata\nPRESET=max\n"
    assert llm_env(tmp_path) == LLM_ENV  # the tracked default is never written
    assert no_temp_left(tmp_path)
    assert "--user restart llm" in log(tmp_path, "systemctl")
    assert "daemon-reload" not in log(tmp_path, "systemctl")
    assert "ready" in r.stdout


def test_strata_default_preset_written_explicitly(env):
    tmp_path, _ = env
    responses(tmp_path, '200 {"loaded":true}')
    r = run(env, "strata")
    assert r.returncode == 0, r.stdout + r.stderr
    assert local_env(tmp_path) == "ENGINE=strata\nPRESET=max\n"


def test_llama_default_preset_fast_and_waits_for_200(env):
    tmp_path, e = env
    (tmp_path / "config" / "llm.env").write_text("ENGINE=strata\nPRESET=max\n")
    responses(tmp_path, "000 -", '503 {"error":"loading"}', '200 {"status":"ok"}')
    r = run(env, "llama.cpp")
    assert r.returncode == 0, r.stdout + r.stderr
    assert local_env(tmp_path) == "ENGINE=llama.cpp\nPRESET=fast\n"
    assert llm_env(tmp_path) == "ENGINE=strata\nPRESET=max\n"
    assert (tmp_path / "stubs" / "curl.count").read_text().strip() == "3"


def test_waits_for_loaded_true(env):
    tmp_path, _ = env
    responses(tmp_path, '200 {"loaded":false}', '200 {"loaded":false}', '200 {"loaded":true}')
    r = run(env, "strata", "max")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "stubs" / "curl.count").read_text().strip() == "3"


def test_strata_non_json_body_is_not_ready(env):
    tmp_path, _ = env
    responses(tmp_path, '200 "loaded": true but not json', '200 {"loaded":true}')
    r = run(env, "strata", "max")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "stubs" / "curl.count").read_text().strip() == "2"


def test_timeout_exits_1_with_rollback_hint(env):
    tmp_path, _ = env
    responses(tmp_path, '200 {"loaded":false}')
    r = run(env, "strata", "max", LLM_READY_TIMEOUT_S="2", LLM_POLL_S="0.2")
    assert r.returncode == 1
    out = r.stdout + r.stderr
    assert "llm_engine.sh llama.cpp fast" in out
    assert "log line from llm" in out
    assert "-u llm -n 20 --no-pager" in log(tmp_path, "journalctl")
    # The config stays switched (the rollback is the user's explicit command).
    assert local_env(tmp_path) == "ENGINE=strata\nPRESET=max\n"


def test_timeout_journal_failure_still_exits_1(env):
    tmp_path, _ = env
    responses(tmp_path, "000 -")
    r = run(env, "strata", "max", LLM_READY_TIMEOUT_S="1", LLM_POLL_S="0.2",
            STUB_JOURNAL_FAIL="1")
    assert r.returncode == 1
    assert "llm_engine.sh llama.cpp fast" in r.stdout + r.stderr


def test_service_failed_stops_waiting(env):
    tmp_path, _ = env
    responses(tmp_path, "000 -")
    t0 = time.monotonic()
    r = run(env, "strata", "max", STUB_ACTIVE="failed", LLM_READY_TIMEOUT_S="30",
            LLM_POLL_S="0.1")
    elapsed = time.monotonic() - t0
    assert r.returncode == 1
    assert "llm service failed" in r.stderr
    assert "not ready after" not in r.stderr
    assert elapsed < 10
    assert "failed" in r.stdout + r.stderr
    assert "llm_engine.sh llama.cpp fast" in r.stdout + r.stderr


def test_restart_failure_exits_1(env):
    tmp_path, _ = env
    responses(tmp_path, '200 {"loaded":true}')
    r = run(env, "strata", "max", STUB_SYSTEMCTL_RC="1")
    assert r.returncode == 1
    assert "llm_engine.sh llama.cpp fast" in r.stdout + r.stderr


def test_same_config_still_restarts(env):
    tmp_path, _ = env
    responses(tmp_path, '200 {"status":"ok"}')
    r = run(env, "llama.cpp", "fast")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "already configured; restarting" in r.stdout
    assert "--user restart llm" in log(tmp_path, "systemctl")


def test_unit_reinstalled_when_different(env):
    tmp_path, _ = env
    (tmp_path / "units" / "llm.service").write_text("[Service]\nExecStart=/old/serve.sh\n")
    responses(tmp_path, '200 {"loaded":true}')
    r = run(env, "strata", "max")
    assert r.returncode == 0, r.stdout + r.stderr
    installed = (tmp_path / "units" / "llm.service").read_text()
    assert f"ExecStart={ROOT}/scripts/serve_llm.sh" in installed
    assert "@ROOT@" not in installed
    calls = log(tmp_path, "systemctl").splitlines()
    assert calls.index("--user daemon-reload") < calls.index("--user restart llm")


def test_unit_installed_when_missing(env):
    tmp_path, _ = env
    (tmp_path / "units" / "llm.service").unlink()
    responses(tmp_path, '200 {"loaded":true}')
    r = run(env, "strata", "max")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "units" / "llm.service").exists()
    assert "--user daemon-reload" in log(tmp_path, "systemctl")


def test_status_no_args(env):
    tmp_path, _ = env
    (tmp_path / "config" / "llm.env").write_text("ENGINE=strata\nPRESET=max\n")
    responses(tmp_path, '200 {"status":"ok","loaded":false}')
    r = run(env)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "engine=strata preset=max active=active health=200 loaded=false"
    assert "restart" not in log(tmp_path, "systemctl")
    assert llm_env(tmp_path) == "ENGINE=strata\nPRESET=max\n"


def test_status_llama_down(env):
    tmp_path, _ = env
    responses(tmp_path, "000 -")
    r = run(env, STUB_ACTIVE="inactive")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "engine=llama.cpp preset=fast active=inactive health=000 loaded=n/a"


def test_status_strata_default_preset_resolved(env):
    tmp_path, _ = env
    (tmp_path / "config" / "llm.env").write_text("ENGINE=strata\n")
    responses(tmp_path, '200 {"loaded":true}')
    r = run(env)
    assert r.stdout.strip() == "engine=strata preset=max active=active health=200 loaded=true"


def test_strata_without_python_exits_2(env):
    tmp_path, _ = env
    r = run(env, "strata", "max", LLM_PYTHON=str(tmp_path / "no-python"))
    assert r.returncode == 2
    assert "python not found" in r.stderr
    assert llm_env(tmp_path) == LLM_ENV
    assert log(tmp_path, "systemctl") == ""


def test_unit_install_failure_leaves_config(env):
    tmp_path, _ = env
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    responses(tmp_path, '200 {"loaded":true}')
    r = run(env, "strata", "max", UNIT_DIR=str(blocker / "units"))
    assert r.returncode == 1
    assert "llm_engine.sh llama.cpp fast" in r.stderr
    assert llm_env(tmp_path) == LLM_ENV and local_env(tmp_path) is None
    assert "restart" not in log(tmp_path, "systemctl")
    assert no_temp_left(tmp_path)


def test_unit_render_root_with_special_chars(env, tmp_path):
    # A copy of the repo bits under a ROOT containing sed-special characters.
    root = tmp_path / "a&b|c\\d"
    (root / "scripts").mkdir(parents=True)
    (root / "systemd").mkdir()
    for name in ("llm_engine.sh", "serve_llm.sh", "lib_llm.sh", "install_service.sh"):
        shutil.copy2(ROOT / "scripts" / name, root / "scripts" / name)
    shutil.copy2(ROOT / "systemd" / "llm.service", root / "systemd" / "llm.service")
    (tmp_path / "units" / "llm.service").unlink()
    responses(tmp_path, '200 {"loaded":true}')
    e = dict(env[1])
    e["LLM_PYTHON"] = sys.executable
    r = subprocess.run([str(root / "scripts" / "llm_engine.sh"), "strata", "max"], env=e,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    expected = (ROOT / "systemd" / "llm.service").read_text().replace("@ROOT@", str(root))
    assert (tmp_path / "units" / "llm.service").read_text() == expected



# --- config/llm.local.env: the git-ignored override llm_engine.sh writes ---------------------

def test_status_shows_local_override(env):
    tmp_path, _ = env
    (tmp_path / "config" / "llm.env").write_text("ENGINE=strata\nPRESET=max\n")
    (tmp_path / "config" / "llm.local.env").write_text("ENGINE=llama.cpp\nPRESET=long\n")
    responses(tmp_path, '200 {"status":"ok"}')
    r = run(env)
    assert r.stdout.strip().startswith("engine=llama.cpp preset=long ")


def test_already_configured_uses_effective_config(env):
    tmp_path, _ = env
    (tmp_path / "config" / "llm.env").write_text("ENGINE=llama.cpp\nPRESET=fast\n")
    (tmp_path / "config" / "llm.local.env").write_text("ENGINE=strata\nPRESET=max\n")
    responses(tmp_path, '200 {"loaded":true}')
    r = run(env, "strata", "max")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "already configured" in r.stdout
    r = run(env, "llama.cpp", "fast")  # same as the tracked default, but not the effective config
    assert r.returncode == 0, r.stdout + r.stderr
    assert "already configured" not in r.stdout
    assert local_env(tmp_path) == "ENGINE=llama.cpp\nPRESET=fast\n"
    assert llm_env(tmp_path) == "ENGINE=llama.cpp\nPRESET=fast\n"


def test_switch_replaces_local_file_with_two_lines(env):
    tmp_path, _ = env
    (tmp_path / "config" / "llm.local.env").write_text("# old\nENGINE=strata\nPRESET=max\nX=1\n")
    responses(tmp_path, '200 {"status":"ok"}')
    r = run(env, "llama.cpp", "long")
    assert r.returncode == 0, r.stdout + r.stderr
    assert local_env(tmp_path) == "ENGINE=llama.cpp\nPRESET=long\n"
    assert llm_env(tmp_path) == LLM_ENV


def test_bad_switch_leaves_existing_local_file(env):
    tmp_path, _ = env
    (tmp_path / "config" / "llm.local.env").write_text("ENGINE=strata\nPRESET=max\n")
    r = run(env, "llama.cpp", "huge")
    assert r.returncode == 2
    assert local_env(tmp_path) == "ENGINE=strata\nPRESET=max\n"
    assert no_temp_left(tmp_path)
