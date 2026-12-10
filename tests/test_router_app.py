import asyncio
import contextlib
import json
from pathlib import Path

import aiohttp
import pytest

from fake_openai_server import make_fake_app
from router.app import make_app, pick_backend
from router.config import RouterConfig
from router.health import RemoteHealth
from router.local_server import LocalServerError

KEY = "test-key-123"
AUTH = {"Authorization": f"Bearer {KEY}"}
STREAM_BODY = {"model": "m", "stream": True, "messages": [{"role": "user", "content": "hi"}]}


class StubLocal:
    """Stands in for LocalServer: settable ensure_ready failure, real counting lease."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.state = "stopped"
        self.pid = None
        self.in_flight = 0
        self.idle_s = None
        self.last_error = None
        self.engine_status = {"configured": "strata", "in_use": "strata", "fallback_reason": None}
        self.ready_calls = 0
        self.fail: Exception | None = None
        self.during_wait = None  # async callable run as if waiting for a stop

    async def ensure_ready(self, abandon=None) -> bool:
        self.ready_calls += 1
        if self.fail is not None:
            raise self.fail
        if self.during_wait is not None:
            await self.during_wait()
            if abandon is not None and abandon():
                return False
        self.state = "ready"
        return True

    @contextlib.asynccontextmanager
    async def lease(self):
        self.in_flight += 1
        try:
            yield
        finally:
            self.in_flight -= 1


class Router:
    pass


def make_cfg(remote_url: str) -> RouterConfig:
    return RouterConfig(
        router_port=0, remote_url=remote_url, local_port=0, local_preset="long",
        idle_timeout_s=600, health_interval_s=5, health_fails_down=1,
        local_ready_timeout_s=5, key_file=Path("/nonexistent/key"),
        presets_file=Path("/nonexistent/presets"), llama_server=Path("/nonexistent/ls"),
        log_dir=Path("/nonexistent/logs"))


@pytest.fixture
async def router(aiohttp_client, aiohttp_server):
    r = Router()
    r.remote_app = make_fake_app()
    r.local_app = make_fake_app()
    r.remote_server = await aiohttp_server(r.remote_app)
    r.local_server = await aiohttp_server(r.local_app)
    r.remote_up = True

    async def probe():
        return r.remote_up

    r.health = RemoteHealth(str(r.remote_server.make_url("")).rstrip("/"), 5.0, 1, probe=probe)
    r.local = StubLocal(str(r.local_server.make_url("")).rstrip("/"))
    r.cfg = make_cfg(r.health.base_url)

    async def set_remote(up: bool) -> None:
        r.remote_up = up
        await r.health.check()

    r.set_remote = set_remote
    # aiohttp's TestServer always enables handler_cancellation (main() sets it too).
    r.client = await aiohttp_client(make_app(r.cfg, KEY, r.health, r.local))
    yield r
    for app in (r.remote_app, r.local_app):
        for k in ("gate", "hold"):
            if app["cfg"][k] is not None:
                app["cfg"][k].set()
    await r.health.close()


async def read_events(resp, limit=100):
    events = []
    while len(events) < limit:
        line = await resp.content.readline()
        if not line:
            break
        line = line.strip()
        if line.startswith(b"data: "):
            events.append(line[6:].decode())
    return events


def test_pick_backend():
    assert pick_backend("up") == "remote"
    for s in ("down", "unknown", "disabled"):
        assert pick_backend(s) == "local"


async def test_401_without_key(router):
    resp = await router.client.get("/v1/models")
    assert resp.status == 401
    assert (await resp.json())["error"]["code"] == "invalid_api_key"
    resp = await router.client.get("/v1/models", headers={"Authorization": "Bearer wrong"})
    assert resp.status == 401
    assert router.remote_app["hits"] == [] and router.local_app["hits"] == []


async def test_routes_remote_when_up(router):
    resp = await router.client.get("/v1/models", headers=AUTH)
    assert resp.status == 200
    assert resp.headers["X-Router-Backend"] == "remote"
    assert len(router.remote_app["hits"]) == 1
    assert len(router.local_app["hits"]) == 0
    assert router.local.ready_calls == 0


async def test_routes_local_when_down(router):
    await router.set_remote(False)
    resp = await router.client.get("/v1/models?x=1", headers=AUTH)
    assert resp.status == 200
    assert resp.headers["X-Router-Backend"] == "local"
    assert router.local.ready_calls == 1
    assert router.local_app["hits"] == ["GET /v1/models?x=1"]
    assert router.remote_app["hits"] == []
    assert router.local.in_flight == 0


async def test_remote_back_while_waiting_for_stop_routes_remote(router):
    # Chose local while the remote was down; the remote came back (on_up stops local)
    # while this request waited: nothing was sent yet, so it goes to the remote.
    await router.set_remote(False)

    async def remote_returns():
        await router.set_remote(True)

    router.local.during_wait = remote_returns
    resp = await router.client.get("/v1/models", headers=AUTH)
    assert resp.status == 200
    assert resp.headers["X-Router-Backend"] == "remote"
    assert len(router.remote_app["hits"]) == 1 and router.local_app["hits"] == []
    assert router.local.state == "stopped" and router.local.in_flight == 0


async def test_key_replaced_upstream(router):
    resp = await router.client.get("/v1/models", headers=AUTH)
    assert resp.headers["X-Echo-Auth"] == f"Bearer {KEY}"


async def test_stream_passthrough_incremental(router):
    gate = asyncio.Event()
    router.remote_app["cfg"]["gate"] = gate  # upstream holds events 2..5 until released
    resp = await asyncio.wait_for(
        router.client.post("/v1/chat/completions", json=STREAM_BODY, headers=AUTH), timeout=5)
    assert resp.status == 200
    assert resp.headers["Content-Type"].startswith("text/event-stream")
    # The first event must reach the client while the upstream is still blocked.
    first = await asyncio.wait_for(read_events(resp, limit=1), timeout=5)
    assert not gate.is_set()
    assert json.loads(first[0])["choices"][0]["delta"]["content"] == "tok0"
    gate.set()
    rest = await asyncio.wait_for(read_events(resp), timeout=5)
    events = first + rest
    assert events[-1] == "[DONE]"
    assert [json.loads(e)["choices"][0]["delta"]["content"] for e in events[:-1]] == [
        f"tok{i}" for i in range(5)]


async def test_midstream_drop_not_retried(router):
    router.remote_app["cfg"]["drop_after"] = 2
    resp = await router.client.post("/v1/chat/completions", json=STREAM_BODY, headers=AUTH)
    assert resp.status == 200
    try:
        events = await asyncio.wait_for(read_events(resp), timeout=5)
    except aiohttp.ClientPayloadError:
        events = None  # connection closed mid-body: the client sees an error
    assert events is None  # an error, not a stream that looks complete
    assert len(router.remote_app["hits"]) == 1
    assert len(router.local_app["hits"]) == 0
    assert router.local.ready_calls == 0


async def test_silent_remote_before_headers_502_when_it_goes_down(router):
    # The remote vanished without a reset: nothing comes back, ever. Once the health
    # monitor marks it down, the waiting request gets a 502 instead of hanging.
    router.remote_app["cfg"]["hold"] = asyncio.Event()
    req = asyncio.create_task(router.client.get("/v1/models", headers=AUTH))
    await asyncio.sleep(0.2)
    assert not req.done()
    await router.set_remote(False)
    resp = await asyncio.wait_for(req, 5)
    assert resp.status == 502 and resp.headers["X-Router-Backend"] == "remote"
    body = await resp.json()
    assert body["error"]["code"] == "upstream_unreachable"
    assert "went down" in body["error"]["message"]


async def test_silent_remote_mid_stream_cut_off_when_it_goes_down(router):
    router.remote_app["cfg"]["gate"] = asyncio.Event()  # stalls after the first event
    resp = await asyncio.wait_for(
        router.client.post("/v1/chat/completions", json=STREAM_BODY, headers=AUTH), 5)
    first = await asyncio.wait_for(read_events(resp, limit=1), 5)
    assert len(first) == 1
    await router.set_remote(False)
    with pytest.raises(aiohttp.ClientPayloadError):
        await asyncio.wait_for(read_events(resp), 5)


async def test_remote_going_down_leaves_local_requests_alone(router):
    await router.set_remote(False)
    gate = router.local_app["cfg"]["gate"] = asyncio.Event()
    resp = await asyncio.wait_for(
        router.client.post("/v1/chat/completions", json=STREAM_BODY, headers=AUTH), 5)
    assert resp.headers["X-Router-Backend"] == "local"
    await asyncio.wait_for(read_events(resp, limit=1), 5)
    await router.set_remote(True)
    await router.set_remote(False)  # another up -> down while the local stream runs
    gate.set()
    events = await asyncio.wait_for(read_events(resp), 5)
    assert events[-1] == "[DONE]"


async def test_connect_error_502(router):
    await router.remote_server.close()  # health still says "up"; nothing listening
    resp = await router.client.get("/v1/models", headers=AUTH)
    assert resp.status == 502
    body = await resp.json()
    assert body["error"]["code"] == "upstream_unreachable"
    assert body["error"]["type"] == "router_error"
    assert resp.headers["X-Router-Backend"] == "remote"
    assert router.local.ready_calls == 0


async def test_local_unavailable_503(router):
    await router.set_remote(False)
    router.local.fail = LocalServerError("model file not found: X.gguf")
    resp = await router.client.get("/v1/models", headers=AUTH)
    assert resp.status == 503
    body = await resp.json()
    assert body["error"]["code"] == "local_unavailable"
    assert "X.gguf" in body["error"]["message"]
    assert router.local.in_flight == 0
    assert router.local_app["hits"] == []


async def test_client_disconnect_releases_lease(router):
    await router.set_remote(False)
    gate = asyncio.Event()
    router.local_app["cfg"]["gate"] = gate  # upstream never finishes on its own
    resp = await asyncio.wait_for(
        router.client.post("/v1/chat/completions", json=STREAM_BODY, headers=AUTH), timeout=5)
    assert resp.headers["X-Router-Backend"] == "local"
    await asyncio.wait_for(read_events(resp, limit=1), timeout=5)
    assert router.local.in_flight == 1
    resp.close()
    for _ in range(100):
        if router.local.in_flight == 0:
            break
        await asyncio.sleep(0.01)
    assert router.local.in_flight == 0
    assert not gate.is_set()


async def test_status_json(router):
    resp = await router.client.get("/router/status")
    assert resp.status == 200
    s = await resp.json()
    assert set(s) == {"remote", "local", "routing_to", "problem"}
    assert s["problem"] is None
    assert set(s["remote"]) == {"url", "state", "last_check", "last_ok"}
    assert set(s["local"]) == {"state", "preset", "pid", "in_flight", "idle_s", "last_error",
                               "problem", "engine"}
    assert s["remote"]["url"] == router.cfg.remote_url
    assert s["local"]["preset"] == "long"
    assert s["routing_to"] == pick_backend(router.health.state)
    await router.set_remote(False)
    s = await (await router.client.get("/router/status")).json()
    assert s["remote"]["state"] == "down" and s["routing_to"] == "local"
    await router.set_remote(True)
    s = await (await router.client.get("/router/status")).json()
    assert s["remote"]["state"] == "up" and s["routing_to"] == "remote"
    assert s["remote"]["last_ok"] is not None


async def test_health_no_key(router):
    resp = await router.client.get("/health")
    assert resp.status == 200
    assert await resp.json() == {"status": "ok"}


async def test_large_body_forwarded(router):
    pad = "A" * (5 * 1024 * 1024)
    body = json.dumps({"model": "m", "messages": [{"role": "user", "content": pad}]}).encode()
    resp = await router.client.post("/v1/chat/completions", data=body,
                                    headers={**AUTH, "Content-Type": "application/json"})
    assert resp.status == 200
    assert resp.headers["X-Echo-Len"] == str(len(body))


@pytest.mark.parametrize("code", [400, 401, 404])
async def test_upstream_4xx_passed_through(router, code):
    resp = await router.client.get("/v1/models", headers={**AUTH, "X-Fake-Status": str(code)})
    assert resp.status == code
    assert resp.headers["X-Router-Backend"] == "remote"
    body = await resp.json()
    assert body == {"error": {"message": f"fake upstream error {code}", "type": "fake",
                              "code": code}}


# ---- entry point -------------------------------------------------------------------

import router.__main__ as entry  # noqa: E402
from router.engines import EngineError, make_engines  # noqa: E402
from router.presets import MacPreset, check_files, local_problem  # noqa: E402


def _preset(tmp_path, model=True, mmproj=True):
    m, mm = tmp_path / "model.gguf", tmp_path / "mmproj.gguf"
    if model:
        m.write_text("x")
    if mmproj:
        mm.write_text("x")
    return MacPreset("long", m, mm, "gpu", 4096, "q8_0", 0)


def _files_cfg(tmp_path, llama=True, key=True):
    ls, kf = tmp_path / "llama-server", tmp_path / "key"
    if llama:
        ls.write_text("x")
    if key:
        kf.write_text(KEY + "\n")
    cfg = make_cfg("")
    return RouterConfig(**{**cfg.__dict__, "llama_server": ls, "key_file": kf,
                           "log_dir": tmp_path / "logs"})


@pytest.mark.parametrize("missing,name", [
    ({"llama": False, "model": False}, "llama-server"), ({"model": False, "mmproj": False}, "model"),
    ({"mmproj": False, "key": False}, "mmproj"), ({"key": False}, "API key")])
def test_check_files_names_first_missing(tmp_path, missing, name):
    p = _preset(tmp_path, model=missing.get("model", True), mmproj=missing.get("mmproj", True))
    cfg = _files_cfg(tmp_path, llama=missing.get("llama", True), key=missing.get("key", True))
    with pytest.raises(FileNotFoundError, match=name):
        check_files(p, cfg)


def test_check_files_ok(tmp_path):
    p = _preset(tmp_path)
    assert check_files(p, _files_cfg(tmp_path)) is p


def test_main_bad_config_exits_2(monkeypatch, capsys):
    def bad():
        raise ValueError("ROUTER_PORT='x' is not a valid int")
    monkeypatch.setattr(entry, "load_config", bad)
    monkeypatch.setattr(entry.web, "run_app", lambda *a, **k: pytest.fail("must not run"))
    assert entry.main([]) == 2
    assert "ROUTER_PORT" in capsys.readouterr().err


def test_main_missing_key_still_runs(tmp_path, monkeypatch, caplog):
    cfg = _files_cfg(tmp_path, key=False)
    monkeypatch.setattr(entry, "load_config", lambda: cfg)
    ran = {}
    monkeypatch.setattr(entry.web, "run_app", lambda app, **k: ran.update(app=app, **k))
    assert entry.main([]) == 0
    assert "app" in ran
    assert str(cfg.key_file) in caplog.text


async def test_missing_key_503_until_key_created(router, aiohttp_client, tmp_path):
    key_file = tmp_path / "key"
    cfg = RouterConfig(**{**router.cfg.__dict__, "key_file": key_file})
    client = await aiohttp_client(make_app(cfg, None, router.health, router.local))
    assert (await client.get("/health")).status == 200
    s = await (await client.get("/router/status")).json()
    assert "API key file" in s["problem"] and str(key_file) in s["problem"]
    resp = await client.get("/v1/models", headers=AUTH)
    assert resp.status == 503
    err = (await resp.json())["error"]
    assert err["code"] == "router_misconfigured" and str(key_file) in err["message"]
    assert router.remote_app["hits"] == [] and router.local_app["hits"] == []
    assert router.local.ready_calls == 0
    key_file.write_text(KEY + "\n")  # creating the key fixes it without a restart
    resp = await client.get("/v1/models", headers=AUTH)
    assert resp.status == 200 and resp.headers["X-Router-Backend"] == "remote"
    assert (await client.get("/v1/models")).status == 401
    s = await (await client.get("/router/status")).json()
    assert s["problem"] is None


async def test_main_runs_app_and_cleans_up(tmp_path, monkeypatch, caplog):
    cfg = _files_cfg(tmp_path)
    monkeypatch.setattr(entry, "load_config", lambda: cfg)
    ran = {}
    monkeypatch.setattr(entry.web, "run_app", lambda app, **k: ran.update(app=app, **k))
    assert entry.main([]) == 0
    assert ran["host"] == "127.0.0.1" and ran["port"] == cfg.router_port
    assert ran["handler_cancellation"] is True
    # well under launchd's ExitTimeOut, so the local server is stopped before SIGKILL
    assert ran["shutdown_timeout"] == 5
    assert "REMOTE_URL is not set" in caplog.text
    app = ran["app"]
    app.freeze()
    await app.startup()  # starts the health and idle-watch tasks
    await asyncio.sleep(0)
    await app.cleanup()  # cancels them, closes local, health, then the session


def _run_main(tmp_path, monkeypatch, cfg=None):
    cfg = cfg or _files_cfg(tmp_path)
    monkeypatch.setattr(entry, "load_config", lambda: cfg)
    ran = {}
    monkeypatch.setattr(entry.web, "run_app", lambda app, **k: ran.update(app=app, **k))
    assert entry.main([]) == 0
    ran["app"].freeze()
    return ran["app"]


async def test_shutdown_stops_local_before_handler_wait(tmp_path, monkeypatch):
    # aiohttp waits for running handlers (shutdown_timeout) between on_shutdown and the
    # cleanup contexts; the local server must already be stopped by then.
    closed = []
    real_close = entry.LocalServer.close

    async def spy_close(self):
        closed.append(1)
        await real_close(self)

    monkeypatch.setattr(entry.LocalServer, "close", spy_close)
    app = _run_main(tmp_path, monkeypatch)
    await app.startup()
    await asyncio.sleep(0)
    await app.shutdown()
    assert closed == [1]
    await app.cleanup()  # idempotent: does not close again
    assert closed == [1]


async def test_startup_reaps_pidfile_orphan(tmp_path, monkeypatch):
    import subprocess
    import sys
    from test_router_local import FAKE, fake_pids, free_port, wait_healthy
    cfg = _files_cfg(tmp_path)
    port = free_port()
    cmd = [sys.executable, FAKE, "--port", str(port)]
    orphan = subprocess.Popen(cmd, start_new_session=True)
    try:
        wait_healthy(f"http://127.0.0.1:{port}")
        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        (cfg.log_dir / "local-server.pid").write_text(f"{orphan.pid}\n{' '.join(cmd)}\n")
        app = _run_main(tmp_path, monkeypatch, cfg)
        await app.startup()
        try:
            assert orphan.wait(5) is not None
            assert fake_pids(port) == []
            assert not (cfg.log_dir / "local-server.pid").exists()
        finally:
            await app.shutdown()
            await app.cleanup()
    finally:
        if orphan.poll() is None:
            orphan.kill(); orphan.wait()


def _presets_file(tmp_path, preset):
    presets = tmp_path / "presets.env"
    presets.write_text(f"MODEL={preset.model}\nMMPROJ={preset.mmproj}\nENGRAM=gpu\n"
                       "LONG_CTX=4096\nLONG_KV=q8_0\nLONG_MTP_N=0\n")
    return presets


def test_make_engines_strata_default(tmp_path):
    p, f = make_engines(_files_cfg(tmp_path))
    assert (p.name, f.name) == ("strata", "llama.cpp") and p.ready_timeout_s == 300.0
    assert f.ready_timeout_s == _files_cfg(tmp_path).local_ready_timeout_s


def test_make_engines_llama_only(tmp_path):
    cfg = RouterConfig(**{**_files_cfg(tmp_path).__dict__, "local_engine": "llama.cpp"})
    p, f = make_engines(cfg)
    assert p.name == "llama.cpp" and f is None


def test_strata_cmd_raises_engine_error_on_problem(tmp_path):
    cfg = RouterConfig(**{**_files_cfg(tmp_path).__dict__,
                          "strata_bin": tmp_path / "nope" / "strata"})
    p, _ = make_engines(cfg)
    with pytest.raises(EngineError, match="strata not found"):
        p.cmd()


def test_strata_cmd_writes_run_profile_and_env_has_key(tmp_path):
    preset = _preset(tmp_path)
    sbin, prof = tmp_path / "strata", tmp_path / "strata.json"
    sbin.write_text("x")
    prof.write_text(json.dumps({"strata_version": "v1", "args": ["--max-context", "1"]}))
    cfg = RouterConfig(**{**_files_cfg(tmp_path).__dict__, "strata_bin": sbin,
                          "strata_profile": prof, "presets_file": _presets_file(tmp_path, preset),
                          "local_preset": "long"})
    p, _ = make_engines(cfg)
    cmd = p.cmd()
    run = cfg.log_dir / "strata-run.json"
    assert str(run) in cmd and KEY not in " ".join(cmd)
    assert json.loads(run.read_text())["args"] == ["--max-context", "4096"]
    assert p.env() == {"STRATA_API_KEY": KEY}


def test_strata_env_missing_key_is_not_an_engine_error(tmp_path):
    cfg = RouterConfig(**{**_files_cfg(tmp_path, key=False).__dict__})
    p, _ = make_engines(cfg)
    with pytest.raises(LocalServerError) as ei:
        p.env()
    assert not isinstance(ei.value, EngineError)


async def test_status_has_engine_block(router, aiohttp_client):
    client = await aiohttp_client(make_app(make_cfg(""), KEY, router.health, router.local))
    s = await (await client.get("/router/status")).json()
    assert set(s["local"]["engine"]) == {"configured", "in_use", "fallback_reason"}


def test_local_problem_reports_strata_then_falls_back(tmp_path):
    cfg = RouterConfig(**{**_files_cfg(tmp_path).__dict__,
                          "strata_bin": tmp_path / "strata", "strata_profile": tmp_path / "p.json",
                          "presets_file": _presets_file(tmp_path, _preset(tmp_path))})
    (tmp_path / "strata").write_text("x")
    assert local_problem(cfg) == (f"Strata profile not found: {tmp_path / 'p.json'} "
                                  "(run scripts/setup_mac.sh) (falls back to llama.cpp)")


async def test_status_shows_missing_local_files(router, aiohttp_client, tmp_path):
    p = _preset(tmp_path, mmproj=False)
    presets = tmp_path / "presets.env"
    presets.write_text(f"MODEL={p.model}\nMMPROJ={p.mmproj}\nENGRAM=gpu\n"
                       "LONG_CTX=4096\nLONG_KV=q8_0\nLONG_MTP_N=0\n")
    cfg = RouterConfig(**{**_files_cfg(tmp_path, llama=False).__dict__,
                          "presets_file": presets, "local_preset": "long",
                          "local_engine": "llama.cpp"})
    client = await aiohttp_client(make_app(cfg, KEY, router.health, router.local))
    s = await (await client.get("/router/status")).json()
    assert "llama-server not found" in s["local"]["problem"]
    (tmp_path / "llama-server").write_text("x")
    s = await (await client.get("/router/status")).json()
    assert "mmproj file not found" in s["local"]["problem"]
    p.mmproj.write_text("x")
    s = await (await client.get("/router/status")).json()
    assert s["local"]["problem"] is None
    assert s["problem"] is None


def test_main_wires_flapping_protection(tmp_path, monkeypatch):
    made = {}

    class SpyHealth(RemoteHealth):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            made["health"] = self

    monkeypatch.setattr(entry, "RemoteHealth", SpyHealth)
    cfg = RouterConfig(**{**_files_cfg(tmp_path).__dict__, "health_up_confirm": 4,
                          "local_drain_timeout_s": 7.0})
    app = _run_main(tmp_path, monkeypatch, cfg)
    h = made["health"]
    assert h.up_confirm == 4
    stops = [fn for fn in h._down_listeners if getattr(fn, "__name__", "") == "cancel_stop"]
    assert len(stops) == 1
    local = stops[0].__self__  # the bound LocalServer.cancel_stop
    assert local.drain_timeout_s == 7.0
    # on_up stops the local server only if the remote is still up by then.
    seen = []

    async def spy_stop(still_wanted=None):
        seen.append(still_wanted)

    monkeypatch.setattr(local, "request_stop", spy_stop)
    asyncio.run(h.on_up())
    (still_wanted,) = seen
    h.state = "up"; assert still_wanted() is True
    h.state = "down"; assert still_wanted() is False
    assert len(h._down_listeners) == 2  # and the app's abort of in-flight remote requests
    assert app is not None


@pytest.mark.parametrize("profile", ["{not json", json.dumps({"strata_version": "v1",
                                                              "args": ["--foo", "1"]})])
async def test_broken_strata_profile_falls_back_through_real_engines(tmp_path, profile):
    """The real make_engines strata cmd and a real LocalServer: a Strata binary outside
    the terminal/<v>/bin layout and a broken profile must end on llama.cpp, not a 503."""
    import os
    import sys

    from router.local_server import LocalServer
    from test_router_local import FAKE, _alive, free_port

    preset = _preset(tmp_path)
    sbin, prof = tmp_path / "strata", tmp_path / "strata.json"
    sbin.write_text("#!/bin/sh\nexit 1\n")
    prof.write_text(profile)
    files_cfg = _files_cfg(tmp_path)
    ls = files_cfg.llama_server  # runs the fake llama-server with the real argv
    ls.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    os.chmod(ls, 0o755)
    port = free_port()
    cfg = RouterConfig(**{**files_cfg.__dict__, "strata_bin": sbin,
                          "strata_profile": prof, "local_port": port,
                          "presets_file": _presets_file(tmp_path, preset),
                          "local_preset": "long"})
    engine, fallback = make_engines(cfg)
    s = LocalServer(port=port, idle_timeout_s=60, log_path=tmp_path / "logs" / "local.log",
                    pid_path=tmp_path / "local.pid", stop_grace_s=1,
                    engine=engine, fallback=fallback)
    try:
        assert await s.ensure_ready() is True
        st = s.engine_status
        assert st["configured"] == "strata" and st["in_use"] == "llama.cpp"
        assert st["fallback_reason"].startswith("strata: ")
        assert "Strata profile" in st["fallback_reason"]
        pid = s.pid
    finally:
        await s.close()
    assert not _alive(pid)


def test_local_problem_reports_strata_and_llama_problems(tmp_path):
    cfg = RouterConfig(**{**_files_cfg(tmp_path, llama=False).__dict__,
                          "strata_bin": tmp_path / "nope",
                          "presets_file": _presets_file(tmp_path, _preset(tmp_path))})
    assert local_problem(cfg) == (
        f"strata not found: {tmp_path / 'nope'} (falls back to llama.cpp); "
        f"llama.cpp: llama-server not found: {tmp_path / 'llama-server'}")
