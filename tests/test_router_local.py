import asyncio
import dataclasses
import http.server
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import common
from router import local_server, strata
from router.engines import Engine, EngineError
from router.local_server import LocalServer, LocalServerError

FAKE = str(Path(__file__).parent / "fake_llama_server.py")
FAKE_STRATA = str(Path(__file__).parent / "fake_strata_server.py")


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


def strata_pids(port: int) -> list[int]:
    """pids of fake_strata_server processes listening on `port`."""
    out = subprocess.run(["pgrep", "-f", f"fake_strata_server.py serve .* --port {port}$"],
                         capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def _alive(pid: int) -> bool:
    """Running, not just a zombie waiting for launchd to reap it (it holds no memory)."""
    stat = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                          capture_output=True, text=True).stdout.strip()
    return bool(stat) and not stat.startswith("Z")


def _child_pid(pidf: Path) -> int | None:
    try:
        return int(pidf.read_text())
    except (OSError, ValueError):
        return None


@pytest.fixture
async def make_strata(tmp_path):
    """LocalServers running the fake Strata (each records its child's pid for teardown)."""
    made: list[tuple[LocalServer, list[Path]]] = []

    def _make(ready_timeout_s: float = 5, pid_path: Path | None = None, port: int | None = None,
              **env: str) -> LocalServer:
        port = port or free_port()
        run = tmp_path / f"run-{port}.json"
        run.write_text("{}")
        child_files = [Path(env.setdefault("FAKE_STRATA_CHILD_PID_FILE",
                                           str(tmp_path / f"child-{port}.pid")))]
        cmd = [sys.executable, FAKE_STRATA, "serve", "--profile", str(run),
               "--host", "127.0.0.1", "--port", str(port)]
        s = LocalServer(
            port=port, idle_timeout_s=0.5,
            log_path=tmp_path / "logs" / "local-server.log",
            pid_path=pid_path or tmp_path / "local-server.pid", stop_grace_s=1,
            engine=Engine("strata", cmd=lambda: cmd, env=lambda: env,
                          ready_timeout_s=ready_timeout_s, is_ready=strata.is_loaded),
        )
        made.append((s, child_files))
        return s

    yield _make
    for s, child_files in made:
        await s.close()
        assert strata_pids(s.port) == []
        for f in child_files:
            child = _child_pid(f)
            assert child is None or not _alive(child), f"fake strata child {child} left running"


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


# ---- engines ---------------------------------------------------------------------


async def test_strata_ready_only_when_loaded(make_strata):
    s = make_strata(FAKE_STRATA_LOAD_S="1.0")
    t0 = time.monotonic(); assert await s.ensure_ready() is True
    assert time.monotonic() - t0 >= 1.0 and await asyncio.to_thread(strata.is_loaded, s.base_url)
    assert s.pid_path.read_text().splitlines()[2] == str(s.pid)  # pgid: its own group


async def test_strata_never_loaded_is_engine_error(make_strata):
    s = make_strata(FAKE_STRATA_MODE="never", ready_timeout_s=1)
    with pytest.raises(EngineError, match="not ready after 1s"): await s.ensure_ready()
    assert s.state == "stopped" and strata_pids(s.port) == []


async def test_strata_crash_during_load_is_engine_error_and_child_killed(make_strata, tmp_path):
    pidf = tmp_path / "child.pid"
    s = make_strata(FAKE_STRATA_MODE="crash", FAKE_STRATA_CHILD_PID_FILE=str(pidf))
    with pytest.raises(EngineError, match="exited during load") as ei: await s.ensure_ready()
    assert "engine failed to load" in str(ei.value)  # log tail kept, class kept
    assert not _alive(int(pidf.read_text()))


async def test_strata_unexpected_exit_kills_its_group(make_strata, tmp_path):
    pidf = tmp_path / "child.pid"
    s = make_strata(FAKE_STRATA_MODE="die_after", FAKE_STRATA_DIE_S="0.2",
                    FAKE_STRATA_CHILD_PID_FILE=str(pidf))
    await s.ensure_ready(); child = int(pidf.read_text())
    for _ in range(100):
        if s.state == "stopped":
            break
        await asyncio.sleep(0.05)
    assert s.state == "stopped" and "exited unexpectedly" in s.last_error
    for _ in range(100):
        if not _alive(child):
            break
        await asyncio.sleep(0.05)
    assert not _alive(child)


async def test_terminate_waits_for_group_child(make_strata, tmp_path):   # Review Focus 2
    pidf = tmp_path / "child.pid"
    s = make_strata(FAKE_STRATA_STUBBORN_CHILD="1", FAKE_STRATA_CHILD_PID_FILE=str(pidf))
    await s.ensure_ready(); child = int(pidf.read_text())
    await s.request_stop()
    assert not _alive(child)


