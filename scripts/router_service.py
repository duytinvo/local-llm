#!/usr/bin/env python3
"""Manage the router's launchd agent: install | uninstall | status."""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import ROOT  # noqa: E402
from router.config import load_config  # noqa: E402

LABEL = "com.local-llm.router"


def plist_path() -> Path:
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def plist_bytes(root: Path, python: Path, log_dir: Path) -> bytes:
    log = str(Path(log_dir) / "router.log")
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [str(python), "-m", "router"],
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        # SIGTERM -> SIGKILL grace (default 20 s): the router needs up to
        # shutdown_timeout (5 s) + llama-server's stop grace (15 s) to exit cleanly.
        "ExitTimeOut": 40,
        "StandardOutPath": log,
        "StandardErrorPath": log,
    })


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _config():
    return load_config()


def _get(url: str, timeout: float = 2):
    return urllib.request.urlopen(url, timeout=timeout)


def install() -> int:
    cfg = _config()
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    plist = plist_path()
    plist.parent.mkdir(parents=True, exist_ok=True)
    plist.write_bytes(plist_bytes(ROOT, ROOT / ".venv/bin/python", cfg.log_dir))
    _launchctl("bootout", _domain(), str(plist))  # failure ignored: may not be loaded
    r = _launchctl("bootstrap", _domain(), str(plist))
    if r.returncode != 0:
        print(f"launchctl bootstrap failed: {r.stderr.strip()}", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{cfg.router_port}/health"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            with _get(url) as resp:
                if resp.status == 200:
                    print(f"router up on 127.0.0.1:{cfg.router_port}")
                    return 0
        except Exception:
            pass
        time.sleep(0.5)
    print(f"router did not answer {url} within 10 s; see {cfg.log_dir / 'router.log'}", file=sys.stderr)
    return 1


def uninstall() -> int:
    plist = plist_path()
    if not plist.exists():
        print("router agent is not installed")
        return 0
    _launchctl("bootout", _domain(), str(plist))
    plist.unlink()
    print("router agent removed")
    return 0


def status() -> int:
    r = _launchctl("print", f"{_domain()}/{LABEL}")
    if r.returncode != 0:
        print("launchd: not loaded")
    else:
        lines = [ln.strip() for ln in r.stdout.splitlines() if ln.strip().startswith(("state =", "pid ="))]
        print("launchd:", "; ".join(lines) or "loaded")
    try:
        port = _config().router_port
        with _get(f"http://127.0.0.1:{port}/router/status", timeout=3) as resp:
            print(json.dumps(json.load(resp), indent=2))
    except Exception as e:
        print(f"router not answering: {e}")
        return 1
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("install", "uninstall", "status"):
        sub.add_parser(name)
    args = ap.parse_args(argv)
    return {"install": install, "uninstall": uninstall, "status": status}[args.cmd]()


if __name__ == "__main__":
    sys.exit(main())
