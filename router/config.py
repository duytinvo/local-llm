"""Router configuration: environ > router.local.env > router.env > defaults."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from common import KEY_PATH, ROOT, parse_env


ENGINES = ("strata", "llama.cpp")


@dataclass(frozen=True)
class RouterConfig:
    router_port: int
    remote_url: str
    local_port: int
    local_preset: str
    idle_timeout_s: float
    health_interval_s: float
    health_fails_down: int
    local_ready_timeout_s: float
    key_file: Path
    presets_file: Path
    llama_server: Path
    log_dir: Path
    # Successful probes in a row before the remote is trusted enough to stop the local
    # server (routing switches back at the first).
    health_up_confirm: int = 3
    # How long stopping the local server waits for its running requests.
    local_drain_timeout_s: float = 600.0
    # Which engine serves locally; "llama.cpp" is also the fallback when Strata fails.
    local_engine: str = "strata"
    strata_bin: Path = Path.home() / ".local/bin/strata"
    strata_profile: Path = ROOT / "config/strata.mac.json"
    strata_ready_timeout_s: float = 300.0


def _read(path: Path) -> dict[str, str]:
    p = Path(path)
    return parse_env(p.read_text()) if p.is_file() else {}


def _num(env: Mapping[str, str], key: str, default: str, cast):
    raw = env.get(key, default).strip()
    try:
        return cast(raw)
    except ValueError:
        raise ValueError(f"{key}={raw!r} is not a valid {cast.__name__}") from None


def normalise_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if url.endswith("/v1"):
        url = url[:-3]
    return url.rstrip("/")


def load_config(
    env_file: Path = ROOT / "config/router.env",
    local_file: Path = ROOT / "config/router.local.env",
    environ: Mapping[str, str] = os.environ,
) -> RouterConfig:
    keys = ("ROUTER_PORT", "REMOTE_URL", "LOCAL_PORT", "LOCAL_PRESET", "IDLE_TIMEOUT_S",
            "HEALTH_INTERVAL_S", "HEALTH_FAILS_DOWN", "LOCAL_READY_TIMEOUT_S",
            "HEALTH_UP_CONFIRM", "LOCAL_DRAIN_TIMEOUT_S", "LLAMA_SERVER", "LLM_KEY_FILE", "PRESETS_FILE", "LOG_DIR",
            "LOCAL_ENGINE", "STRATA_BIN", "STRATA_PROFILE", "STRATA_READY_TIMEOUT_S")
    env = {**_read(env_file), **_read(local_file)}
    env.update({k: environ[k] for k in keys if k in environ})
    engine = env.get("LOCAL_ENGINE", "strata").strip() or "strata"
    if engine not in ENGINES:
        raise ValueError(f"LOCAL_ENGINE={engine!r} is not one of strata, llama.cpp")
    return RouterConfig(
        router_port=_num(env, "ROUTER_PORT", "8080", int),
        remote_url=normalise_url(env.get("REMOTE_URL", "")),
        local_port=_num(env, "LOCAL_PORT", "8081", int),
        local_preset=env.get("LOCAL_PRESET", "max").strip() or "max",
        idle_timeout_s=_num(env, "IDLE_TIMEOUT_S", "600", float),
        health_interval_s=_num(env, "HEALTH_INTERVAL_S", "5", float),
        health_fails_down=_num(env, "HEALTH_FAILS_DOWN", "2", int),
        local_ready_timeout_s=_num(env, "LOCAL_READY_TIMEOUT_S", "180", float),
        key_file=Path(env["LLM_KEY_FILE"]) if env.get("LLM_KEY_FILE") else KEY_PATH,
        presets_file=Path(env["PRESETS_FILE"]) if env.get("PRESETS_FILE") else ROOT / "config/presets.mac.env",
        llama_server=Path(env["LLAMA_SERVER"]) if env.get("LLAMA_SERVER")
        else ROOT / "llama.cpp/build/bin/llama-server",
        log_dir=Path(env["LOG_DIR"]) if env.get("LOG_DIR") else ROOT / "logs",
        health_up_confirm=_num(env, "HEALTH_UP_CONFIRM", "3", int),
        local_drain_timeout_s=_num(env, "LOCAL_DRAIN_TIMEOUT_S", "600", float),
        local_engine=engine,
        strata_bin=Path(env["STRATA_BIN"]) if env.get("STRATA_BIN") else Path.home() / ".local/bin/strata",
        strata_profile=Path(env["STRATA_PROFILE"]) if env.get("STRATA_PROFILE")
        else ROOT / "config/strata.mac.json",
        strata_ready_timeout_s=_num(env, "STRATA_READY_TIMEOUT_S", "300", float),
    )
