import asyncio
import http.server
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import common
from router.local_server import LocalServer, LocalServerError

FAKE = str(Path(__file__).parent / "fake_llama_server.py")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def fake_pids(port: int) -> list[int]:
    """pids of fake_llama_server processes listening on `port`."""
    out = subprocess.run(["pgrep", "-f", f"fake_llama_server.py --port {port}$"],
                         capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def wait_healthy(base_url: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not common.is_healthy(base_url):
        assert time.monotonic() < deadline, f"{base_url} never became healthy"
        time.sleep(0.05)


def start_health_server(port: int) -> http.server.HTTPServer:
    """A plain http.server (not ours) answering /health on `port`."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
async def make(tmp_path):
    servers: list[LocalServer] = []

    def _make(**env: str) -> LocalServer:
        port = free_port()
        s = LocalServer(
            cmd_factory=lambda: [sys.executable, FAKE, "--port", str(port)],
            port=port, ready_timeout_s=5, idle_timeout_s=0.5,
            log_path=tmp_path / "logs" / "local-server.log",
            pid_path=tmp_path / "local-server.pid",
            stop_grace_s=1, env=env,
        )
        servers.append(s)
        return s

    yield _make
    for s in servers:
        await s.close()
        assert fake_pids(s.port) == []


async def test_start_ready_and_stop(make):
    s = make(); await s.ensure_ready()
    assert s.state == "ready" and s.pid and common.is_healthy(s.base_url)
    assert s.pid_path.read_text().startswith(f"{s.pid}\n")
    assert s.idle_s is not None and s.in_flight == 0
    await s.request_stop(); assert s.state == "stopped" and not s.pid_path.exists()
    assert s.pid is None and s.idle_s is None


async def test_log_rotated_per_start(make):
    s = make(); await s.ensure_ready(); await s.request_stop()
    await s.ensure_ready()
    assert "listening" in s.log_path.read_text()
    assert "listening" in s.log_path.with_suffix(".log.1").read_text()


async def test_single_flight(make):
    s = make(FAKE_LOAD_DELAY="0.5")
    await asyncio.gather(*(s.ensure_ready() for _ in range(5)))
    assert len(fake_pids(s.port)) == 1


async def test_load_failure_reports_log(make):
    s = make(FAKE_OOM="1")
    with pytest.raises(LocalServerError, match="out of memory"): await s.ensure_ready()
    assert s.state == "stopped" and "out of memory" in s.last_error


async def test_ready_timeout(make):
    s = make(FAKE_LOAD_DELAY="10"); s.ready_timeout_s = 0.5
    with pytest.raises(LocalServerError, match="not ready"): await s.ensure_ready()
    assert s.state == "stopped" and fake_pids(s.port) == []


async def test_factory_error_is_local_error(make):
    s = make(); s.cmd_factory = lambda: (_ for _ in ()).throw(FileNotFoundError("model file not found: /m.gguf"))
    with pytest.raises(LocalServerError, match="/m.gguf"): await s.ensure_ready()
    assert s.state == "stopped"


async def test_idle_stop(make):
    s = make(); await s.ensure_ready(); t = asyncio.create_task(s.idle_watch())
    await asyncio.sleep(1.5); assert s.state == "stopped"; t.cancel()


async def test_lease_counts_and_resets_idle(make):
    s = make(); await s.ensure_ready()
    async with s.lease():
        assert s.in_flight == 1
    assert s.in_flight == 0 and s.idle_s < 0.2


async def test_drain_before_stop(make):
    s = make(); await s.ensure_ready()
    async with s.lease():
        stop = asyncio.create_task(s.request_stop()); await asyncio.sleep(0.3)
        assert s.state == "ready"            # still serving the lease
    await stop; assert s.state == "stopped"


async def test_crash_then_restart(make):
    s = make(FAKE_DIE_AFTER="0.3"); await s.ensure_ready(); await asyncio.sleep(0.8)
    assert s.state == "stopped" and s.last_error
    s.env.pop("FAKE_DIE_AFTER"); await s.ensure_ready(); assert s.state == "ready"


async def test_success_clears_last_error(make):
    s = make(FAKE_OOM="1")
    with pytest.raises(LocalServerError): await s.ensure_ready()
    s.env.pop("FAKE_OOM"); await s.ensure_ready()
    assert s.state == "ready" and s.last_error is None


async def test_ensure_ready_after_close_raises(make):
    s = make(); await s.close()
    with pytest.raises(LocalServerError, match="shutting down"): await s.ensure_ready()
    assert s.state == "stopped" and s.pid is None and fake_pids(s.port) == []
    assert not s.log_path.exists()


# Review Focus
async def test_arrival_while_draining_waits_then_restarts(make):
    s = make(); await s.ensure_ready(); old = s.pid
    async with s.lease():
        stop = asyncio.create_task(s.request_stop()); await asyncio.sleep(0.1)
        arrival = asyncio.create_task(s.ensure_ready()); await asyncio.sleep(0.3)
        assert not arrival.done() and s.state == "ready" and s.pid == old   # draining
    await stop; await arrival
    assert s.state == "ready" and s.pid != old and fake_pids(s.port) == [s.pid]


async def test_arrival_while_draining_abandons_at_once_if_remote_back(make):
    # The remote came back (the reason for the stop): don't wait for the drain (a hung
    # request could hold it for long) and don't cold-start a new server.
    s = make(); await s.ensure_ready()
    async with s.lease():
        stop = asyncio.create_task(s.request_stop()); await asyncio.sleep(0.1)
        arrival = await asyncio.wait_for(s.ensure_ready(abandon=lambda: True), 1)
        assert arrival is False and not stop.done()
    await stop
    assert s.state == "stopped" and s.pid is None and fake_pids(s.port) == []


async def test_drain_timeout_stops_despite_hung_request(make):
    s = make(); s.drain_timeout_s = 0.3; await s.ensure_ready()
    async with s.lease():  # a request that never finishes
        await asyncio.wait_for(s.request_stop(), 5)
        assert s.state == "stopped" and fake_pids(s.port) == []


async def test_cancel_stop_while_draining_keeps_server(make):
    s = make(); await s.ensure_ready(); old = s.pid
    async with s.lease():
        stop = asyncio.create_task(s.request_stop()); await asyncio.sleep(0.1)
        waiter = asyncio.create_task(s.ensure_ready()); await asyncio.sleep(0.1)
        assert s.cancel_stop() is True
        await asyncio.wait_for(stop, 1)  # returns normally
        assert await asyncio.wait_for(waiter, 1) is True
    assert s.state == "ready" and s.pid == old and fake_pids(s.port) == [old]
    assert s.cancel_stop() is False  # nothing to call off
    await s.request_stop()  # a later stop still works
    assert s.state == "stopped" and fake_pids(s.port) == []


async def test_stop_dropped_if_unwanted_after_start(make):
    # The remote came up during a local start (on_up -> request_stop waits for the
    # start), then went down again before the start finished: the stop must not run.
    s = make()
    wanted = [True]
    start = asyncio.create_task(s.ensure_ready()); await asyncio.sleep(0)
    assert s._start_task is not None  # the stop below waits out this start
    stop = asyncio.create_task(s.request_stop(still_wanted=lambda: wanted[0]))
    await asyncio.sleep(0)
    wanted[0] = False  # remote down again while still loading
    assert s.cancel_stop() is False  # nothing to call off yet: hence the predicate
    assert await asyncio.wait_for(start, 5) is True
    await asyncio.wait_for(stop, 5)
    assert s.state == "ready" and fake_pids(s.port) == [s.pid]
    await s.request_stop(still_wanted=lambda: True)  # still wanted: stops
    assert s.state == "stopped" and fake_pids(s.port) == []


async def test_cancel_stop_does_not_interrupt_terminate(make):
    s = make(); await s.ensure_ready()
    stop = asyncio.create_task(s.request_stop()); await asyncio.sleep(0)
    for _ in range(100):
        if s.state == "stopping":
            break
        await asyncio.sleep(0.01)
    assert s.cancel_stop() is False
    await stop
    assert s.state == "stopped" and fake_pids(s.port) == []


async def test_ensure_ready_returns_true_and_ignores_abandon_without_wait(make):
    s = make()
    assert await s.ensure_ready(abandon=lambda: False) is True
    assert await s.ensure_ready(abandon=lambda: True) is True  # ready: nothing waited for


async def test_cancelled_waiter_does_not_cancel_start(make):
    s = make(FAKE_LOAD_DELAY="0.5")
    w1 = asyncio.create_task(s.ensure_ready()); w2 = asyncio.create_task(s.ensure_ready())
    await asyncio.sleep(0.1); w1.cancel()
    await w2; assert s.state == "ready" and s.in_flight == 0


async def test_ensure_ready_during_stopping_restarts(make):
    s = make(); await s.ensure_ready(); old = s.pid
    stop = asyncio.create_task(s.request_stop()); await asyncio.sleep(0)
    await s.ensure_ready(); await stop
    assert s.state == "ready" and s.pid != old


async def test_orphan_from_pidfile_is_replaced(make):
    s = make(); cmd = s.cmd_factory()
    orphan = subprocess.Popen(cmd)
    try:
        wait_healthy(s.base_url)
        s.pid_path.write_text(f"{orphan.pid}\n{' '.join(cmd)}\n")
        await s.ensure_ready(); assert orphan.wait(5) is not None and s.pid != orphan.pid
    finally:
        if orphan.poll() is None:
            orphan.kill(); orphan.wait()


async def test_unknown_process_on_port(make):
    s = make(); srv = start_health_server(s.port)   # plain http.server answering /health
    try:
        with pytest.raises(LocalServerError, match="already in use"): await s.ensure_ready()
        assert s.state == "stopped"
    finally:
        srv.shutdown(); srv.server_close()
