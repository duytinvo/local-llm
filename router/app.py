"""The router: an OpenAI-compatible streaming proxy to the remote 3090 or the local server."""
from __future__ import annotations

import asyncio
import hmac
import logging
import time
from pathlib import Path
from typing import Any, AsyncIterator, Literal

import aiohttp
from aiohttp import web
from yarl import URL

from common import read_key
from router.config import RouterConfig
from router.health import RemoteHealth
from router.local_server import LocalServer, LocalServerError
from router.presets import local_problem

log = logging.getLogger(__name__)

CLIENT_MAX_SIZE = 256 * 1024 * 1024
# Cancel the handler when the client disconnects, so an idle upstream wait is not held.
SERVER_KWARGS: dict[str, Any] = {"handler_cancellation": True}
HOP_BY_HOP = frozenset(h.lower() for h in (
    "Connection", "Keep-Alive", "Proxy-Authenticate", "Proxy-Authorization",
    "Proxy-Connection", "TE", "Trailer", "Transfer-Encoding", "Upgrade"))
DROP_REQUEST = HOP_BY_HOP | {"host", "content-length", "authorization"}
DROP_RESPONSE = HOP_BY_HOP
# No read timeout: a long prefill sends nothing for minutes. A remote that vanishes
# without a reset (power loss, Tailscale path gone) is caught by the health monitor
# instead, which aborts the requests in flight to it (UpstreamAborted).
UPSTREAM_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_read=None, connect=10)


class UpstreamAborted(Exception):
    """The backend was declared down while a request to it was in flight."""

    def __str__(self) -> str:
        return "the backend went down (health checks failing)"


async def _until(aw, abort: asyncio.Future | None):
    """Await aw, or raise UpstreamAborted (cancelling aw) once abort is done."""
    if abort is None:
        return await aw
    task = asyncio.ensure_future(aw)
    try:
        await asyncio.wait({task, abort}, return_when=asyncio.FIRST_COMPLETED)
    except BaseException:
        task.cancel()
        raise
    if task.done():
        return task.result()
    task.cancel()
    await asyncio.wait({task})
    raise UpstreamAborted()


def pick_backend(remote_state: str) -> Literal["remote", "local"]:
    return "remote" if remote_state == "up" else "local"


def error_response(status: int, code: str, message: str,
                   headers: dict[str, str] | None = None) -> web.Response:
    return web.json_response(
        {"error": {"message": message, "type": "router_error", "code": code}},
        status=status, headers=headers)


def _drop(headers, names) -> list[tuple[str, str]]:
    # A Connection header may list further per-hop headers.
    extra = {t.strip().lower() for v in headers.getall("Connection", [])
             for t in v.split(",") if t.strip()}
    # A list of pairs keeps repeated headers.
    return [(k, v) for k, v in headers.items()
            if k.lower() not in names and k.lower() not in extra]


def load_key(path: Path) -> tuple[str | None, str | None]:
    """(key, None) or (None, problem text) for a missing/unreadable/empty key file."""
    try:
        key = read_key(path)
    except FileNotFoundError:
        return None, f"API key file not found: {path}"
    except OSError as e:
        return None, f"cannot read API key file {path}: {e.strerror or e}"
    if not key:
        return None, f"API key file is empty: {path}"
    return key, None


