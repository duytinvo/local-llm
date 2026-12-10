import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "serve_llm.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "darwin", reason="serve_llm.sh needs bash 5 (Linux only)"
)


LLAMA_PRESETS = "FAST_CTX=32768\nLONG_CTX=131072\n"


def run(tmp_path, llm_env, presets=None, extra_env=None):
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
        "PRESETS_FILE": str(tmp_path / "presets.env"),
    }
    (tmp_path / "presets.env").write_text(LLAMA_PRESETS)
    env.update(extra_env or {})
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


def _committed(path):
    """A file as committed at HEAD (not the working copy: llm_engine.sh rewrites config/llm.env)."""
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "show", f"HEAD:{path}"],
                           capture_output=True, text=True)
    except FileNotFoundError:
        pytest.skip("git not available")
    if r.returncode != 0:
        pytest.skip(f"{path} not readable from a git checkout")
    return r.stdout


def test_committed_llm_env_is_well_formed(tmp_path):
    """Whichever engine is committed, serve_llm.sh accepts it with the committed presets."""
    llm_env = _committed("config/llm.env")
    engines = [ln.split("=", 1)[1].strip() for ln in llm_env.splitlines()
               if ln.strip().startswith("ENGINE=")]
    assert engines and engines[-1] in {"strata", "llama.cpp"}
    env_file = tmp_path / "llm.env"
    env_file.write_text(llm_env)
    pfile = tmp_path / "strata.presets.env"
    pfile.write_text(_committed("config/strata.presets.env"))
    lfile = tmp_path / "presets.env"
    lfile.write_text(_committed("config/presets.env"))
    r = subprocess.run(
        [str(SCRIPT), "--dry-run"], capture_output=True, text=True,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "LLM_ENV_FILE": str(env_file),
             "STRATA_PRESETS_FILE": str(pfile), "PRESETS_FILE": str(lfile)})
    assert r.returncode == 0, r.stderr
    want = "serve_strata.sh" if engines[-1] == "strata" else "serve.sh"
    assert r.stdout.split()[0].endswith("/" + want)


def test_unknown_llama_preset_exits_2(tmp_path):
    r = run(tmp_path, "ENGINE=llama.cpp\nPRESET=huge\n")
    assert r.returncode == 2 and "huge" in r.stderr


def test_bad_preset_name_exits_2(tmp_path):
    r = run(tmp_path, "ENGINE=llama.cpp\nPRESET=a b;x\n")
    assert r.returncode == 2


@pytest.mark.parametrize("missing", ["STRATA_QUANT", "STRATA_SPEC", "STRATA_SPEC_MIN_P"])
def test_strata_missing_key_exits_2(tmp_path, missing):
    p = "".join(ln + "\n" for ln in PRESETS.replace("\r", "").splitlines()
                if not ln.startswith(missing + "="))
    r = run(tmp_path, "ENGINE=strata\nPRESET=max\n", p)
    assert r.returncode == 2 and missing in r.stderr


@pytest.mark.parametrize("old,new", [
    ("STRATA_MAX_CTX=196608", "STRATA_MAX_CTX=abc"),
    ("STRATA_MAX_CTX=196608", "STRATA_MAX_CTX=0"),
    ("STRATA_SPEC=3", "STRATA_SPEC=x"),
    ("STRATA_SPEC_MIN_P=0.35", "STRATA_SPEC_MIN_P=high"),
])
def test_strata_non_numeric_exits_2(tmp_path, old, new):
    r = run(tmp_path, "ENGINE=strata\nPRESET=max\n", PRESETS.replace(old, new))
    assert r.returncode == 2


def test_missing_llm_env_exits_2(tmp_path):
    r = run(tmp_path, "ENGINE=llama.cpp\n")
    (tmp_path / "llm.env").unlink()
    r = subprocess.run([str(SCRIPT), "--dry-run"], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "LLM_ENV_FILE": str(tmp_path / "llm.env")})
    assert r.returncode == 2