async def test_reap_orphan_strata_group(make_strata, tmp_path):          # Review Focus 3
    pidf = tmp_path / "child.pid"
    s = make_strata(FAKE_STRATA_STUBBORN_CHILD="1", FAKE_STRATA_CHILD_PID_FILE=str(pidf))
    await s.ensure_ready(); server, child = s.pid, int(pidf.read_text())
    # A killed router: the process is forgotten, the pidfile stays. The recorded command
    # differs from `ps` (~/.local/bin/strata is a launcher); profile path still matches.
    s._proc = None; s._state = "stopped"
    pid_s, cmd, pgid = s.pid_path.read_text().splitlines()
    launcher = "/home/u/.local/bin/strata " + cmd[cmd.index("serve --profile "):]
    s.pid_path.write_text(f"{pid_s}\n{launcher}\n{pgid}\n")
    fresh = make_strata(pid_path=s.pid_path, port=s.port)
    await fresh.reap_orphan()
    assert not _alive(server) and not _alive(child) and not fresh.pid_path.exists()


async def test_reap_orphan_ignores_other_profile(make_strata, tmp_path):
    s = make_strata(); await s.ensure_ready()
    pid_s, cmd, pgid = s.pid_path.read_text().splitlines()
    other = cmd.replace("--profile ", "--profile /elsewhere/")
    s.pid_path.write_text(f"{pid_s}\n{other}\n{pgid}\n")
    await s.reap_orphan()
    assert _alive(s.pid) and strata_pids(s.port) == [s.pid]


async def test_engine_cmd_errors_keep_class(make_strata):
    s = make_strata()
    def boom():
        raise EngineError("strata not found: /b/strata")
    s._engine = Engine("strata", cmd=boom)
    with pytest.raises(EngineError, match="/b/strata"): await s.ensure_ready()
    def missing_key():
        raise LocalServerError("API key file not found: /k")
    s._engine = Engine("strata", cmd=lambda: ["true"], env=missing_key)
    with pytest.raises(LocalServerError, match="API key") as ei: await s.ensure_ready()
    assert type(ei.value) is LocalServerError
    s._engine = Engine("strata", cmd=lambda: (_ for _ in ()).throw(OSError("nope")))
    with pytest.raises(LocalServerError) as ei: await s.ensure_ready()
    assert type(ei.value) is LocalServerError and s.state == "stopped"


async def test_engine_env_read_per_start(make_strata):
    s = make_strata()
    calls = []
    eng = s._engine
    s._engine = Engine(eng.name, eng.cmd, env=lambda: calls.append(1) or eng.env(),
                       ready_timeout_s=eng.ready_timeout_s, is_ready=eng.is_ready)
    await s.ensure_ready(); await s.request_stop(); await s.ensure_ready()
    assert len(calls) == 2


async def test_default_engine_is_llama_cpp(make):
    s = make()
    assert s._engine.name == "llama.cpp" and s._engine.is_ready is common.is_healthy


# ---- fallback to llama.cpp ---------------------------------------------------------

