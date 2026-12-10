"""Entry point: python -m router (run by launchd; logs go to stderr -> logs/router.log)."""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import sys
from typing import AsyncIterator

from aiohttp import web

from router.app import SERVER_KWARGS, load_key, make_app
from router.config import RouterConfig, load_config
from router.health import RemoteHealth
from router.local_server import LocalServer
from router.presets import build_args, check_files, load_preset

log = logging.getLogger("router")
# How long aiohttp waits for running requests on shutdown; keep well under the
# launchd ExitTimeOut (scripts/router_service.py).
SHUTDOWN_TIMEOUT_S = 5


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m router",
        description="Route OpenAI-compatible requests to the remote 3090 or a local "
                    "llama-server (settings: config/router.env, config/router.local.env, "
                    "environment).")
    ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    try:
        cfg = load_config()
    except ValueError as e:
        # Unusable config. Exit 2 is not a "successful exit", so launchd's
        # KeepAlive{SuccessfulExit: false} relaunches the router about every 10 s
        # (throttled) until the config is fixed; the error repeats in logs/router.log.
        print(f"router: invalid configuration: {e}", file=sys.stderr)
        return 2
    # A missing key is not fatal (spec): /router/status shows it, /v1 gets 503, and the
    # file is re-read per request until it appears.
    key, problem = load_key(cfg.key_file)
    if problem:
        log.warning("%s; /v1 requests get 503 until it exists", problem)

    local = LocalServer(
        cmd_factory=lambda: [str(cfg.llama_server), *build_args(
            check_files(load_preset(cfg.presets_file, cfg.local_preset), cfg),
            cfg.local_port, cfg.key_file)],
        port=cfg.local_port,
        ready_timeout_s=cfg.local_ready_timeout_s,
        idle_timeout_s=cfg.idle_timeout_s,
        log_path=cfg.log_dir / "local-server.log",
        pid_path=cfg.log_dir / "local-server.pid",
        drain_timeout_s=cfg.local_drain_timeout_s,
    )
    # Stop the local server only once the remote has stayed up for a few probes, and
    # call a still-draining stop off if the remote goes down again (flapping). A stop
    # that waited out a local start is dropped if the remote is no longer up by then.
    health = RemoteHealth(
        cfg.remote_url, cfg.health_interval_s, cfg.health_fails_down,
        on_up=lambda: local.request_stop(still_wanted=lambda: health.state == "up"),
        up_confirm=cfg.health_up_confirm)
    health.add_down_listener(local.cancel_stop)
    if not cfg.remote_url:
        log.warning("REMOTE_URL is not set: running local-only")

    app = make_app(cfg, key, health, local)

    tasks: list[asyncio.Task] = []
    stopped = [False]

    async def stop_backends(app: web.Application) -> None:
        # Idempotent; runs from on_shutdown, i.e. before aiohttp waits (shutdown_timeout)
        # for running handlers, so llama-server (in its own session) is never orphaned
        # by launchd's SIGKILL. Cleanup calls it again as a fallback.
        if stopped[0]:
            return
        stopped[0] = True
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t
        await local.close()
        await health.close()

    async def background(app: web.Application) -> AsyncIterator[None]:
        await local.reap_orphan()  # a llama-server left by a router that was killed
        tasks.extend([asyncio.create_task(health.run(), name="remote-health"),
                      asyncio.create_task(local.idle_watch(), name="local-idle-watch")])
        yield
        await stop_backends(app)
        # make_app's own cleanup (registered earlier) then closes the upstream session.

    app.cleanup_ctx.append(background)
    app.on_shutdown.append(stop_backends)
    log.info("router listening on 127.0.0.1:%d (remote=%s, local preset=%s, port %d)",
             cfg.router_port, cfg.remote_url or "-", cfg.local_preset, cfg.local_port)
    web.run_app(app, host="127.0.0.1", port=cfg.router_port, print=None,
                access_log=None, shutdown_timeout=SHUTDOWN_TIMEOUT_S, **SERVER_KWARGS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
