"""What LocalServer starts: an engine's command, environment, and ready check."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

import common
from router import strata
from router.local_server import EngineError, LocalServerError
from router.presets import build_args, check_files, load_preset

if TYPE_CHECKING:
    from router.config import RouterConfig

__all__ = ["Engine", "EngineError", "LocalServerError", "make_engines"]


@dataclass(frozen=True)
class Engine:
    name: str                                   # "strata" | "llama.cpp"
    cmd: Callable[[], list[str]]                # may raise EngineError (counts) or other errors (don't)
    env: Callable[[], dict[str, str]] = dict    # read per start
    ready_timeout_s: float = 180.0
    is_ready: Callable[[str], bool] = common.is_healthy   # blocking; base_url -> ready


def make_engines(cfg: RouterConfig) -> tuple[Engine, Engine | None]:
    """(primary, fallback) for cfg.local_engine; the fallback is llama.cpp behind Strata."""
    def llama_cmd() -> list[str]:
        return [str(cfg.llama_server), *build_args(
            check_files(load_preset(cfg.presets_file, cfg.local_preset), cfg),
            cfg.local_port, cfg.key_file)]

    def strata_cmd() -> list[str]:
        problem = strata.profile_problem(cfg)
        if problem:
            raise EngineError(problem)
        ctx = load_preset(cfg.presets_file, cfg.local_preset).ctx
        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        try:
            run = strata.write_run_profile(cfg.strata_profile, ctx,
                                           cfg.log_dir / "strata-run.json")
        except strata.ProfileError as e:  # a broken profile is Strata's failure: it counts
            raise EngineError(str(e)) from e
        return strata.build_cmd(cfg.strata_bin, run, cfg.local_port)

    llama = Engine("llama.cpp", llama_cmd, ready_timeout_s=cfg.local_ready_timeout_s)
    if cfg.local_engine != "strata":
        return llama, None
    return Engine("strata", strata_cmd, env=lambda: strata.strata_env(cfg.key_file),
                  ready_timeout_s=cfg.strata_ready_timeout_s, is_ready=strata.is_loaded), llama
