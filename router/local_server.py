"""On-demand local llama-server: single-flight start, leases, drain-then-stop.

States: stopped -> starting -> ready -> stopping -> stopped. While a requested stop is
draining (waiting for in-flight leases to finish) the state stays "ready"; it becomes
"stopping" once the process is being terminated.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import time
from pathlib import Path
from typing import AsyncIterator, Callable, Literal

import common

log = logging.getLogger(__name__)

State = Literal["stopped", "starting", "ready", "stopping"]
LOG_TAIL_LINES = 20
HEALTH_POLL_S = 0.5


class LocalServerError(Exception):
    """Start failure; the message is user-facing (it goes into the 503 body)."""


class LocalServer:
    def __init__(
        self,
        cmd_factory: Callable[[], list[str]],
        port: int,
        ready_timeout_s: float,
        idle_timeout_s: float,
        log_path: Path,
        pid_path: Path,
        stop_grace_s: float = 15.0,
        env: dict[str, str] | None = None,
        drain_timeout_s: float | None = None,
    ) -> None:
        """drain_timeout_s: how long a requested stop waits for in-flight requests
        before terminating anyway (None: no limit). A hung llama-server would
        otherwise hold its lease, and so the stop, forever."""
        self.cmd_factory = cmd_factory
        self.port = port
        self.ready_timeout_s = ready_timeout_s
        self.idle_timeout_s = idle_timeout_s
        self.log_path = Path(log_path)
        self.pid_path = Path(pid_path)
        self.stop_grace_s = stop_grace_s
        self.drain_timeout_s = drain_timeout_s
        self.env: dict[str, str] = dict(env) if env is not None else {}

        self._state: State = "stopped"
        self._proc: asyncio.subprocess.Process | None = None
        self._in_flight = 0
        self._idle = asyncio.Event()
        self._idle.set()
        self._last_used: float | None = None
        self._last_error: str | None = None
        self._start_task: asyncio.Task | None = None
        self._stop_task: asyncio.Task | None = None
        self._draining = False
        self._watch_task: asyncio.Task | None = None
        self._closed = False

    # ---- status -------------------------------------------------------------

    @property
    def state(self) -> State:
        return self._state

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    @property
    def in_flight(self) -> int:
        return self._in_flight

    @property
    def idle_s(self) -> float | None:
        """Seconds since the last lease ended (or since ready); None unless ready."""
        if self._state != "ready" or self._last_used is None:
            return None
        if self._in_flight:
            return 0.0
        return time.monotonic() - self._last_used

    @property
    def last_error(self) -> str | None:
        return self._last_error

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    # ---- public API -----------------------------------------------------------

    async def ensure_ready(self, abandon: Callable[[], bool] | None = None) -> bool:
        """Start the server if needed and wait until it is ready (single-flight).

        Returns True when ready. If this call had to wait (for a stop or a start) and
        abandon() is then true, returns False without (re)starting: the caller's reason
        to use the local server went away meanwhile (e.g. the remote came back)."""
        waited = False
        while True:
            if self._closed:
                raise LocalServerError("router is shutting down")
            stop = self._stop_task
            if (waited or stop is not None) and abandon is not None and abandon():
                return False
            if stop is not None:
                # A stop is draining or terminating: let it finish, then start fresh.
                # (If it is called off by cancel_stop(), the server is still ready.)
                waited = True
                try:
                    await asyncio.shield(stop)
                except asyncio.CancelledError:
                    if not stop.cancelled():  # this caller was cancelled
                        raise
                    if self._closed:  # the stop was cancelled by close()
                        raise LocalServerError("router is shutting down") from None
                except Exception:
                    pass
                continue
            if self._state == "ready":
                return True
            task = self._start_task
            if task is None:
                task = self._start_task = asyncio.create_task(self._start())
                task.add_done_callback(_consume_exception)
            waited = True
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                if task.cancelled():  # the start itself was cancelled (shutdown)
                    raise LocalServerError("local server start was cancelled") from None
                raise
            # Started: loop to re-check, in case a stop began meanwhile.

    @contextlib.asynccontextmanager
    async def lease(self) -> AsyncIterator[None]:
        """Count one in-flight request for the duration of the block."""
        self._in_flight += 1
        self._idle.clear()
        try:
            yield
        finally:
            self._in_flight -= 1
            self._last_used = time.monotonic()
            if self._in_flight == 0:
                self._idle.set()

    async def request_stop(self, still_wanted: Callable[[], bool] | None = None) -> None:
        """Wait for in-flight leases to finish, then stop. No-op if stopped.

        still_wanted is checked after waiting out a start in progress: if it returns
        False (e.g. the remote went down again meanwhile), the stop is dropped. A
        cancel_stop() in that window has no stop to call off, so this is the guard."""
        if self._start_task is not None:
            with contextlib.suppress(LocalServerError):
                await asyncio.shield(self._start_task)
        if self._stop_task is None:
            if still_wanted is not None and not still_wanted():
                log.info("local server stop dropped: no longer wanted")
                return
            if self._proc is None:
                return
            self._stop_task = asyncio.create_task(self._stop(drain=True))
            self._stop_task.add_done_callback(_consume_exception)
        stop = self._stop_task
        try:
            await asyncio.shield(stop)
        except asyncio.CancelledError:
            if not stop.cancelled() or self._closed:
                raise
            # Called off by cancel_stop(): the server keeps running.

    def cancel_stop(self) -> bool:
        """Call off a requested stop that is still draining (e.g. the remote went down
        again). Returns True if one was called off; a stop already terminating the
        process goes on."""
        stop = self._stop_task
        if stop is None or stop.done() or not self._draining:
            return False
        log.info("local server stop called off")
        stop.cancel()
        return True

    async def idle_watch(self) -> None:
        """Forever: stop the server once it has been idle for idle_timeout_s."""
        while True:
            await asyncio.sleep(max(min(5.0, self.idle_timeout_s / 4), 0.1))
            idle = self.idle_s
            if (self._state == "ready" and self._in_flight == 0
                    and self._stop_task is None
                    and idle is not None and idle >= self.idle_timeout_s):
                try:
                    await self.request_stop()
                except Exception:  # keep watching; never let the watcher die
                    log.exception("idle stop failed")

    async def close(self) -> None:
        """Stop now, without draining (router shutdown). No start is allowed after this."""
        self._closed = True
        for task in (self._start_task, self._stop_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
        await self._stop(drain=False)

    # ---- internals ------------------------------------------------------------

    async def _start(self) -> None:
        self._state = "starting"
        proc: asyncio.subprocess.Process | None = None
        try:
            try:
                cmd = self.cmd_factory()
            except Exception as e:
                raise LocalServerError(str(e)) from e
            await self.reap_orphan()
            if await self._port_answers():
                raise LocalServerError(f"port {self.port} already in use by another process")

            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            if self.log_path.exists():
                self.log_path.replace(self.log_path.with_suffix(".log.1"))
            with open(self.log_path, "wb") as log_fh:
                proc = await asyncio.create_subprocess_exec(
                    *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=log_fh,
                    stderr=asyncio.subprocess.STDOUT, start_new_session=True,
                    env={**os.environ, **self.env},
                )
            self._proc = proc
            self.pid_path.parent.mkdir(parents=True, exist_ok=True)
            self.pid_path.write_text(f"{proc.pid}\n{' '.join(cmd)}\n")

            await self._wait_healthy(proc)
        except BaseException as e:
            if proc is not None:
                await self._terminate(proc)
            self._proc = None
            self._state = "stopped"
            self.pid_path.unlink(missing_ok=True)
            if isinstance(e, LocalServerError):
                msg = str(e)
                if proc is not None:
                    msg = f"{msg}\n{self._log_tail()}"
                self._last_error = msg
                raise LocalServerError(msg) from (e.__cause__ or None)
            if isinstance(e, Exception):
                self._last_error = f"local server failed to start: {e}"
                raise LocalServerError(self._last_error) from e
            raise
        else:
            self._state = "ready"
            self._last_error = None
            self._last_used = time.monotonic()
            self._watch_task = asyncio.create_task(self._watch(proc))
        finally:
            self._start_task = None

    async def _wait_healthy(self, proc: asyncio.subprocess.Process) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.ready_timeout_s
        exited = asyncio.ensure_future(proc.wait())
        try:
            while True:
                if exited.done():
                    raise LocalServerError(
                        f"local server exited during load (exit code {proc.returncode})")
                if await asyncio.to_thread(common.is_healthy, self.base_url):
                    return
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise LocalServerError(
                        f"local server not ready after {self.ready_timeout_s:g}s")
                await asyncio.wait({exited}, timeout=min(HEALTH_POLL_S, remaining))
        finally:
            exited.cancel()

    async def _watch(self, proc: asyncio.subprocess.Process) -> None:
        rc = await proc.wait()
        if self._proc is proc and self._state == "ready":
            self._proc = None
            self._state = "stopped"
            self.pid_path.unlink(missing_ok=True)
            self._last_error = (f"local server exited unexpectedly (exit code {rc})\n"
                                f"{self._log_tail()}")
            log.warning("%s", self._last_error)

    async def _drain(self) -> None:
        while self._in_flight > 0:
            await self._idle.wait()

    async def _stop(self, drain: bool) -> None:
        try:
            if drain:
                self._draining = True
                try:
                    await asyncio.wait_for(self._drain(), self.drain_timeout_s)
                except asyncio.TimeoutError:
                    log.warning("local server: %d request(s) still running after %gs; "
                                "stopping anyway", self._in_flight, self.drain_timeout_s)
                finally:
                    self._draining = False
            proc = self._proc
            if proc is None:
                return
            self._state = "stopping"
            if self._watch_task is not None:
                self._watch_task.cancel()
                self._watch_task = None
            await self._terminate(proc)
            self._proc = None
            self._state = "stopped"
            self.pid_path.unlink(missing_ok=True)
        finally:
            if self._stop_task is asyncio.current_task():
                self._stop_task = None

    async def _terminate(self, proc: asyncio.subprocess.Process) -> None:
        """SIGTERM the process group, SIGKILL after stop_grace_s, reap."""
        if proc.returncode is None:
            _killpg(proc.pid, signal.SIGTERM)
            try:
                await asyncio.wait_for(proc.wait(), self.stop_grace_s)
            except asyncio.TimeoutError:
                _killpg(proc.pid, signal.SIGKILL)
                await proc.wait()

    async def reap_orphan(self) -> None:
        """Stop our own llama-server left behind by a previous router (pidfile).

        Called at router startup and before each start; a no-op without a pidfile or
        when the pid no longer runs the recorded command."""
        try:
            pid_s, cmd = self.pid_path.read_text().split("\n", 1)
            pid, cmd = int(pid_s), cmd.strip()
        except (OSError, ValueError):
            return
        if cmd and await _command_of(pid) == cmd:
            log.warning("stopping orphan local server pid %d", pid)
            _kill(pid, signal.SIGTERM)
            if not await _wait_gone(pid, cmd, self.stop_grace_s):
                _kill(pid, signal.SIGKILL)
                await _wait_gone(pid, cmd, 5.0)
        self.pid_path.unlink(missing_ok=True)

    async def _port_answers(self) -> bool:
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection("127.0.0.1", self.port), 2.0)
        except (OSError, asyncio.TimeoutError):
            return False
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
        return True

    def _log_tail(self) -> str:
        try:
            lines = self.log_path.read_text(errors="replace").splitlines()
        except OSError:
            return ""
        return "\n".join(lines[-LOG_TAIL_LINES:])


def _consume_exception(task: asyncio.Task) -> None:
    if not task.cancelled():
        task.exception()


def _killpg(pgid: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, sig)


def _kill(pid: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(pid, sig)


async def _command_of(pid: int) -> str | None:
    proc = await asyncio.create_subprocess_exec(
        "ps", "-o", "command=", "-p", str(pid),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    return out.decode(errors="replace").strip() if proc.returncode == 0 else None


async def _wait_gone(pid: int, cmd: str, timeout: float) -> bool:
    """Wait until `pid` no longer runs `cmd` (exited, zombie, or reused)."""
    deadline = time.monotonic() + timeout
    while await _command_of(pid) == cmd:
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(0.1)
    return True
