"""setup_ollama.sh: pinned user-space install and merged GGUF. Stubs only, no network."""
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SH = ROOT / "scripts" / "setup_ollama.sh"
pytestmark = pytest.mark.skipif(sys.platform == "darwin", reason="bash 5 / Linux only")


@pytest.fixture
def env(tmp_path):
    if shutil.which("zstd") is None:
        pytest.skip("zstd not installed")
    src = tmp_path / "src"
    (src / "bin").mkdir(parents=True)
    ollama = src / "bin" / "ollama"
    ollama.write_text("#!/bin/sh\necho 'ollama version is 0.0.fake'\n")
    ollama.chmod(0o755)
    tar = tmp_path / "ollama-linux-amd64.tar"
    with tarfile.open(tar, "w") as t:
        t.add(src / "bin", arcname="bin")
    archive = tmp_path / "ollama-linux-amd64.tar.zst"
    subprocess.run(["zstd", "-q", "-f", str(tar), "-o", str(archive)], check=True)
    sha = hashlib.sha256(archive.read_bytes()).hexdigest()
    parts = tmp_path / "parts"
    parts.mkdir()
    (parts / "M-00001-of-00002.gguf").write_bytes(b"a" * 1000)
    (parts / "M-00002-of-00002.gguf").write_bytes(b"b" * 500)
    split_log = tmp_path / "split.log"
    split = tmp_path / "gguf-split"
    split.write_text(f'#!/bin/sh\necho "$*" >> "{split_log}"\n'
                     f'for last; do :; done\nhead -c 1495 /dev/zero > "$last"\n')
    split.chmod(0o755)
    curl_log = tmp_path / "curl.log"
    curl = tmp_path / "curl"
    curl.write_text(f'#!/bin/sh\necho "$*" >> "{curl_log}"\n'
                    f'while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; shift; done\n'
                    f'cp "{archive}" "$out"\n')
    curl.chmod(0o755)
    cfg = tmp_path / "ollama.env"

    def write_cfg(sha_value=sha):
        cfg.write_text(f"OLLAMA_VERSION=0.0.fake\nOLLAMA_ARCHIVE={archive.name}\n"
                       f"OLLAMA_SHA256={sha_value}\nOLLAMA_DIR={tmp_path}/ollama-<ver>\n"
                       f"OLLAMA_MODEL_FILE={tmp_path}/out/merged.gguf\n")
    write_cfg()
    e = {**os.environ, "OLLAMA_ENV_FILE": str(cfg), "CURL": str(curl), "GGUF_SPLIT": str(split),
         "MODEL_PARTS_DIR": str(parts), "OLLAMA_URL": "http://invalid.example/o.tar.zst"}
    return dict(env=e, tmp=tmp_path, split_log=split_log, curl_log=curl_log, write_cfg=write_cfg)


def run(e):
    return subprocess.run(["bash", str(SH)], env=e["env"], capture_output=True, text=True)


def test_install_and_merge(env):
    r = run(env)
    assert r.returncode == 0, r.stderr
    t = env["tmp"]
    assert (t / "ollama-0.0.fake" / "bin" / "ollama").is_file()
    assert "0.0.fake" in r.stdout
    log = env["split_log"].read_text()
    assert "--merge" in log and str(t / "parts" / "M-00001-of-00002.gguf") in log
    merged = t / "out" / "merged.gguf"
    assert merged.stat().st_size == 1495
    assert not list((t / "out").glob("*.partial"))


def test_second_run_is_noop(env):
    assert run(env).returncode == 0
    n_curl = len(env["curl_log"].read_text().splitlines())
    n_split = len(env["split_log"].read_text().splitlines())
    r = run(env)
    assert r.returncode == 0, r.stderr
    assert len(env["curl_log"].read_text().splitlines()) == n_curl
    assert len(env["split_log"].read_text().splitlines()) == n_split


def test_checksum_mismatch_exits_2_and_unpacks_nothing(env):
    env["write_cfg"]("0" * 64)
    r = run(env)
    assert r.returncode == 2
    assert not (env["tmp"] / "ollama-0.0.fake").exists()


def test_truncated_merged_file_is_rebuilt(env):
    out = env["tmp"] / "out"
    out.mkdir()
    (out / "merged.gguf").write_bytes(b"x" * 10)
    assert run(env).returncode == 0
    assert (out / "merged.gguf").stat().st_size == 1495


def test_no_sudo():
    import re
    assert not re.search(r"\bsudo\b", SH.read_text().replace("No sudo", ""))


def test_refuses_nonempty_dir_without_binary(env):
    d = env["tmp"] / "ollama-0.0.fake"
    d.mkdir()
    (d / "precious.txt").write_text("keep")
    r = run(env)
    assert r.returncode == 2
    assert (d / "precious.txt").read_text() == "keep"
    assert not (d / "bin").exists()
