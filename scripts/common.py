"""Shared helpers for the local-llm scripts."""
from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
KEY_PATH = Path(os.environ.get("LLM_KEY_FILE", str(Path.home() / ".config/local-llm/key")))
PORT = int(os.environ.get("LLM_PORT", "8080"))
BASE_URL = f"http://127.0.0.1:{PORT}"
CLIENT_ENV = ROOT / "config" / "client.env"

# ~15 tokens per sentence for Qwen-style tokenizers.
_FILLER = "The quick brown fox jumps over the lazy dog near the quiet river bank. "
_FILLER_TOKENS = 15


def read_key(path: Path = KEY_PATH) -> str:
    return Path(path).read_text().strip()


def parse_env(text: str) -> dict[str, str]:
    return dict(re.findall(r"^([A-Z0-9_]+)=(.*)$", text, re.MULTILINE))


def client_env_path(config_dir: Path = ROOT / "config", host: str | None = None) -> Path:
    """Per-machine client env file: config/client.<short hostname>.env."""
    short = (host or socket.gethostname()).split(".")[0]
    return Path(config_dir) / f"client.{short}.env"


def thinking_off_body(path: Path | None = None) -> dict:
    """Extra request-body fields that disable thinking (written by detect_thinking.py).

    With no path: this machine's client env if present, else the shared CLIENT_ENV.
    """
    if path is None:
        path = client_env_path()
        if not path.exists():
            path = CLIENT_ENV
    path = Path(path)
    if not path.exists():
        return {}
    value = parse_env(path.read_text()).get("THINKING_OFF_JSON", "")
    return json.loads(value) if value else {}


def is_healthy(base_url: str = BASE_URL) -> bool:
    """True only when the server reports ready (/health returns 200)."""
    try:
        with urllib.request.urlopen(f"{base_url}/health", timeout=2) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError):
        return False


def wait_ready(
    base_url: str = BASE_URL,
    timeout: float = 300.0,
    alive: Callable[[], bool] = lambda: True,
) -> bool:
    """Poll /health until ready. False on timeout or if alive() turns False."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not alive():
            return False
        if is_healthy(base_url):
            return True
        time.sleep(min(1.0, max(0.0, deadline - time.monotonic())))
    return False


def post_json(path: str, body: dict, timeout: float = 600, base_url: str = BASE_URL) -> dict:
    req = urllib.request.Request(
        f"{base_url}{path}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {read_key()}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def filler_text(approx_tokens: int) -> str:
    return _FILLER * max(1, approx_tokens // _FILLER_TOKENS)
