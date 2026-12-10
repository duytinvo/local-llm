import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from router import strata
from router.engines import EngineError
from router.local_server import LocalServerError
from router.strata import (
    ProfileError, find_launch_config, generate_profile, installed_version,
    profile_problem, scrub_launch_keys,
)

SECRET = "sk-test-SECRET-123"


def _launch(tmp_path, name, model_dir, mtime=None, missing=False, key=SECRET):
    gguf = tmp_path / "model" / "trunk40.gguf"
    gguf.parent.mkdir(exist_ok=True)
    if not missing:
        gguf.write_text("x")
    mm = tmp_path / "model" / "mmproj.gguf"
    mm.write_text("x")
    tok = tmp_path / "tok.json"
    tok.write_text("{}")
    cfg = {
        "exe": "component:strata-q4-lite",
        "args": ["--model", str(gguf), "--mmproj", str(mm), "--max-context", "131072",
                 "--draft-costs-key", "auto"],
        "cwd": str(tmp_path), "tokenizer": str(tok), "port": 8090, "host": "0.0.0.0",
        "api_key": key, "own_gguf_dir": str(model_dir),
    }
    p = tmp_path / "state" / name
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(cfg))
    p.chmod(0o644)
    if mtime:
        os.utime(p, (mtime, mtime))
    return p


@pytest.fixture
def model_dir(tmp_path):
    d = tmp_path / "model"
    d.mkdir()
    return d


@pytest.fixture
def launch_cfg(tmp_path, model_dir):
    return _launch(tmp_path, "a.json", model_dir)


@pytest.fixture
def launch_cfg_missing_file(tmp_path, model_dir):
    return _launch(tmp_path, "a.json", model_dir, missing=True)


@pytest.fixture
def state_dir(tmp_path, model_dir, launch_cfg):
    return launch_cfg.parent


@pytest.fixture
def fake_install(tmp_path):
    root = tmp_path / "inst"
    (root / "terminal/0.1.77/bin").mkdir(parents=True)
    (root / "terminal/0.1.77/bin/strata").write_text("#!/bin/sh\n")
    (root / "terminal/current").symlink_to("0.1.77")
    (root / "bin").mkdir()
    (root / "bin/strata").symlink_to(root / "terminal/current/bin/strata")
    return root


def test_generate_strips_key_port_forces_host(launch_cfg, tmp_path):
    out = tmp_path / "strata.mac.json"
    d = generate_profile(launch_cfg, out, "0.1.77")
    text = out.read_text()
    assert "api_key" not in d and "port" not in d and SECRET not in text
    assert "--draft-costs-key" in d["args"]
    assert d["host"] == "127.0.0.1" and d["strata_version"] == "0.1.77"
    assert out.stat().st_mode & 0o777 == 0o600
    assert json.loads(text) == d


def test_generate_missing_path_is_error(launch_cfg_missing_file, tmp_path):
    with pytest.raises(ProfileError, match="trunk40.gguf"):
        generate_profile(launch_cfg_missing_file, tmp_path / "p.json", "0.1.77")


def test_find_launch_config_picks_newest_for_model_dir(tmp_path, model_dir):
    _launch(tmp_path, "old.json", model_dir, mtime=1000)
    new = _launch(tmp_path, "new.json", model_dir, mtime=3000)
    _launch(tmp_path, "other.json", tmp_path / "elsewhere", mtime=5000)
    _launch(tmp_path, "new.choices.json", model_dir, mtime=9000)
    assert find_launch_config(tmp_path / "state", model_dir) == new


def test_find_launch_config_none_is_error(tmp_path, model_dir):
    _launch(tmp_path, "other.json", tmp_path / "elsewhere")
    with pytest.raises(ProfileError):
        find_launch_config(tmp_path / "state", model_dir)


def test_installed_version_follows_symlinks(fake_install):
    assert installed_version(fake_install / "bin/strata") == "0.1.77"
    assert installed_version(Path("/nonexistent/strata")) is None


def test_installed_version_short_or_unversioned_path_is_none(tmp_path):
    real = tmp_path / "bin"
    real.mkdir()
    (real / "strata").write_text("x")
    link = tmp_path / "link"
    link.symlink_to(real / "strata")
    assert installed_version(link) is None
    assert installed_version(real / "strata") is None
    assert installed_version(Path("/bin/strata")) is None
    assert installed_version(Path("/strata")) is None


