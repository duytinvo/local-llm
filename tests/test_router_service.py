import plistlib
from pathlib import Path

import router_service


def test_plist(tmp_path):
    d = plistlib.loads(router_service.plist_bytes(tmp_path, tmp_path / ".venv/bin/python", tmp_path / "logs"))
    assert d["Label"] == "com.local-llm.router"
    assert d["ProgramArguments"] == [str(tmp_path / ".venv/bin/python"), "-m", "router"]
    assert d["WorkingDirectory"] == str(tmp_path) and d["KeepAlive"] == {"SuccessfulExit": False}
    assert d["StandardOutPath"] == str(tmp_path / "logs/router.log")
    assert d["StandardErrorPath"] == str(tmp_path / "logs/router.log")
    assert d["RunAtLoad"] is True
    # time for the router to stop llama-server before launchd SIGKILLs it
    assert d["ExitTimeOut"] == 40


def test_plist_path_uses_home_at_call_time(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert router_service.plist_path() == tmp_path / "Library/LaunchAgents/com.local-llm.router.plist"


def test_script_runs_outside_pytest_path(tmp_path):
    import os, subprocess, sys
    from common import ROOT
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    r = subprocess.run([sys.executable, str(ROOT / "scripts/router_service.py"), "--help"],
                       cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
