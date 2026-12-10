import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "scripts" / "check_flags.sh"

ALL_FLAGS = [
    "--override-tensor", "--load-mode", "--lazy-mode", "--n-cpu-moe", "--spec-type", "draft-mtp",
    "--spec-draft-n-max", "--flash-attn", "--jinja", "--mmproj", "--api-key-file",
    "--metrics", "--parallel", "--kv-unified", "--kv-unified-per-slot", "--moe-cache-mib", "--reasoning",
]


def fake_server(tmp_path, flags):
    p = tmp_path / "llama-server"
    help_text = "\n".join(f"  {f}  some description" for f in flags)
    p.write_text(f"#!/usr/bin/env bash\ncat <<'EOF'\n{help_text}\nEOF\n")
    p.chmod(0o755)
    return p


def run(binary):
    env = {**os.environ, "LLAMA_SERVER": str(binary)}
    return subprocess.run([str(CHECK)], capture_output=True, text=True, env=env)


def test_all_present_passes(tmp_path):
    r = run(fake_server(tmp_path, ALL_FLAGS))
    assert r.returncode == 0, r.stdout
    assert "MISSING" not in r.stdout


def test_required_missing_fails(tmp_path):
    r = run(fake_server(tmp_path, [f for f in ALL_FLAGS if f != "--lazy-mode"]))
    assert r.returncode == 1
    assert "MISSING   --lazy-mode" in r.stdout


def test_optional_absent_still_passes(tmp_path):
    flags = [f for f in ALL_FLAGS if f not in ("--moe-cache-mib", "--reasoning")]
    r = run(fake_server(tmp_path, flags))
    assert r.returncode == 0
    assert "absent    --moe-cache-mib" in r.stdout