def test_unknown_option_and_extra_args_exit_2(tmp_path):
    (tmp_path / "llm.env").write_text("ENGINE=llama.cpp\nPRESET=fast\n")
    env = {"PATH": "/usr/bin:/bin", "LLM_ENV_FILE": str(tmp_path / "llm.env")}
    for args in (["--bogus"], ["--dry-run", "extra"]):
        r = subprocess.run([str(SCRIPT), *args], capture_output=True, text=True, env=env)
        assert r.returncode == 2, args


def test_non_dry_run_execs_engine_script(tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    out = tmp_path / "out"
    stub = stubs / "serve.sh"
    stub.write_text(f'#!/bin/sh\necho "$$ $@" > {out}\n')
    stub.chmod(0o755)
    (tmp_path / "llm.env").write_text("ENGINE=llama.cpp\nPRESET=fast\n")
    (tmp_path / "presets.env").write_text(LLAMA_PRESETS)
    p = subprocess.Popen(
        [str(SCRIPT)], stdout=subprocess.PIPE,
        env={"PATH": "/usr/bin:/bin", "LLM_ENV_FILE": str(tmp_path / "llm.env"),
             "PRESETS_FILE": str(tmp_path / "presets.env"),
             "SERVE_SCRIPTS_DIR": str(stubs)})
    assert p.wait(timeout=10) == 0
    pid, arg = out.read_text().split()
    assert int(pid) == p.pid and arg == "fast"



# --- config/llm.local.env overrides config/llm.env per key ----------------------------------

def run_local(tmp_path, tracked, local, presets=PRESETS):
    """serve_llm.sh --dry-run with a tracked llm.env (None: missing) and a local override."""
    env_file = tmp_path / "llm.env"
    if tracked is None:
        env_file.unlink(missing_ok=True)
    else:
        env_file.write_text(tracked)
    local_file = tmp_path / "override.env"
    local_file.unlink(missing_ok=True)
    if local is not None:
        local_file.write_text(local)
    (tmp_path / "strata.presets.env").write_text(presets)
    (tmp_path / "presets.env").write_text(LLAMA_PRESETS)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "LLM_ENV_FILE": str(env_file),
           "LLM_LOCAL_ENV_FILE": str(local_file),
           "STRATA_PRESETS_FILE": str(tmp_path / "strata.presets.env"),
           "PRESETS_FILE": str(tmp_path / "presets.env")}
    return subprocess.run([str(SCRIPT), "--dry-run"], env=env, capture_output=True, text=True)


def test_local_overrides_tracked(tmp_path):
    r = run_local(tmp_path, "ENGINE=strata\nPRESET=max\n", "ENGINE=llama.cpp\nPRESET=long\n")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"{ROOT}/scripts/serve.sh long"


def test_local_overrides_per_key(tmp_path):
    r = run_local(tmp_path, "ENGINE=strata\nPRESET=max\n", "PRESET=long\n")
    assert r.returncode == 0, r.stderr
    assert "serve_strata.sh" in r.stdout and "--ctx 131072" in r.stdout


def test_missing_local_file_is_no_override(tmp_path):
    r = run_local(tmp_path, "ENGINE=strata\nPRESET=max\n", None)
    assert r.returncode == 0, r.stderr
    assert "--ctx 196608" in r.stdout


def test_local_default_is_beside_llm_env(tmp_path):
    (tmp_path / "llm.local.env").write_text("ENGINE=llama.cpp\nPRESET=fast\n")
    r = run(tmp_path, "ENGINE=strata\nPRESET=max\n", PRESETS)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"{ROOT}/scripts/serve.sh fast"


def test_missing_tracked_needs_both_keys_locally(tmp_path):
    r = run_local(tmp_path, None, "ENGINE=llama.cpp\nPRESET=fast\n")
    assert r.returncode == 0, r.stderr
    r = run_local(tmp_path, None, "ENGINE=llama.cpp\n")
    assert r.returncode == 2 and "llm env file not found" in r.stderr
    r = run_local(tmp_path, None, None)
    assert r.returncode == 2
