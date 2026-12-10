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


def test_plist_path_uses_home_at_call_time(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert router_service.plist_path() == tmp_path / "Library/LaunchAgents/com.local-llm.router.plist"
