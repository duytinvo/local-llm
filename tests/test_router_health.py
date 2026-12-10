import asyncio

import pytest
from aiohttp import web

from router.health import RemoteHealth, next_state, probe_ok


@pytest.mark.parametrize("state,ok,fails,exp", [
    ("unknown", True, 0, ("up", 0)), ("up", False, 0, ("up", 1)), ("up", False, 1, ("down", 2)),
    ("down", True, 5, ("up", 0)), ("unknown", False, 1, ("down", 2))])
def test_next_state(state, ok, fails, exp):
    assert next_state(state, ok, fails, 2) == exp


def test_next_state_unknown_stays_unknown_below_threshold():
    assert next_state("unknown", False, 0, 2) == ("unknown", 1)


def make(results, clock=None, **kw):
    calls = []
    seq = list(results)

    async def probe():
        calls.append(1)
        return seq.pop(0) if len(seq) > 1 else seq[0]

    clk = clock if clock is not None else [100.0]
    h = RemoteHealth("http://x", 5.0, 2, probe=probe, clock=lambda: clk[0], **kw)
    return h, calls, clk


async def test_on_up_called_once_on_transition():
    ups = []

    async def on_up():
        ups.append(1)

    h, _, _ = make([False, False, True, True], on_up=on_up)
    states = [await h.check() for _ in range(4)]
    assert states == ["unknown", "down", "up", "up"]
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert ups == [1]


async def test_on_up_waits_for_up_confirm_probes():
    # A flapping remote (one good probe between failures) must not stop the local server.
    ups = []

    async def on_up():
        ups.append(1)

    h, _, _ = make([False, False, True, False, False, True, True, True, True],
                   on_up=on_up, up_confirm=3)
    states = [await h.check() for _ in range(9)]
    await asyncio.sleep(0); await asyncio.sleep(0)
    assert states == ["unknown", "down", "up", "up", "down", "up", "up", "up", "up"]
    assert ups == [1]  # after the 3rd success in a row (probe 8), once


async def test_down_listeners_run_on_transition_to_down():
    downs = []
    h, _, _ = make([True, False, False, False, True, False, False])
    h.add_down_listener(lambda: downs.append(h.state))
    h.add_down_listener(lambda: 1 / 0)  # a failing listener doesn't stop the others
    states = [await h.check() for _ in range(7)]
    assert states == ["up", "up", "down", "down", "up", "up", "down"]
    assert downs == ["down", "down"]


async def test_on_up_exception_is_logged_not_raised():
    async def on_up():
        raise RuntimeError("boom")

    h, _, _ = make([True], on_up=on_up)
    assert await h.check() == "up"
    await asyncio.sleep(0.01)
    assert h.state == "up"


async def test_fresh_state_rechecks_when_stale():
    h, calls, clk = make([True])
    await h.fresh_state()
    assert len(calls) == 1
    clk[0] += 16
    await h.fresh_state()
    assert len(calls) == 2


async def test_fresh_state_uses_cache_when_recent():
    h, calls, clk = make([True])
    await h.fresh_state()
    clk[0] += 4
    assert await h.fresh_state() == "up"
    assert len(calls) == 1


async def test_fresh_state_single_flight():
    gate = asyncio.Event()
    calls = []

    async def probe():
        calls.append(1)
        await gate.wait()
        return True

    h = RemoteHealth("http://x", 5.0, 2, probe=probe, clock=lambda: 1.0)
    tasks = [asyncio.create_task(h.fresh_state()) for _ in range(5)]
    await asyncio.sleep(0.01)
    gate.set()
    assert await asyncio.gather(*tasks) == ["up"] * 5
    assert len(calls) == 1


async def test_timestamps_are_wall_clock():
    h, _, _ = make([True])
    assert h.last_check is None and h.last_ok is None
    await h.check()
    assert h.last_check > 1_000_000_000 and h.last_ok > 1_000_000_000


