"""What LocalServer starts: an engine's command, environment, and ready check."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import common
from router.local_server import EngineError, LocalServerError

__all__ = ["Engine", "EngineError", "LocalServerError"]


@dataclass(frozen=True)
class Engine:
    name: str                                   # "strata" | "llama.cpp"
    cmd: Callable[[], list[str]]                # may raise EngineError (counts) or other errors (don't)
    env: Callable[[], dict[str, str]] = dict    # read per start
    ready_timeout_s: float = 180.0
    is_ready: Callable[[str], bool] = common.is_healthy   # blocking; base_url -> ready