def make_app(cfg: RouterConfig, key: str | None, health: RemoteHealth, local: LocalServer,
             session: aiohttp.ClientSession | None = None) -> web.Application:
    """key None/empty: the router still serves /health and /router/status, /v1 gets 503
    router_misconfigured, and cfg.key_file is re-read on each request until it works."""
    app = web.Application(client_max_size=CLIENT_MAX_SIZE)
    auth: dict[str, str | None] = {"key": key or None, "problem": None}

    def current_key() -> str | None:
        if auth["key"] is None:
            auth["key"], auth["problem"] = load_key(cfg.key_file)
            if auth["key"] is not None:
                log.info("API key loaded from %s", cfg.key_file)
        return auth["key"]
    upstream_session: list[aiohttp.ClientSession] = []  # set on startup
    remote_aborts: set[asyncio.Future] = set()  # one per request in flight to the remote

    def abort_remote() -> None:
        if remote_aborts:
            log.warning("remote went down: aborting %d request(s) in flight to it",
                        len(remote_aborts))
        for fut in remote_aborts:
            if not fut.done():
                fut.set_result(None)

    health.add_down_listener(abort_remote)

    async def session_ctx(app: web.Application) -> AsyncIterator[None]:
        # Created inside the running loop; closed last (other cleanups run before it).
        own = session is None
        upstream_session.append(session or aiohttp.ClientSession(
            timeout=UPSTREAM_TIMEOUT, auto_decompress=False))
        yield
        if own:
            await upstream_session.pop().close()

    app.cleanup_ctx.append(session_ctx)

    async def proxy(request: web.Request) -> web.StreamResponse:
        started = time.monotonic()
        backend = "-"
        status: int | str = "?"
        try:
            key = current_key()
            if key is None:
                status = 503
                return error_response(503, "router_misconfigured", auth["problem"] or "")
            got = request.headers.get("Authorization", "").encode("utf-8", "surrogateescape")
            if not hmac.compare_digest(got, f"Bearer {key}".encode()):
                status = 401
                return error_response(401, "invalid_api_key", "Invalid or missing API key")
            backend = pick_backend(await health.fresh_state())
            if backend == "local":
                try:
                    # Never while holding a lease. If we had to wait (e.g. for a stop
                    # begun because the remote came back) and the remote is up now,
                    # use it instead: nothing has been sent upstream yet.
                    ready = await local.ensure_ready(
                        abandon=lambda: health.state == "up")
                except LocalServerError as e:
                    status = 503
                    return error_response(503, "local_unavailable", str(e),
                                          {"X-Router-Backend": backend})
                if not ready:
                    backend = "remote"
            if backend == "local":
                async with local.lease():
                    resp = await _forward(request, local.base_url, backend, key)
            else:
                resp = await _forward(request, cfg.remote_url, backend, key)
            status = resp.status
            return resp
        except (asyncio.CancelledError, ConnectionResetError):
            status = "client-disconnected"
            raise
        finally:
            log.info("%s %s backend=%s status=%s %.3fs", request.method, request.path,
                     backend, status, time.monotonic() - started)

    async def _forward(request: web.Request, base_url: str, backend: str,
                       key: str) -> web.StreamResponse:
        body = await request.read()
        headers = _drop(request.headers, DROP_REQUEST)
        headers.append(("Authorization", f"Bearer {key}"))
        url = URL(base_url + request.raw_path, encoded=True)
        abort = asyncio.get_running_loop().create_future() if backend == "remote" else None
        if abort is not None:
            remote_aborts.add(abort)
        try:
            return await _relay(request, url, headers, body, backend, abort)
        finally:
            if abort is not None:
                remote_aborts.discard(abort)
                abort.cancel()

    async def _relay(request: web.Request, url: URL, headers: list[tuple[str, str]],
                     body: bytes, backend: str,
                     abort: asyncio.Future | None) -> web.StreamResponse:
        try:
            upstream = await _until(upstream_session[0].request(
                request.method, url, headers=headers, data=body or None,
                allow_redirects=False, timeout=UPSTREAM_TIMEOUT), abort)
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, UpstreamAborted) as e:
            log.warning("upstream %s unreachable: %r", backend, e)
            return error_response(502, "upstream_unreachable",
                                  f"{backend} backend unreachable: {e}",
                                  {"X-Router-Backend": backend})
        complete = False
        try:
            resp = web.StreamResponse(status=upstream.status, reason=upstream.reason)
            for k, v in _drop(upstream.headers, DROP_RESPONSE):
                resp.headers.add(k, v)
            resp.headers["X-Router-Backend"] = backend
            await resp.prepare(request)
            while True:
                try:
                    chunk = await _until(upstream.content.readany(), abort)
                except (aiohttp.ClientError, OSError, asyncio.TimeoutError,
                        UpstreamAborted) as e:
                    # Upstream failed after headers were sent: no retry; cut the client off.
                    log.warning("upstream %s failed mid-response: %r", backend, e)
                    if request.transport is not None:
                        request.transport.close()
                    return resp
                if not chunk:
                    break
                await resp.write(chunk)  # raises if the client has gone away
            complete = True
            await resp.write_eof()
            return resp
        finally:
            # Closing (not releasing) an unfinished response drops the upstream
            # connection, which cancels the generation.
            if complete:
                upstream.release()
            else:
                upstream.close()

    async def health_handler(request: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def status_handler(request: web.Request) -> web.Response:
        current_key()
        return web.json_response({
            "problem": auth["problem"] if auth["key"] is None else None,
            "remote": {"url": cfg.remote_url, "state": health.state,
                       "last_check": health.last_check, "last_ok": health.last_ok},
            "local": {"state": local.state, "preset": cfg.local_preset, "pid": local.pid,
                      "in_flight": local.in_flight, "idle_s": local.idle_s,
                      "last_error": local.last_error, "problem": local_problem(cfg),
                      "engine": local.engine_status},
            "routing_to": pick_backend(health.state),
        })

    app.router.add_get("/health", health_handler)
    app.router.add_get("/router/status", status_handler)
    app.router.add_route("*", "/v1/{tail:.*}", proxy)
    return app