async def until(pred, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < deadline, "condition never became true"
        await asyncio.sleep(0.05)


@pytest.fixture
async def make_pair(tmp_path):
    """LocalServers whose primary is the fake Strata and whose fallback is the fake
    llama-server, on the same port. cmd/env override the Strata engine's (env is then
    merged over the FAKE_* vars, read at each start)."""
    made: list[tuple[LocalServer, Path]] = []

    def _make(ready_timeout_s: float = 5, cmd=None, env=None, **fake_env: str) -> LocalServer:
        port = free_port()
        run = tmp_path / f"run-{port}.json"
        run.write_text("{}")
        child_file = Path(fake_env.setdefault("FAKE_STRATA_CHILD_PID_FILE",
                                              str(tmp_path / f"child-{port}.pid")))
        strata_cmd = [sys.executable, FAKE_STRATA, "serve", "--profile", str(run),
                      "--host", "127.0.0.1", "--port", str(port)]
        primary = Engine("strata", cmd=cmd or (lambda: strata_cmd),
                         env=lambda: {**fake_env, **(env() if env else {})},
                         ready_timeout_s=ready_timeout_s, is_ready=strata.is_loaded)
        fallback = Engine("llama.cpp", cmd=lambda: [sys.executable, FAKE, "--port", str(port)],
                          env=lambda: dict(fake_env), ready_timeout_s=5)
        s = LocalServer(port=port, idle_timeout_s=0.5,
                        log_path=tmp_path / "logs" / "local-server.log",
                        pid_path=tmp_path / "local-server.pid", stop_grace_s=1,
                        engine=primary, fallback=fallback)
        made.append((s, child_file))
        return s

    yield _make
    for s, child_file in made:
        await s.close()
        assert strata_pids(s.port) == [] and fake_pids(s.port) == []
        child = _child_pid(child_file)
        assert child is None or not _alive(child), f"fake strata child {child} left running"


async def test_crash_at_start_falls_back(make_pair):
    s = make_pair(FAKE_STRATA_MODE="crash")
    assert await s.ensure_ready() is True
    st = s.engine_status
    assert st["configured"] == "strata" and st["in_use"] == "llama.cpp"
    assert st["fallback_reason"].startswith("strata: ")
    assert "exited during load" in st["fallback_reason"]
    assert "engine failed to load" in st["fallback_reason"]  # Strata's log tail
    assert s.last_error is None and fake_pids(s.port) == [s.pid] and strata_pids(s.port) == []


async def test_ready_timeout_falls_back(make_pair):
    s = make_pair(FAKE_STRATA_MODE="never", ready_timeout_s=1)
    assert await s.ensure_ready() is True
    assert s.engine_status["in_use"] == "llama.cpp"
    assert "not ready after 1s" in s.engine_status["fallback_reason"]
    assert strata_pids(s.port) == [] and len(fake_pids(s.port)) == 1


async def test_fallback_serves_concurrent_waiters_once(make_pair):     # Review Focus 1
    s = make_pair(FAKE_STRATA_MODE="crash")
    r = await asyncio.gather(*(s.ensure_ready() for _ in range(3)))
    assert r == [True, True, True] and len(fake_pids(s.port)) == 1
    assert s.engine_status["in_use"] == "llama.cpp"


async def test_exit_after_ready_switches_for_next_start(make_pair, tmp_path, monkeypatch):
    pidf = tmp_path / "child.pid"
    s = make_pair(FAKE_STRATA_MODE="die_after", FAKE_STRATA_DIE_S="0.5",
                  FAKE_STRATA_STUBBORN_CHILD="1", FAKE_STRATA_CHILD_PID_FILE=str(pidf))
    await s.ensure_ready()
    assert s.engine_status["in_use"] == "strata"
    strata_pgid, child = s.pid, int(pidf.read_text())

    # Slow teardown: the dead Strata's group stays for 0.5 s after it is first asked about
    # (as a worker freeing large Metal buffers would).
    real_alive, gone_at = local_server._group_alive, []
    def slow_alive(pgid: int) -> bool:
        if pgid == strata_pgid:
            gone_at or gone_at.append(time.monotonic() + 0.5)
            if time.monotonic() < gone_at[0]:
                return True
        return real_alive(pgid)
    monkeypatch.setattr(local_server, "_group_alive", slow_alive)
    seen_at_spawn = []
    llama_cmd = s._fallback.cmd
    def fallback_cmd() -> list[str]:
        seen_at_spawn.append((slow_alive(strata_pgid), _alive(child)))
        return llama_cmd()
    s._fallback = dataclasses.replace(s._fallback, cmd=fallback_cmd)

    await until(lambda: s.state == "stopped")
    st = s.engine_status
    assert st["in_use"] == "llama.cpp"
    assert st["fallback_reason"].startswith("strata: exited unexpectedly (exit code 1)\n")
    assert "fake strata: crashing" in st["fallback_reason"]
    assert strata_pids(s.port) == []
    await s.ensure_ready()  # at once: the old group is still tearing down
    assert seen_at_spawn == [(False, False)]  # llama.cpp spawned only once it was gone
    assert s.engine_status["in_use"] == "llama.cpp" and fake_pids(s.port) == [s.pid]


async def test_old_group_that_will_not_die_blocks_the_fallback(make_pair, monkeypatch):
    s = make_pair(FAKE_STRATA_MODE="crash")
    with monkeypatch.context() as m:
        m.setattr(local_server, "_group_alive", lambda pgid: True)  # survives SIGKILL
        m.setattr(local_server, "GROUP_KILL_WAIT_S", 0.2)
        with pytest.raises(LocalServerError, match="still running after SIGKILL") as ei:
            await s.ensure_ready()
        assert type(ei.value) is LocalServerError and fake_pids(s.port) == []
        assert "engine failed to load" in str(ei.value)  # the Strata cause is kept
        assert s.engine_status["in_use"] == "llama.cpp"
        with pytest.raises(LocalServerError, match="not starting llama.cpp"):
            await s.ensure_ready()  # still refused while the group is there
        assert fake_pids(s.port) == []
    await s.ensure_ready()  # gone: llama.cpp starts
    assert fake_pids(s.port) == [s.pid]


async def test_requested_stop_does_not_switch(make_pair):
    s = make_pair(); await s.ensure_ready(); await s.request_stop()
    assert s.engine_status == {"configured": "strata", "in_use": "strata",
                               "fallback_reason": None}
    await s.ensure_ready()
    assert strata_pids(s.port) == [s.pid]


async def test_idle_restart_stays_on_fallback(make_pair):
    s = make_pair(FAKE_STRATA_MODE="crash")
    await s.ensure_ready()
    watcher = asyncio.create_task(s.idle_watch())
    try:
        await until(lambda: s.state == "stopped")
    finally:
        watcher.cancel()
    assert fake_pids(s.port) == []
    await s.ensure_ready()
    assert s.engine_status["in_use"] == "llama.cpp"
    assert fake_pids(s.port) == [s.pid] and strata_pids(s.port) == []


async def test_port_in_use_does_not_switch(make_pair):
    s = make_pair()
    srv = start_health_server(s.port)
    try:
        with pytest.raises(LocalServerError, match="already in use") as ei:
            await s.ensure_ready()
    finally:
        srv.shutdown(); srv.server_close()
    assert type(ei.value) is LocalServerError
    assert s.engine_status["in_use"] == "strata" and s.engine_status["fallback_reason"] is None


async def test_both_fail_names_both(make_pair):
    s = make_pair(FAKE_STRATA_MODE="crash", FAKE_OOM="1")
    with pytest.raises(LocalServerError) as ei: await s.ensure_ready()
    msg = str(ei.value)
    assert type(ei.value) is LocalServerError
    assert "strata" in msg and "engine failed to load" in msg   # the Strata cause
    assert "llama.cpp" in msg and "out of memory" in msg        # the llama.cpp cause
    assert s.last_error == msg and s.state == "stopped"
    assert s.engine_status["in_use"] == "llama.cpp"             # sticky
    # The next start tries llama.cpp only (fake llama still fails: no Strata again).
    with pytest.raises(LocalServerError, match="out of memory") as ei2: await s.ensure_ready()
    assert "engine failed to load" not in str(ei2.value)


async def test_missing_profile_path_falls_back(make_pair, tmp_path):   # Review Focus 4
    model = tmp_path / "models" / "trunk40.gguf"

    def strata_cmd() -> list[str]:  # what the real Strata engine's cmd does on a bad profile
        if not model.exists():
            raise EngineError(f"Strata profile path does not exist: {model}")
        return ["true"]

    s = make_pair(cmd=strata_cmd)
    assert await s.ensure_ready() is True
    st = s.engine_status
    assert st["in_use"] == "llama.cpp" and str(model) in st["fallback_reason"]
    assert fake_pids(s.port) == [s.pid]


async def test_key_read_per_start_and_missing_key_not_counted(make_pair, tmp_path):   # Review Focus 5
    key_file, seen = tmp_path / "key", tmp_path / "strata-env"
    s = make_pair(env=lambda: strata.strata_env(key_file), FAKE_STRATA_ENV_FILE=str(seen))
    with pytest.raises(LocalServerError, match="API key file not found") as ei:
        await s.ensure_ready()
    assert type(ei.value) is LocalServerError
    assert s.engine_status["in_use"] == "strata" and s.engine_status["fallback_reason"] is None
    key_file.write_text("sk-first\n")
    await s.ensure_ready()
    assert s.engine_status["in_use"] == "strata" and seen.read_text() == "sk-first"
    await s.request_stop()
    key_file.write_text("sk-second\n")
    await s.ensure_ready()
    assert strata_pids(s.port) == [s.pid] and seen.read_text() == "sk-second"


async def test_no_fallback_configured_raises_as_before(make_strata):
    s = make_strata(FAKE_STRATA_MODE="crash")
    with pytest.raises(EngineError, match="exited during load"): await s.ensure_ready()
    assert s.engine_status == {"configured": "strata", "in_use": "strata",
                               "fallback_reason": None}


async def test_close_cancels_watch_still_waiting_for_the_group(make_strata, monkeypatch):
    s = make_strata(FAKE_STRATA_MODE="die_after", FAKE_STRATA_DIE_S="0.2")
    await s.ensure_ready()
    pgid, watch = s.pid, s._watch_task
    real_alive = local_server._group_alive
    monkeypatch.setattr(local_server, "_group_alive",
                        lambda g: True if g == pgid else real_alive(g))  # slow teardown
    for _ in range(100):
        if s.state == "stopped":
            break
        await asyncio.sleep(0.05)
    assert s.state == "stopped" and not watch.done()  # in its post-exit group wait
    await s.close()
    assert watch.cancelled()