async def test_disabled_never_probes():
    calls = []

    async def probe():
        calls.append(1)
        return True

    h = RemoteHealth("", 5.0, 2, probe=probe)
    assert h.state == "disabled"
    assert await h.fresh_state() == "disabled"
    assert await h.check() == "disabled"
    assert calls == []


async def test_run_checks_immediately_then_repeats():
    h, calls, _ = make([True])
    h.interval_s = 0.01
    t = asyncio.create_task(h.run())
    await asyncio.sleep(0.08)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert len(calls) >= 2


async def test_default_probe_against_server(aiohttp_server):
    status = [200]

    async def health(request):
        return web.Response(status=status[0])

    app = web.Application()
    app.router.add_get("/health", health)
    server = await aiohttp_server(app)
    h = RemoteHealth(str(server.make_url("")).rstrip("/"), 5.0, 2, timeout_s=2.0)
    try:
        assert await h.check() == "up"
        status[0] = 503
        assert await h.check() == "up"
        assert await h.check() == "down"
    finally:
        await h.close()


async def test_default_probe_reads_loaded_field(aiohttp_server):
    body = [{"loaded": False}]

    async def health(request):
        return web.json_response(body[0])

    app = web.Application()
    app.router.add_get("/health", health)
    server = await aiohttp_server(app)
    h = RemoteHealth(str(server.make_url("")).rstrip("/"), 5.0, 2, timeout_s=2.0)
    try:
        assert await h._default_probe() is False
        body[0] = {"status": "ok"}
        assert await h._default_probe() is True
    finally:
        await h.close()


async def test_default_probe_connection_refused_is_failure():
    h = RemoteHealth("http://127.0.0.1:1", 5.0, 1, timeout_s=1.0)
    try:
        assert await h.check() == "down"
    finally:
        await h.close()


async def test_stale_recheck_failure_is_authoritative():
    # After a long gap (e.g. sleep) one failed probe must mark the remote down at once,
    # even though fails_down=2.
    h, calls, clk = make([True, False])
    assert await h.fresh_state() == "up"
    clk[0] += 3 * 5.0 + 1
    assert await h.fresh_state() == "down"
    assert len(calls) == 2


async def test_stale_recheck_success_is_up():
    h, calls, clk = make([False, False, True])
    await h.check(); await h.check()
    assert h.state == "down"
    clk[0] += 3 * 5.0 + 1
    assert await h.fresh_state() == "up"


async def test_routine_check_still_needs_fails_down():
    h, _, _ = make([True, False, False])
    assert [await h.check() for _ in range(3)] == ["up", "up", "down"]


def test_default_clock_counts_sleep():
    import sys
    import time
    from router import health
    a = health.default_clock()
    if sys.platform == "darwin":
        # time.monotonic (mach_absolute_time) stops during sleep; CLOCK_MONOTONIC does not.
        assert abs(a - time.clock_gettime(time.CLOCK_MONOTONIC)) < 1.0
    h = RemoteHealth("http://x", 5.0, 2)
    assert h._clock is health.default_clock


async def test_state_transitions_logged(caplog):
    import logging
    caplog.set_level(logging.INFO, logger="router.health")
    h, _, clk = make([True, True, False])
    await h.check(); await h.check()
    clk[0] += 100
    await h.fresh_state()
    msgs = [r.getMessage() for r in caplog.records if r.name == "router.health"]
    assert any("unknown -> up" in m for m in msgs)
    assert any("up -> down" in m and "stale" in m for m in msgs)
    assert sum("->" in m for m in msgs) == 2


def test_probe_loaded_false_is_down():
    assert probe_ok(200, b'{"loaded": false}') is False


def test_probe_loaded_true_is_up():
    assert probe_ok(200, b'{"status":"ok","loaded":true}') is True


def test_probe_200_without_loaded_is_up():
    assert probe_ok(200, b'{"status":"ok"}') is True
    assert probe_ok(200, b'OK') is True


def test_probe_non_200_is_down():
    assert probe_ok(503, b'{"loaded": true}') is False
