import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SERVE = ROOT / "scripts" / "serve.sh"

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
    for flag in ["--no-mmap", "--jinja", "--metrics", "--mmproj", "--api-key-file"]:
        assert flag in t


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
