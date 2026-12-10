#!/usr/bin/env python3
"""GPU wired-memory limit helper (macOS). Prints commands; never runs sudo."""
import os
import plistlib
import subprocess
import sys
from typing import Mapping, Optional

DAEMON_LABEL = "com.local-llm.gpu-wired-limit"
DEFAULT_TARGET_MB = 57344
PLIST_PATH = f"/Library/LaunchDaemons/{DAEMON_LABEL}.plist"


def target_mb(environ: Mapping[str, str] = os.environ) -> int:
    return int(environ.get("GPU_WIRED_LIMIT_MB") or DEFAULT_TARGET_MB)


def current_limit_mb() -> int:
    """Current iogpu.wired_limit_mb; 0 means the macOS default."""
    out = subprocess.run(["sysctl", "-n", "iogpu.wired_limit_mb"],
                         capture_output=True, text=True, check=True).stdout
    return int(out.strip())


def daemon_plist(mb: int) -> bytes:
    return plistlib.dumps({
        "Label": DAEMON_LABEL,
        "ProgramArguments": ["/usr/sbin/sysctl", f"iogpu.wired_limit_mb={mb}"],
        "RunAtLoad": True,
    })


def instructions(current: int, target: int) -> Optional[str]:
    if current >= target:
        return None
    shown = f"{current} MB" if current else "0 (macOS default, about 75% of RAM)"
    return (
        f"GPU wired-memory limit is {shown}; target is {target} MB.\n"
        "Run these yourself (setup never uses sudo):\n"
        f"  sudo sysctl iogpu.wired_limit_mb={target}\n"
        "To re-apply it at every boot, install a LaunchDaemon:\n"
        f"  .venv/bin/python scripts/gpu_limit.py plist | sudo tee {PLIST_PATH} >/dev/null\n"
        f"  sudo chown root:wheel {PLIST_PATH}\n"
        f"  sudo launchctl bootstrap system {PLIST_PATH}\n"
    )


def main(argv: list) -> int:
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "plist":
        sys.stdout.buffer.write(daemon_plist(target_mb()))
        return 0
    if cmd == "check":
        cur, tgt = current_limit_mb(), target_mb()
        text = instructions(cur, tgt)
        if text is None:
            print(f"GPU wired limit OK: {cur} MB (target {tgt} MB)")
            return 0
        print(text, end="")
        return 1
    print("usage: gpu_limit.py check|plist", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
