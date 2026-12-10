import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "serve_llm.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "darwin", reason="serve_llm.sh needs bash 5 (Linux only)"
)


def run(tmp_path, llm_env, presets=None):
    env_file = tmp_path / "llm.env"
    env_file.write_text(llm_env)
    pfile = tmp_path / "strata.presets.env"
    if presets is not None:
        pfile.write_text(presets)
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "LLM_ENV_FILE": str(env_file),
        "STRATA_PRESETS_FILE": str(pfile),
    }
    return subprocess.run(
        [str(SCRIPT), "--dry-run"], env=env, capture_output=True, text=True
    )


PRESETS = (
    "# generated\r\n"
    "STRATA_QUANT=UD-IQ4_XS\n"
    "STRATA_SPEC=3\n"
    "STRATA_SPEC_MIN_P=0.35\n"
    "STRATA_DEFAULT_PRESET=max\n"
    "STRATA_MAX_CTX=196608\n"
    "STRATA_LONG_CTX=131072\n"
)


def test_dry_run_llama(tmp_path):
    r = run(tmp_path, "# c\nENGINE=llama.cpp\nPRESET=fast\n")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"{ROOT}/scripts/serve.sh fast"


def test_dry_run_strata(tmp_path):
    r = run(tmp_path, "ENGINE=strata\nPRESET=max\n", PRESETS)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == (
        f"{ROOT}/scripts/serve_strata.sh UD-IQ4_XS --ctx 196608 --spec 3 "
        "--spec-min-p 0.35 --service"
    )


def test_strata_preset_defaults_to_presets_file_default(tmp_path):
    r = run(tmp_path, "ENGINE=strata\n", PRESETS)
    assert r.returncode == 0, r.stderr
    assert "--ctx 196608" in r.stdout


def test_strata_second_preset(tmp_path):
    r = run(tmp_path, "ENGINE=strata\nPRESET=long\n", PRESETS)
    assert "--ctx 131072" in r.stdout


def test_unknown_engine_exits_2(tmp_path):
    r = run(tmp_path, "ENGINE=bogus\nPRESET=fast\n")
    assert r.returncode == 2
    assert "bogus" in r.stderr


def test_strata_missing_presets_file_exits_2(tmp_path):
    r = run(tmp_path, "ENGINE=strata\nPRESET=max\n")
    assert r.returncode == 2


def test_strata_missing_preset_exits_2(tmp_path):
    r = run(tmp_path, "ENGINE=strata\nPRESET=huge\n", PRESETS)
    assert r.returncode == 2
    assert "STRATA_HUGE_CTX" in r.stderr


def test_unit_file_values():
    unit = (ROOT / "systemd" / "llm.service").read_text()
    lines = [ln.strip() for ln in unit.splitlines()]
    exec_start = [ln for ln in lines if ln.startswith("ExecStart=")]
    assert len(exec_start) == 1 and exec_start[0].endswith("serve_llm.sh")
    for want in ("KillMode=mixed", "RestartPreventExitStatus=2", "TimeoutStartSec=600",
                 "TimeoutStopSec=90", "Restart=always", "RestartSec=5",
                 "SuccessExitStatus=143"):
        assert want in lines


def test_committed_llm_env_is_current_behaviour():
    text = (ROOT / "config" / "llm.env").read_text().splitlines()
    assert "ENGINE=llama.cpp" in text and "PRESET=fast" in text
