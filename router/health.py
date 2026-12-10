"""Background health monitor for the remote (RTX 3090) server."""
from __future__ import annotations

import asyncio
import json
import logging
import sys
import time
from typing import Awaitable, Callable, Literal

import aiohttp

log = logging.getLogger(__name__)

State = Literal["disabled", "unknown", "up", "down"]


def probe_ok(status: int, body: bytes) -> bool:
    """200 means up, except a JSON body with "loaded": false (Strata's idle /health)."""
    if status != 200:
        return False
    try:
        data = json.loads(body)
    except ValueError:
        return True
    return not (isinstance(data, dict) and data.get("loaded") is False)


def default_clock() -> float:
    """Monotonic seconds that keep counting while the Mac sleeps.

    time.monotonic() is mach_absolute_time() on macOS and stops during sleep, so a
    staleness check based on it would never notice a sleep. CLOCK_MONOTONIC on Darwin
    (mach_continuous_time) includes sleep; elsewhere fall back to wall time.
    """
    if sys.platform == "darwin":
        return time.clock_gettime(time.CLOCK_MONOTONIC)
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.time()


def next_state(state: str, ok: bool, fails: int, fails_down: int) -> tuple[str, int]:
    if ok:
        return "up", 0
    fails += 1
    if fails >= fails_down:
        return "down", fails
    return state, fails


class RemoteHealth:
    def __init__(
        self,
        base_url: str,
        interval_s: float,
        fails_down: int,
        timeout_s: float = 3.0,
        on_up: Callable[[], Awaitable[None]] | None = None,
        probe: Callable[[], Awaitable[bool]] | None = None,
        clock: Callable[[], float] = default_clock,
        up_confirm: int = 1,
    ) -> None:
        """on_up runs once the remote has answered up_confirm probes in a row (routing
        switches to it at the first). Down listeners (add_down_listener) run, in the
        event loop, when the state becomes "down"."""
        self.base_url = base_url.rstrip("/")
        self.interval_s = interval_s
        self.fails_down = fails_down
        self.timeout_s = timeout_s
        self.on_up = on_up
        self.up_confirm = max(1, up_confirm)
        self._down_listeners: list[Callable[[], None]] = []
        self._probe = probe or self._default_probe
        self._clock = clock
        self.state: State = "disabled" if not base_url else "unknown"
        self.last_check: float | None = None  # wall time, for display
        self.last_ok: float | None = None
        self._last_check_mono: float | None = None
        self._fails = 0
        self._oks = 0  # successful probes in a row
        self._session: aiohttp.ClientSession | None = None
        self._inflight: asyncio.Task | None = None
        self._bg: set[asyncio.Task] = set()

    async def _default_probe(self) -> bool:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout_s))
        try:
            async with self._session.get(f"{self.base_url}/health") as resp:
                body = b""
                async for chunk in resp.content.iter_chunked(8192):
                    body += chunk
                    if len(body) > 65536:  # not a health body; treat as down
                        return False
                return probe_ok(resp.status, body)
        except Exception:
            return False

    def add_down_listener(self, fn: Callable[[], None]) -> None:
        self._down_listeners.append(fn)

    def _stale(self) -> bool:
        """True after a long gap since the last check (e.g. the Mac slept)."""
        return (self._last_check_mono is not None
                and self._clock() - self._last_check_mono > 3 * self.interval_s)

    async def _do_check(self) -> str:
        # A re-check after a long gap is authoritative: the old state says nothing about
        # the network now, so a single failure means "down" (not fails_down in a row).
        stale = self._stale()
        try:
            ok = await self._probe()
        except Exception:
            ok = False
        prev = self.state
        fails = max(self._fails, self.fails_down - 1) if stale else self._fails
        self.state, self._fails = next_state(prev, ok, fails, self.fails_down)
        self._last_check_mono = self._clock()
        self.last_check = time.time()
        self._oks = self._oks + 1 if ok else 0
        if ok:
            self.last_ok = self.last_check
        if self.state != prev:
            log.info("remote %s: %s -> %s%s", self.base_url, prev, self.state,
                     " (stale re-check)" if stale else "")
        if self.state == "down" and prev != "down":
            for fn in list(self._down_listeners):
                try:
                    fn()
                except Exception:
                    log.exception("down listener failed")
        # Not at the first success: a flapping remote must not unload the local model.
        if self._oks == self.up_confirm and self.on_up is not None:
            task = asyncio.create_task(self._run_on_up())
            self._bg.add(task)
            task.add_done_callback(self._bg.discard)
        return self.state

    async def _run_on_up(self) -> None:
        try:
            await self.on_up()
        except Exception:
            log.exception("on_up callback failed")

    async def check(self) -> str:
        """One probe; concurrent callers share the in-flight probe."""
        if self.state == "disabled":
            return self.state
        if self._inflight is None or self._inflight.done():
            self._inflight = asyncio.create_task(self._do_check())
        return await asyncio.shield(self._inflight)

    async def fresh_state(self) -> str:
        if self.state == "disabled":
            return self.state
        if self._last_check_mono is None or self._stale():
            await self.check()
        return self.state

    async def run(self) -> None:
        while True:
            await self.check()
            await asyncio.sleep(self.interval_s)

    async def close(self) -> None:
        if self._inflight is not None and not self._inflight.done():
            self._inflight.cancel()
        if self._session is not None:
            await self._session.close()
            self._session = None