def test_profile_problem_cases(tmp_path, fake_install, launch_cfg):
    binp = fake_install / "bin/strata"
    prof = tmp_path / "strata.mac.json"
    cfg = SimpleNamespace(strata_bin=binp, strata_profile=prof)

    missing_bin = SimpleNamespace(strata_bin=tmp_path / "nope", strata_profile=prof)
    assert profile_problem(missing_bin) == f"strata not found: {tmp_path / 'nope'}"
    assert profile_problem(cfg) == (
        f"Strata profile not found: {prof} (run scripts/setup_mac.sh)")

    generate_profile(launch_cfg, prof, "0.1.77")
    assert profile_problem(cfg) is None

    d = json.loads(prof.read_text())
    d["strata_version"] = "0.1.70"
    prof.write_text(json.dumps(d))
    assert profile_problem(cfg) == (
        "Strata profile is for 0.1.70, installed is 0.1.77 (run scripts/setup_mac.sh)")

    d["strata_version"] = "0.1.77"
    prof.write_text(json.dumps(d))
    (tmp_path / "model/trunk40.gguf").unlink()
    assert "trunk40.gguf" in profile_problem(cfg)


def test_scrub_launch_keys(state_dir, model_dir, tmp_path):
    _launch(tmp_path, "empty.json", model_dir, key="")
    changed = scrub_launch_keys(state_dir)
    assert changed and all(SECRET not in p.read_text() for p in state_dir.glob("*.json"))
    assert all(p.stat().st_mode & 0o777 == 0o644 for p in changed)
    assert [p.name for p in changed] == ["a.json"]
    assert scrub_launch_keys(state_dir) == []
    assert sorted(p.name for p in state_dir.iterdir()) == ["a.json", "empty.json"]


def test_cli_generate_and_scrub(launch_cfg, model_dir, tmp_path, fake_install):
    out = tmp_path / "out.json"
    root = Path(__file__).resolve().parent.parent
    env = {**os.environ, "STRATA_BIN": str(fake_install / "bin/strata")}
    r = subprocess.run(
        [sys.executable, "-m", "router.strata", "generate", "--state-dir", str(launch_cfg.parent),
         "--model-dir", str(model_dir), "--out", str(out)],
        cwd=root, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "0.1.77"
    assert SECRET not in out.read_text()
    r = subprocess.run([sys.executable, "-m", "router.strata", "scrub-keys", "--state-dir",
                        str(launch_cfg.parent)], cwd=root, capture_output=True, text=True)
    assert r.returncode == 0
    assert SECRET not in launch_cfg.read_text()


# ---- runtime helpers -------------------------------------------------------------


@pytest.fixture
def profile_file(tmp_path, launch_cfg):
    out = tmp_path / "strata.mac.json"
    cfg = generate_profile(launch_cfg, out, "0.1.77")
    cfg["extra_args"] = ["--max-context", "65536", "--foo", "1"]
    out.write_text(json.dumps(cfg))
    return out


def test_write_run_profile_sets_max_context(profile_file, tmp_path):
    dest = tmp_path / "run" / "strata.run.json"
    assert strata.write_run_profile(profile_file, 196608, dest) == dest
    run, src = json.loads(dest.read_text()), json.loads(profile_file.read_text())
    lists = [k for k, v in run.items() if isinstance(v, list) and "--max-context" in v]
    assert sorted(lists) == ["args", "extra_args"]
    for k in lists:
        assert run[k][run[k].index("--max-context") + 1] == "196608"
    assert run["extra_args"][2:] == ["--foo", "1"]
    assert {k: v for k, v in run.items() if k not in lists} == \
        {k: v for k, v in src.items() if k not in lists}
    assert dest.stat().st_mode & 0o777 == 0o600


def test_build_cmd_has_no_key_and_binds_localhost(tmp_path):
    cmd = strata.build_cmd(Path("/b/strata"), tmp_path / "run.json", 8081)
    assert cmd == ["/b/strata", "serve", "--profile", str(tmp_path / "run.json"),
                   "--host", "127.0.0.1", "--port", "8081"]
    assert not any(SECRET in c for c in cmd)


def test_strata_env_reads_key_and_missing_key_is_not_engine_error(tmp_path):
    key = tmp_path / "key"
    key.write_text(f"  {SECRET}\n")
    assert strata.strata_env(key) == {"STRATA_API_KEY": SECRET}
    with pytest.raises(LocalServerError, match=f"API key file not found: {tmp_path / 'nope'}") as ei:
        strata.strata_env(tmp_path / "nope")
    assert not isinstance(ei.value, EngineError)
    key.write_text("\n")
    with pytest.raises(LocalServerError, match="API key file is empty") as ei:
        strata.strata_env(key)
    assert not isinstance(ei.value, EngineError)


def test_is_loaded_false_when_nothing_listens():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert strata.is_loaded(f"http://127.0.0.1:{port}") is False


def test_is_loaded_false_on_truncated_health_body():
    # A server dying mid-response: Content-Length larger than the body, then close.
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b'{"loaded": tr')
            self.close_connection = True

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert strata.is_loaded(f"http://127.0.0.1:{srv.server_address[1]}") is False
    finally:
        srv.shutdown(); srv.server_close()


