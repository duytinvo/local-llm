"""Background health monitor for the remote (RTX 3090) server."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable, Literal

import aiohttp

log = logging.getLogger(__name__)

State = Literal["disabled", "unknown", "up", "down"]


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
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.interval_s = interval_s
        self.fails_down = fails_down
        self.timeout_s = timeout_s
        self.on_up = on_up
        self._probe = probe or self._default_probe
        self._clock = clock
        self.state: State = "disabled" if not base_url else "unknown"
        self.last_check: float | None = None  # wall time, for display
        self.last_ok: float | None = None
        self._last_check_mono: float | None = None
        self._fails = 0
        self._session: aiohttp.ClientSession | None = None
        self._inflight: asyncio.Task | None = None
        self._bg: set[asyncio.Task] = set()

    async def _default_probe(self) -> bool:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout_s))
        try:
            async with self._session.get(f"{self.base_url}/health") as resp:
                return resp.status == 200
        except Exception:
            return False

    async def _do_check(self) -> str:
        try:
            ok = await self._probe()
        except Exception:
            ok = False
        prev = self.state
        self.state, self._fails = next_state(prev, ok, self._fails, self.fails_down)
        self._last_check_mono = self._clock()
        self.last_check = time.time()
        if ok:
            self.last_ok = self.last_check
        if self.state == "up" and prev != "up" and self.on_up is not None:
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
        if (self._last_check_mono is None
                or self._clock() - self._last_check_mono > 3 * self.interval_s):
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