def _mmproj_fixture(tmp_path, monkeypatch, content=b"tiny mmproj"):
    import hashlib
    monkeypatch.setattr(strata, "MMPROJ_BF16",
                        ("mmproj-BF16.gguf", len(content), hashlib.sha256(content).hexdigest()))
    d = tmp_path / "model"
    d.mkdir()
    return d


def _no_download(monkeypatch):
    import huggingface_hub

    def boom(*a, **k):
        raise AssertionError("download attempted")
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", boom)
    monkeypatch.setattr(huggingface_hub, "snapshot_download", boom)


def test_fetch_mmproj_skips_good_file(tmp_path, monkeypatch):
    d = _mmproj_fixture(tmp_path, monkeypatch)
    (d / "mmproj-BF16.gguf").write_bytes(b"tiny mmproj")
    _no_download(monkeypatch)
    assert strata._main(["fetch-mmproj", str(d)]) == 0


def test_fetch_mmproj_rejects_bad_file(tmp_path, monkeypatch, capsys):
    d = _mmproj_fixture(tmp_path, monkeypatch)
    (d / "mmproj-BF16.gguf").write_bytes(b"wrong bytes")  # same size, wrong hash
    _no_download(monkeypatch)
    assert strata._main(["fetch-mmproj", str(d)]) == 1
    assert "SHA-256" in capsys.readouterr().err


def test_fetch_mmproj_downloads_then_verifies(tmp_path, monkeypatch):
    import huggingface_hub
    d = _mmproj_fixture(tmp_path, monkeypatch)
    calls = []

    def fake(repo_id, filename, local_dir):
        calls.append((repo_id, filename))
        (Path(local_dir) / filename).write_bytes(b"tiny mmproj")
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", fake)
    monkeypatch.delenv("HF_HUB_DISABLE_XET", raising=False)
    assert strata._main(["fetch-mmproj", str(d)]) == 0
    assert calls == [("unsloth/Qwen4-35B-A3B-GGUF", "mmproj-BF16.gguf")]
    assert os.environ["HF_HUB_DISABLE_XET"] == "1"


def test_fetch_mmproj_removes_bad_download(tmp_path, monkeypatch, capsys):
    import huggingface_hub
    d = _mmproj_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(huggingface_hub, "hf_hub_download",
                        lambda repo_id, filename, local_dir: (Path(local_dir) / filename).write_bytes(b"bad"))
    assert strata._main(["fetch-mmproj", str(d)]) == 1
    assert not (d / "mmproj-BF16.gguf").exists()


def test_fetch_mmproj_bad_existing_file_names_path(tmp_path, monkeypatch, capsys):
    d = _mmproj_fixture(tmp_path, monkeypatch)
    (d / "mmproj-BF16.gguf").write_bytes(b"x")
    _no_download(monkeypatch)
    assert strata._main(["fetch-mmproj", str(d)]) == 1
    assert f"rm '{d / 'mmproj-BF16.gguf'}'" in capsys.readouterr().err


def test_profile_problem_unreadable_or_unversioned_profile(tmp_path, fake_install):
    prof = tmp_path / "strata.mac.json"
    plain = tmp_path / "plainbin" / "strata"  # outside terminal/<v>/bin: version unknown
    plain.parent.mkdir()
    plain.write_text("#!/bin/sh\n")
    for binp in (plain, fake_install / "bin/strata"):
        cfg = SimpleNamespace(strata_bin=binp, strata_profile=prof)
        prof.write_text("{not json")
        assert profile_problem(cfg) == f"Strata profile is unreadable: {prof}"
        prof.write_text("[1, 2]")
        assert profile_problem(cfg) == f"Strata profile is unreadable: {prof}"
        prof.write_text(json.dumps({"args": ["--max-context", "1"]}))
        assert profile_problem(cfg) == (
            f"Strata profile has no strata_version: {prof} (run scripts/setup_mac.sh)")
    # Unknown installed version: only the comparison is skipped.
    prof.write_text(json.dumps({"strata_version": "0.1.70", "args": []}))
    assert profile_problem(SimpleNamespace(strata_bin=plain, strata_profile=prof)) is None


def test_write_run_profile_without_max_context_is_error(tmp_path):
    prof, dest = tmp_path / "p.json", tmp_path / "run.json"
    prof.write_text(json.dumps({"strata_version": "v", "args": ["--foo", "1"]}))
    with pytest.raises(ProfileError, match="--max-context"):
        strata.write_run_profile(prof, 4096, dest)
    assert not dest.exists()


def test_write_run_profile_drops_key_fields(tmp_path):
    prof, dest = tmp_path / "p.json", tmp_path / "run.json"
    prof.write_text(json.dumps({"strata_version": "v", "api_key": SECRET, "API_KEY_FILE": "x",
                                "args": ["--max-context", "1"]}))
    strata.write_run_profile(prof, 4096, dest)
    run = json.loads(dest.read_text())
    assert SECRET not in dest.read_text()
    assert run == {"strata_version": "v", "args": ["--max-context", "4096"]}
