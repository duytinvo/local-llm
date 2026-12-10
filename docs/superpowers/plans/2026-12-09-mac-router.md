# Mac Server + Router (1b) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A router at `127.0.0.1:8080/v1` on the Mac that forwards to the 3090 when it is healthy and otherwise to a local llama.cpp Metal server it starts on demand, plus Mac setup, tuning, and benchmarks.

**Architecture:** A Python `router/` package on asyncio + aiohttp: a remote health monitor, a local llama-server lifecycle manager (single-flight start, lease counting, idle/drain stop), and a streaming reverse proxy that picks the backend at request start and never retries. Mac presets mirror the 3090's names; `scripts/tune_mac.py` benchmarks quant × MTP × engram with the existing `bench/` harness.

**Tech Stack:** Python 3.12 (uv-managed arm64, `.venv`), aiohttp, pytest + pytest-aiohttp, llama.cpp (Metal), launchd, bash 3.2.

**Spec:** `docs/superpowers/specs/2026-12-09-mac-router-design.md`

## Global Constraints

- Apple silicon only: no Rosetta. Never call `/usr/local/bin/*` (x86 brew, old uv). Python is `.venv/bin/python` (3.12, arm64).
- `git` is `/Library/Developer/CommandLineTools/usr/bin/git` until Xcode is fixed; commit commands below write `git` for it.
- Any shell script must run under macOS `/bin/bash` 3.2: no `${x^^}`, `${x,,}`, `declare -A`, `mapfile`/`readarray`, `{fd}>` redirections, `wait -n`.
- Router binds `127.0.0.1` only. Local llama-server binds `127.0.0.1:LOCAL_PORT` only.
- Defaults (spec): `ROUTER_PORT=8080`, `LOCAL_PORT=8081`, `LOCAL_PRESET=long`, `IDLE_TIMEOUT_S=600`, `HEALTH_INTERVAL_S=5`, `HEALTH_FAILS_DOWN=2`, `LOCAL_READY_TIMEOUT_S=180`, health probe timeout 3 s, upstream connect timeout 10 s, no read timeout, SIGKILL 15 s after SIGTERM, stale-health threshold `3 × HEALTH_INTERVAL_S`, `GPU_WIRED_LIMIT_MB=57344`.
- API key file `~/.config/local-llm/key` (0600), dir 0700; env `LLM_KEY_FILE` overrides (as `common.KEY_PATH`).
- Failure during a request is passed to the app; the router never retries or re-routes a sent request.
- Error bodies are OpenAI-style: `{"error": {"message": str, "type": "router_error", "code": str}}`.
- Benchmarks hit a backend directly, never the router. Results go to `bench/results/results.jsonl` with `engine="llama.cpp-metal"`.
- Setup never runs `sudo`; it prints the commands.
- Existing Linux-only tests (`tests/test_serve.py`, and `tests/test_tune.py` cases that run `serve.sh`) are skipped on macOS with reason `"serve.sh needs bash 5 (Linux only)"`.

## Review Focus

- Large request bodies (base64 images, 100K-token prompts, several MB): forwarded intact, not 413 (aiohttp's default limit is 1 MiB). Test in Task 6.
- App disconnects while waiting on a cold start: the start continues for other waiters and the lease is not leaked. Test in Task 4.
- Request arrives while the local server is draining/stopping and the 3090 is down: waits for the stop, then starts fresh, instead of erroring or hitting a dying process. Test in Task 4.
- Upstream 4xx (401, 404, 400 on a bad request): passed through unchanged, not turned into 502/503. Test in Task 6.
- Router crashed and launchd restarted it while its own llama-server still holds `LOCAL_PORT`: the orphan is recognised from the pidfile and stopped, while an unknown process on the port still gets a clear 503. Test in Task 4.

---

### Task 1: Mac test baseline and dependencies

**Files:**
- Modify: `requirements.txt`, `pytest.ini`, `.gitignore`, `tests/test_serve.py`, `tests/test_tune.py`

**Interfaces:**
- Produces: async tests work with `asyncio_mode = auto` and the `aiohttp_client` / `aiohttp_server` fixtures from pytest-aiohttp.

- [ ] **Step 1: Add dependencies**

Append to `requirements.txt`: `aiohttp>=3.10`, `pytest-aiohttp>=1.0`. Add `asyncio_mode = auto` to `[pytest]` in `pytest.ini`. Add `config/router.local.env` and `config/client.*.env` to `.gitignore` (keep `config/client.env` tracked).

- [ ] **Step 2: Install**

Run: `uv pip install --python .venv/bin/python -r requirements.txt`
Expected: aiohttp and pytest-aiohttp installed.

- [ ] **Step 3: Skip Linux-only tests on macOS**

Module-level `pytestmark = pytest.mark.skipif(sys.platform == "darwin", reason="serve.sh needs bash 5 (Linux only)")` in `tests/test_serve.py`; in `tests/test_tune.py` apply the same marker only to tests that invoke `serve.sh` (find them by the failures below).

- [ ] **Step 4: Verify**

Run: `.venv/bin/pytest -q`
Expected: 0 failed; the 16 previously failing tests reported as skipped with that reason.

- [ ] **Step 5: Commit**

```bash
git add requirements.txt pytest.ini .gitignore tests/test_serve.py tests/test_tune.py
git commit -m "chore: aiohttp deps, skip Linux-only serve.sh tests on macOS"
```

### Task 2: Per-machine thinking-off field

**Files:**
- Modify: `scripts/common.py`, `scripts/detect_thinking.py`
- Test: `tests/test_common.py`

**Interfaces:**
- Produces: `common.client_env_path(config_dir: Path = ROOT / "config", host: str | None = None) -> Path` returns `config_dir / f"client.{short}.env"` where `short = (host or socket.gethostname()).split(".")[0]`. `common.thinking_off_body(path: Path | None = None) -> dict`: with `path=None`, reads `client_env_path()` if it exists, else `CLIENT_ENV`; `{}` if neither. `detect_thinking.main()` writes `client_env_path()`.

- [ ] **Step 1: Write the failing tests**

```python
def test_client_env_path_uses_short_hostname(tmp_path):
    assert common.client_env_path(tmp_path, "MacBook-Pro.local") == tmp_path / "client.MacBook-Pro.env"

def test_thinking_off_prefers_host_file(tmp_path, monkeypatch):
    (tmp_path / "client.env").write_text('THINKING_OFF_JSON={"a":1}\n')
    (tmp_path / "client.h.env").write_text('THINKING_OFF_JSON={"b":2}\n')
    monkeypatch.setattr(common, "CLIENT_ENV", tmp_path / "client.env")
    monkeypatch.setattr(common, "client_env_path", lambda *a, **k: tmp_path / "client.h.env")
    assert common.thinking_off_body() == {"b": 2}

def test_thinking_off_falls_back_to_shared(tmp_path, monkeypatch):
    (tmp_path / "client.env").write_text('THINKING_OFF_JSON={"a":1}\n')
    monkeypatch.setattr(common, "CLIENT_ENV", tmp_path / "client.env")
    monkeypatch.setattr(common, "client_env_path", lambda *a, **k: tmp_path / "missing.env")
    assert common.thinking_off_body() == {"a": 1}
```

Existing callers passing an explicit `path` keep their behaviour.

- [ ] **Step 2: Run to verify failure**

Run: `.venv/bin/pytest tests/test_common.py -v`
Expected: FAIL (`client_env_path` not defined).

- [ ] **Step 3: Implement** the two functions in `scripts/common.py` and switch `detect_thinking.py`'s write target and messages to `client_env_path()`.

- [ ] **Step 4: Run** `.venv/bin/pytest -q` — Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/common.py scripts/detect_thinking.py tests/test_common.py
git commit -m "feat: per-machine thinking-off client env"
```

### Task 3: Mac presets and router config

**Files:**
- Create: `router/__init__.py` (empty), `router/presets.py`, `router/config.py`, `config/presets.mac.env`, `config/router.env`
- Test: `tests/test_router_config.py`

**Interfaces:**
- Produces:
  - `router.presets.PresetError(ValueError)`
  - `@dataclass(frozen=True) MacPreset(name: str, model: Path, mmproj: Path, engram: str, ctx: int, kv: str, mtp_n: int)`
  - `load_preset(path: Path, name: str, root: Path = ROOT) -> MacPreset` — `name ∈ {"fast","long","max"}`; relative paths resolved against `root`; `engram ∈ {"gpu","cpu"}`; ints non-negative; raises `PresetError` naming the bad key. Does **not** check files exist.
  - `build_args(p: MacPreset, port: int, key_file: Path) -> list[str]` (no binary).
  - `router.config.RouterConfig` frozen dataclass: `router_port: int, remote_url: str, local_port: int, local_preset: str, idle_timeout_s: float, health_interval_s: float, health_fails_down: int, local_ready_timeout_s: float, key_file: Path, presets_file: Path, llama_server: Path, log_dir: Path`.
  - `load_config(env_file: Path = ROOT/"config/router.env", local_file: Path = ROOT/"config/router.local.env", environ: Mapping[str, str] = os.environ) -> RouterConfig` — precedence environ > local file > env file > defaults; `remote_url` normalised by stripping trailing `/` and a trailing `/v1`; `LLAMA_SERVER` default `ROOT/llama.cpp/build/bin/llama-server`, `LLM_KEY_FILE` default `common.KEY_PATH`, `presets_file` default `ROOT/config/presets.mac.env`, `log_dir` `ROOT/logs`.

- [ ] **Step 1: Write the failing tests**

```python
P = ("MODEL=models/q/m-00001-of-00002.gguf\nMMPROJ=models/q/mmproj-F16.gguf\nENGRAM=cpu\n"
     "FAST_CTX=32768\nFAST_KV=q8_0\nFAST_MTP_N=0\n"
     "LONG_CTX=131072\nLONG_KV=q8_0\nLONG_MTP_N=2\n"
     "MAX_CTX=196608\nMAX_KV=q8_0\nMAX_MTP_N=1\n")

def test_load_preset_long(tmp_path):
    f = tmp_path / "p.env"; f.write_text(P)
    p = load_preset(f, "long", root=tmp_path)
    assert (p.ctx, p.kv, p.mtp_n, p.engram) == (131072, "q8_0", 2, "cpu")
    assert p.model == tmp_path / "models/q/m-00001-of-00002.gguf"

def test_build_args_mtp_and_engram_cpu(tmp_path):
    f = tmp_path / "p.env"; f.write_text(P)
    a = build_args(load_preset(f, "long", root=tmp_path), 8081, Path("/k"))
    assert a[a.index("-c") + 1] == "131072" and a[a.index("--port") + 1] == "8081"
    assert a[a.index("--host") + 1] == "127.0.0.1"
    assert a[a.index("--spec-type") + 1] == "draft-mtp" and a[a.index("--spec-draft-n-max") + 1] == "2"
    assert a[a.index("-ot") + 1] == "per_layer_token_embd=CPU" and a[a.index("-lm") + 1] == "none"
    assert a[a.index("--lazy-mode") + 1] == "off"
    for flag in ("-ngl", "-fa", "--jinja", "--metrics", "--api-key-file", "--mmproj"):
        assert flag in a

def test_build_args_fast_gpu_no_mtp(tmp_path):
    f = tmp_path / "p.env"; f.write_text(P.replace("ENGRAM=cpu", "ENGRAM=gpu"))
    a = build_args(load_preset(f, "fast", root=tmp_path), 8081, Path("/k"))
    assert "--spec-type" not in a and "-ot" not in a and "-lm" not in a and "--no-mmap" not in a

@pytest.mark.parametrize("bad", ["LONG_CTX=-1", "ENGRAM=ram", "LONG_KV="])
def test_load_preset_rejects(tmp_path, bad):
    key = bad.split("=")[0]
    f = tmp_path / "p.env"; f.write_text(re.sub(rf"^{key}=.*$", bad, P, flags=re.M))
    with pytest.raises(PresetError, match=key):
        load_preset(f, "long", root=tmp_path)

def test_unknown_preset_name(tmp_path):
    f = tmp_path / "p.env"; f.write_text(P)
    with pytest.raises(PresetError, match="huge"):
        load_preset(f, "huge", root=tmp_path)

def test_config_precedence_and_url_normalisation(tmp_path):
    (tmp_path / "r.env").write_text("IDLE_TIMEOUT_S=600\nLOCAL_PRESET=long\n")
    (tmp_path / "r.local.env").write_text("REMOTE_URL=https://box.tail.ts.net/v1/\nLOCAL_PRESET=max\n")
    c = load_config(tmp_path / "r.env", tmp_path / "r.local.env", {"IDLE_TIMEOUT_S": "30"})
    assert c.remote_url == "https://box.tail.ts.net"
    assert (c.local_preset, c.idle_timeout_s, c.router_port, c.local_port) == ("max", 30.0, 8080, 8081)

def test_config_missing_files_gives_defaults(tmp_path):
    c = load_config(tmp_path / "none", tmp_path / "none2", {})
    assert c.remote_url == "" and c.health_interval_s == 5 and c.local_ready_timeout_s == 180
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_router_config.py -v` — Expected: FAIL (module not found).

- [ ] **Step 3: Implement** `router/presets.py` and `router/config.py` (use `common.parse_env`; import `common` via `sys.path` insert of `ROOT/"scripts"` in `router/__init__.py` so `python -m router` works outside pytest). `build_args` emits, in order: `-m MODEL --mmproj MMPROJ -ngl 99 -c CTX -ctk KV -ctv KV -fa on --jinja --temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.0 --host 127.0.0.1 --port PORT --api-key-file KEY --metrics`, then `--spec-type draft-mtp --spec-draft-n-max N` if `mtp_n > 0`, then `-ot per_layer_token_embd=CPU -lm none` if `engram == "cpu"` (`-lm none` replaces `--no-mmap`, which llama.cpp removed in #28334), then `--lazy-mode off` always (its default streams tensors over 4 GiB from disk).

- [ ] **Step 4: Create config files**

`config/presets.mac.env`: header comment "Rewritten by scripts/tune_mac.py"; `MODEL=models/qwen4-35b-a3b/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf`, `MMPROJ=models/qwen4-35b-a3b/mmproj-F16.gguf`, `ENGRAM=gpu`, CTX 32768/131072/196608, KV `q8_0` ×3, `MTP_N=2` ×3 (placeholder until tuned).
`config/router.env`: every key from the spec's config table with its default, and `REMOTE_URL=` empty with a comment pointing to `config/router.local.env`.

- [ ] **Step 5: Run** `.venv/bin/pytest -q` — Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add router/ config/presets.mac.env config/router.env tests/test_router_config.py
git commit -m "feat(router): Mac presets, llama-server args, router config"
```

### Task 4: Local server lifecycle

**Files:**
- Create: `router/local_server.py`
- Modify: `tests/fake_llama_server.py` (add `FAKE_DIE_AFTER`)
- Test: `tests/test_router_local.py`

**Interfaces:**
- Consumes: nothing from Task 3 directly (the command comes from a factory).
- Produces:
  - `LocalServerError(Exception)` — message is user-facing (goes into the 503 body).
  - `LocalServer(cmd_factory: Callable[[], list[str]], port: int, ready_timeout_s: float, idle_timeout_s: float, log_path: Path, pid_path: Path, stop_grace_s: float = 15.0, env: dict[str, str] | None = None)`
  - properties: `state: Literal["stopped","starting","ready","stopping"]`, `pid: int | None`, `in_flight: int`, `idle_s: float | None`, `last_error: str | None`, `base_url: str` (`http://127.0.0.1:{port}`)
  - `async ensure_ready() -> None` — single-flight; raises `LocalServerError`.
  - `lease() -> AsyncContextManager[None]` — counts in-flight, updates last-used on exit.
  - `async request_stop() -> None` — wait for `in_flight == 0`, then stop. No-op if stopped.
  - `async idle_watch() -> None` — forever: if ready, `in_flight == 0`, and idle ≥ `idle_timeout_s`, stop. Poll every `min(5, idle_timeout_s/4)` s.
  - `async close() -> None` — stop now (router shutdown), no drain.

Behaviour (spec "Local server launcher"):
- Start: call `cmd_factory()` (its exceptions become `LocalServerError(str(e))`). Pidfile check: if `pid_path` holds `pid\ncommand` and that pid is alive with `ps -o command= -p pid` equal to the stored command, SIGTERM it (SIGKILL after `stop_grace_s`) — our orphan. Then if something still answers on the port, raise `LocalServerError(f"port {port} already in use by another process")`. Rotate `log_path` → `log_path.with_suffix(".log.1")`; spawn with stdout+stderr to the log, `start_new_session=True`; write pidfile; poll `/health` every 0.5 s up to `ready_timeout_s`. On process exit or timeout: kill it, `state="stopped"`, `last_error` = cause + last 20 log lines, raise.
- The start runs in a task shielded from waiter cancellation (`asyncio.shield`), so one cancelled waiter doesn't cancel it.
- `ensure_ready` while `stopping`: await the stop, then start.
- Process exits while ready: a watcher task sets `state="stopped"` and `last_error`; next `ensure_ready` restarts.
- Stop: SIGTERM the process group, wait `stop_grace_s`, SIGKILL; remove pidfile.

- [ ] **Step 1: Extend the fake** — `tests/fake_llama_server.py`: if `FAKE_DIE_AFTER` is set, `os._exit(1)` that many seconds after it starts serving.

- [ ] **Step 2: Write the failing tests** (fixture `make(tmp_path, **env)` builds a `LocalServer` whose factory returns `[sys.executable, FAKE, "--port", str(port)]` on a free port, with `ready_timeout_s=5, idle_timeout_s=0.5, stop_grace_s=1`)

```python
async def test_start_ready_and_stop(make):
    s = make(); await s.ensure_ready()
    assert s.state == "ready" and s.pid and common.is_healthy(s.base_url)
    await s.request_stop(); assert s.state == "stopped" and not s.pid_path.exists()

async def test_single_flight(make):
    s = make(FAKE_LOAD_DELAY="0.5")
    await asyncio.gather(*(s.ensure_ready() for _ in range(5)))
    assert len(fake_pids()) == 1          # helper: pids of fake_llama_server processes on s.port

async def test_load_failure_reports_log(make):
    s = make(FAKE_OOM="1")
    with pytest.raises(LocalServerError, match="out of memory"): await s.ensure_ready()
    assert s.state == "stopped" and "out of memory" in s.last_error

async def test_ready_timeout(make):
    s = make(FAKE_LOAD_DELAY="10"); s.ready_timeout_s = 0.5
    with pytest.raises(LocalServerError, match="not ready"): await s.ensure_ready()
    assert s.state == "stopped"

async def test_factory_error_is_local_error(make):
    s = make(); s.cmd_factory = lambda: (_ for _ in ()).throw(FileNotFoundError("model file not found: /m.gguf"))
    with pytest.raises(LocalServerError, match="/m.gguf"): await s.ensure_ready()

async def test_idle_stop(make):
    s = make(); await s.ensure_ready(); t = asyncio.create_task(s.idle_watch())
    await asyncio.sleep(1.5); assert s.state == "stopped"; t.cancel()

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

# Review Focus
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
    orphan = subprocess.Popen(cmd); wait_healthy(s.base_url)
    s.pid_path.write_text(f"{orphan.pid}\n{' '.join(cmd)}\n")
    await s.ensure_ready(); assert orphan.wait(5) is not None and s.pid != orphan.pid

async def test_unknown_process_on_port(make):
    s = make(); srv = start_health_server(s.port)   # plain http.server answering /health
    with pytest.raises(LocalServerError, match="already in use"): await s.ensure_ready()
```

Teardown in the fixture calls `await s.close()`.

- [ ] **Step 3: Run** `.venv/bin/pytest tests/test_router_local.py -v` — Expected: FAIL (module not found).

- [ ] **Step 4: Implement** `router/local_server.py` per the interface and behaviour above; use `asyncio.create_subprocess_exec`, and `aiohttp` (or `asyncio.to_thread(common.is_healthy, …)`) for health polls.

- [ ] **Step 5: Run** `.venv/bin/pytest -q` — Expected: all pass, no leftover fake processes (`pgrep -f fake_llama_server` empty).

- [ ] **Step 6: Commit**

```bash
git add router/local_server.py tests/fake_llama_server.py tests/test_router_local.py
git commit -m "feat(router): on-demand local llama-server lifecycle"
```

### Task 5: Remote health monitor

**Files:**
- Create: `router/health.py`
- Test: `tests/test_router_health.py`

**Interfaces:**
- Produces:
  - `next_state(state: str, ok: bool, fails: int, fails_down: int) -> tuple[str, int]` — pure: ok → `("up", 0)`; fail → `fails+1`, state `"down"` once `fails+1 >= fails_down`, else unchanged (`"unknown"` stays `"unknown"`).
  - `RemoteHealth(base_url: str, interval_s: float, fails_down: int, timeout_s: float = 3.0, on_up: Callable[[], Awaitable[None]] | None = None, probe: Callable[[], Awaitable[bool]] | None = None, clock: Callable[[], float] = time.monotonic)`
  - attributes: `state: Literal["disabled","unknown","up","down"]` (`"disabled"` when `base_url == ""`), `last_check: float | None` (wall time), `last_ok: float | None`
  - `async check() -> str` — one probe (default: `GET {base_url}/health`, 200 within `timeout_s`); updates state; on a transition into `"up"` from anything else, schedules `on_up()` as a task; returns state.
  - `async fresh_state() -> str` — if disabled return it; if never checked or the last check is older than `3 × interval_s` (by `clock`), `await check()` first.
  - `async run() -> None` — `check()` immediately, then every `interval_s`, forever.
  - `async close() -> None` — close the probe session.

- [ ] **Step 1: Write the failing tests** (probe injected as a scripted coroutine; `clock` a mutable list)

```python
@pytest.mark.parametrize("state,ok,fails,exp", [
    ("unknown", True, 0, ("up", 0)), ("up", False, 0, ("up", 1)), ("up", False, 1, ("down", 2)),
    ("down", True, 5, ("up", 0)), ("unknown", False, 1, ("down", 2))])
def test_next_state(state, ok, fails, exp):
    assert next_state(state, ok, fails, 2) == exp

async def test_on_up_called_once_on_transition(): ...      # results [False, False, True, True]; on_up awaited once
async def test_fresh_state_rechecks_when_stale(): ...     # clock jumps 16 s past last check (interval 5) → probe called again
async def test_fresh_state_uses_cache_when_recent(): ...  # clock +4 s → probe not called
async def test_disabled_never_probes(): ...               # base_url "" → state "disabled", probe never called
async def test_default_probe_against_server(aiohttp_server): ...  # real /health 200 → "up"; 503 twice → "down"
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_router_health.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement** `router/health.py` (one `aiohttp.ClientSession` reused; any exception or non-200 is a failure).

- [ ] **Step 4: Run** `.venv/bin/pytest -q` — Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add router/health.py tests/test_router_health.py
git commit -m "feat(router): remote health monitor with stale-after-sleep check"
```

### Task 6: Proxy app and entry point

**Files:**
- Create: `router/app.py`, `router/__main__.py`, `tests/fake_openai_server.py`
- Test: `tests/test_router_app.py`

**Interfaces:**
- Consumes: `RouterConfig`, `load_config`, `load_preset`, `build_args` (Task 3); `LocalServer`, `LocalServerError` (Task 4); `RemoteHealth` (Task 5); `common.read_key`.
- Produces:
  - `tests/fake_openai_server.py`: `make_fake_app(chunks: int = 5, delay: float = 0.05, drop_after: int | None = None) -> web.Application` serving `GET /health`, `GET /v1/models`, `POST /v1/chat/completions` (SSE with `chunks` `data:` events then `data: [DONE]`, or JSON when `stream` false; closes the connection after `drop_after` chunks), and echoing the received `Authorization` and body length in `X-Echo-Auth` / `X-Echo-Len` headers; records request count on `app["hits"]`. Runnable: `python tests/fake_openai_server.py --port N` (for the manual check in Task 10).
  - `make_app(cfg: RouterConfig, key: str, health: RemoteHealth, local: LocalServer, session: aiohttp.ClientSession | None = None) -> web.Application`
  - `pick_backend(remote_state: str) -> Literal["remote", "local"]` — `"up"` → remote, else local.
  - `router.__main__.main(argv: list[str] | None = None) -> int`

Behaviour (spec "Request routing"):
- `client_max_size = 256 * 1024 * 1024`.
- `/v1/{tail:.*}` any method: key check with `hmac.compare_digest` → 401 `invalid_api_key`. `backend = pick_backend(await health.fresh_state())`. Local: `await local.ensure_ready()` (`LocalServerError` → 503 `local_unavailable`, message = error text) and hold `local.lease()` for the whole response. Forward method, path, query, body; drop hop-by-hop request headers (`Connection, Keep-Alive, Proxy-*, TE, Trailer, Transfer-Encoding, Upgrade, Host, Content-Length`); set `Authorization: Bearer {key}`. Upstream session: `ClientTimeout(total=None, sock_read=None, connect=10)`, `auto_decompress=False`.
- Response: status and headers copied (minus hop-by-hop), `X-Router-Backend: remote|local`, body streamed with `iter_any()`. Connect error before headers → 502 `upstream_unreachable`. Error after headers are sent → stop and close the client connection (no retry). Client disconnect → upstream response closed.
- `GET /health` → 200 `{"status":"ok"}`. `GET /router/status` → JSON `{"remote": {"url", "state", "last_check", "last_ok"}, "local": {"state", "preset", "pid", "in_flight", "idle_s", "last_error"}, "routing_to"}` with `routing_to = pick_backend(health.state)`.
- `main`: `load_config()`, read key (missing → print error, exit 2), build `LocalServer(cmd_factory=lambda: [str(cfg.llama_server), *build_args(check_files(load_preset(cfg.presets_file, cfg.local_preset)), cfg.local_port, cfg.key_file)], …, log_path=cfg.log_dir/"local-server.log", pid_path=cfg.log_dir/"local-server.pid")` where `check_files` raises `FileNotFoundError` naming the first missing of llama-server / model / mmproj / key. `on_up=local.request_stop`. Background tasks `health.run()` and `local.idle_watch()` started on app startup, cancelled on cleanup; `local.close()` and `health.close()` on cleanup. `web.run_app(app, host="127.0.0.1", port=cfg.router_port)`; log a warning when `remote_url` is empty.

- [ ] **Step 1: Write the fake upstream** `tests/fake_openai_server.py` per the interface.

- [ ] **Step 2: Write the failing tests** (fixture builds the router app with a fake remote from `aiohttp_server(make_fake_app())`, a `RemoteHealth` whose probe is a settable flag, and a stub local object exposing `ensure_ready`, `lease`, `base_url` pointing at a second fake server, `state`, `pid`, `in_flight`, `idle_s`, `last_error`)

```python
async def test_401_without_key(router): ...                 # status 401, error.code == "invalid_api_key"
async def test_routes_remote_when_up(router): ...           # X-Router-Backend == "remote"; remote hits == 1, local 0
async def test_routes_local_when_down(router): ...          # remote down → "local"; ensure_ready awaited
async def test_key_replaced_upstream(router): ...           # X-Echo-Auth == f"Bearer {KEY}"
async def test_stream_passthrough_incremental(router): ...  # 5 SSE events + [DONE] in order; first event read before the last is sent
async def test_midstream_drop_not_retried(router): ...      # drop_after=2 → client read raises/ends early; remote hits 1, local hits 0
async def test_connect_error_502(router): ...               # remote "up" but nothing listening → 502 upstream_unreachable
async def test_local_unavailable_503(router): ...           # ensure_ready raises LocalServerError("model file not found: X") → 503, message contains X
async def test_client_disconnect_releases_lease(router): ... # read 1 event then close → stub in_flight back to 0 within 1 s
async def test_status_json(router): ...                     # keys present; routing_to matches health
async def test_health_no_key(router): ...                   # GET /health → 200
# Review Focus
async def test_large_body_forwarded(router): ...            # 5 MiB JSON body → 200, X-Echo-Len == len(body)
@pytest.mark.parametrize("code", [400, 401, 404])
async def test_upstream_4xx_passed_through(router, code): ... # fake returns code with JSON body → same code and body
```

Give each test its assertions as in the comments, using the fixture's handles.

- [ ] **Step 3: Run** `.venv/bin/pytest tests/test_router_app.py -v` — Expected: FAIL.

- [ ] **Step 4: Implement** `router/app.py` and `router/__main__.py`.

- [ ] **Step 5: Run** `.venv/bin/pytest -q` — Expected: all pass.

- [ ] **Step 6: Smoke the entry point**

Run: `LLM_KEY_FILE=/tmp/nokey .venv/bin/python -m router` — Expected: exit 2 with a message naming the missing key file.

- [ ] **Step 7: Commit**

```bash
git add router/app.py router/__main__.py tests/fake_openai_server.py tests/test_router_app.py
git commit -m "feat(router): streaming proxy, status endpoint, entry point"
```

### Task 7: GPU memory limit helper and Mac setup script

**Files:**
- Create: `scripts/gpu_limit.py`, `scripts/setup_mac.sh`
- Test: `tests/test_gpu_limit.py`, `tests/test_setup_mac.py`

**Interfaces:**
- Produces:
  - `gpu_limit.DAEMON_LABEL = "com.local-llm.gpu-wired-limit"`, `DEFAULT_TARGET_MB = 57344`
  - `target_mb(environ: Mapping[str, str] = os.environ) -> int` (`GPU_WIRED_LIMIT_MB`)
  - `current_limit_mb() -> int` (`sysctl -n iogpu.wired_limit_mb`; 0 means the macOS default)
  - `daemon_plist(mb: int) -> bytes` — plistlib: Label, `ProgramArguments ["/usr/sbin/sysctl", f"iogpu.wired_limit_mb={mb}"]`, `RunAtLoad true`
  - `instructions(current: int, target: int) -> str | None` — None if `current >= target`; else text containing `sudo sysctl iogpu.wired_limit_mb={target}`, the `.venv/bin/python scripts/gpu_limit.py plist | sudo tee /Library/LaunchDaemons/{DAEMON_LABEL}.plist`, `sudo chown root:wheel …`, and `sudo launchctl bootstrap system …` lines
  - CLI: `gpu_limit.py check` (print instructions; exit 0 if at target else 1), `gpu_limit.py plist` (write `daemon_plist(target_mb())` to stdout)
  - `setup_mac.sh` (env: `LLAMA_REF` default `master`, `GIT` default CLT git), steps in order, each skipped when already done:
    1. `uname -m` must be `arm64`; CLT git must exist.
    2. `.venv` (if missing: `uv venv --python cpython-3.12-macos-aarch64-none .venv`); `uv pip install --python .venv/bin/python -r requirements.txt cmake`.
    3. Clone/fetch `https://github.com/ggml-org/llama.cpp` to `llama.cpp/`, checkout `LLAMA_REF`; build with `.venv/bin/cmake -B build -DGGML_METAL=ON -DCMAKE_BUILD_TYPE=Release` and `--build build -j --target llama-server`; run `LLAMA_SERVER=llama.cpp/build/bin/llama-server scripts/check_flags.sh` (failure stops setup).
    4. `~/.config/local-llm` 0700; if no `key`, generate with `.venv/bin/python -c 'import secrets;print(secrets.token_urlsafe(32))'`, chmod 0600, print the `scp` line from the spec.
    5. Loose `models/Qwen4-35B-A3B-UD-IQ4_XS-0000?-of-00002.gguf` → `models/qwen4-35b-a3b/UD-IQ4_XS/`; then `scripts/download.sh --quant UD-IQ4_XS --verify-only` (report, don't fail).
    6. `.venv/bin/python scripts/gpu_limit.py check` (print, don't fail).
    7. Tailscale: `tailscale` on PATH or `/Applications/Tailscale.app/Contents/MacOS/Tailscale`; print install/login instructions if absent or logged out (don't fail).
    8. Final summary of what's left to do manually.

- [ ] **Step 1: Write the failing tests**

```python
def test_instructions_none_at_target(): assert gpu_limit.instructions(57344, 57344) is None
def test_instructions_when_default(): t = gpu_limit.instructions(0, 57344); assert "sudo sysctl iogpu.wired_limit_mb=57344" in t and "LaunchDaemons" in t
def test_daemon_plist(): d = plistlib.loads(gpu_limit.daemon_plist(57344)); assert d["Label"] == gpu_limit.DAEMON_LABEL and d["ProgramArguments"][-1] == "iogpu.wired_limit_mb=57344" and d["RunAtLoad"]
def test_target_env(): assert gpu_limit.target_mb({"GPU_WIRED_LIMIT_MB": "50000"}) == 50000 and gpu_limit.target_mb({}) == 57344

def test_setup_parses_in_bash32(): assert subprocess.run(["/bin/bash", "-n", SETUP]).returncode == 0
@pytest.mark.parametrize("pat", [r"\$\{\w+\^\^", r"\$\{\w+,,", r"declare -A", r"\bmapfile\b", r"\breadarray\b", r"\{\w+\}>", r"wait -n"])
def test_setup_avoids_bash4(pat): assert not re.search(pat, SETUP.read_text())
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_gpu_limit.py tests/test_setup_mac.py -v` — Expected: FAIL.

- [ ] **Step 3: Implement** both files. `setup_mac.sh` uses `set -euo pipefail` and prints `[setup] step N: …` lines.

- [ ] **Step 4: Run** `.venv/bin/pytest -q` — Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add scripts/gpu_limit.py scripts/setup_mac.sh tests/test_gpu_limit.py tests/test_setup_mac.py
git commit -m "feat: Mac setup (Metal build, key, models, GPU limit, Tailscale check)"
```

### Task 8: launchd service

**Files:**
- Create: `scripts/router_service.py`
- Test: `tests/test_router_service.py`

**Interfaces:**
- Produces: `LABEL = "com.local-llm.router"`, `PLIST = Path.home()/"Library/LaunchAgents"/f"{LABEL}.plist"`, `plist_bytes(root: Path, python: Path, log_dir: Path) -> bytes`, CLI `install | uninstall | status`.
  - plist: `Label`, `ProgramArguments [python, "-m", "router"]`, `WorkingDirectory root`, `RunAtLoad true`, `KeepAlive {"SuccessfulExit": false}`, `StandardOutPath`/`StandardErrorPath` = `log_dir/"router.log"`.
  - install: mkdir log_dir, write PLIST, `launchctl bootout gui/{uid} PLIST` (ignore failure), `launchctl bootstrap gui/{uid} PLIST`, then wait ≤10 s for `GET 127.0.0.1:{router_port}/health`.
  - uninstall: bootout, delete PLIST.
  - status: `launchctl print gui/{uid}/{LABEL}` state line + pretty `/router/status`.

- [ ] **Step 1: Write the failing test**

```python
def test_plist(tmp_path):
    d = plistlib.loads(router_service.plist_bytes(tmp_path, tmp_path / ".venv/bin/python", tmp_path / "logs"))
    assert d["Label"] == "com.local-llm.router"
    assert d["ProgramArguments"] == [str(tmp_path / ".venv/bin/python"), "-m", "router"]
    assert d["WorkingDirectory"] == str(tmp_path) and d["KeepAlive"] == {"SuccessfulExit": False}
    assert d["StandardOutPath"] == str(tmp_path / "logs/router.log")
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_router_service.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `scripts/router_service.py`.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` — Expected: all pass.
- [ ] **Step 5: Commit**

```bash
git add scripts/router_service.py tests/test_router_service.py
git commit -m "feat: launchd agent for the router"
```

### Task 9: Bring-up on the Mac (live)

No new code unless a step fails; fixes go in the owning task's files with a test.

- [ ] **Step 1:** Run `scripts/setup_mac.sh`. Expected: llama-server built, `check_flags.sh` all required `ok`, key present, IQ4_XS shards moved and verified, GPU limit instructions printed.
- [ ] **Step 2: (user)** Ask the user to run the printed GPU-limit `sudo` commands. Verify: `sysctl -n iogpu.wired_limit_mb` → `57344`.
- [ ] **Step 3:** Download: `scripts/download.sh --quant UD-Q4_K_XL` (also fetches `mmproj-F16.gguf`). Expected: `verified OK`.
- [ ] **Step 4:** Start the router in the foreground with `REMOTE_URL` empty: `.venv/bin/python -m router`. In another shell: `curl -s -H "Authorization: Bearer $(cat ~/.config/local-llm/key)" 127.0.0.1:8080/v1/models`. Expected: first call waits for the load, then 200; `/router/status` shows `local.state == "ready"`.
- [ ] **Step 5:** `LLM_PORT=8081 .venv/bin/python scripts/detect_thinking.py`. Expected: writes `config/client.MacBook-Pro.env`.
- [ ] **Step 6:** `.venv/bin/python scripts/smoke_test.py --base-url http://127.0.0.1:8081/v1`. Expected: basic, stream, tools, vision pass.
- [ ] **Step 7:** Wait `IDLE_TIMEOUT_S` (or restart with `IDLE_TIMEOUT_S=60`). Expected: `/router/status` shows `local.state == "stopped"`. Stop the router.
- [ ] **Step 8: Commit** any fixes, and `config/client.MacBook-Pro.env` with `git add -f` (it is per-machine but should travel with the repo):

```bash
git add -f config/client.MacBook-Pro.env
git commit -m "chore: Mac thinking-off field"
```

### Task 10: Mac tuner, benchmarks, and Stage 1 acceptance

**Files:**
- Create: `scripts/tune_mac.py`
- Test: `tests/test_tune_mac.py`
- Modify: `config/presets.mac.env` (tuned values), `docs/benchmarks.md`, `bench/results/results.jsonl`

**Interfaces:**
- Consumes: `load_preset`, `build_args`, `MacPreset` (Task 3); `tune.score`, `tune.pick_best`, `tune.update_env`, `tune.engine_version` (existing `scripts/tune.py`); `bench.harness.bench_endpoint`, `bench.report.write_report`; `common.wait_ready`, `common.thinking_off_body`, `common.filler_text`; `gpu_limit.current_limit_mb`, `gpu_limit.target_mb`.
- Produces:
  - `QUANTS = ("UD-Q4_K_XL", "UD-IQ4_XS")`, `MTP_DEPTHS = (0, 1, 2)`, `ENGRAMS = ("gpu", "cpu")`
  - `model_path(quant: str, models_dir: Path = ROOT/"models/qwen4-35b-a3b") -> Path` — the single `*-00001-of-*.gguf` under `models_dir/quant`; `FileNotFoundError` if none.
  - `candidates() -> list[dict]` — every `{"quant", "mtp_n", "engram"}` combination (12).
  - `apply(base: MacPreset, cand: dict) -> MacPreset` (`dataclasses.replace`).
  - `preset_updates(cand: dict, quant_model_rel: str) -> dict[str, str]` — keys to write: `MODEL`, `ENGRAM`, `FAST_MTP_N`, `LONG_MTP_N`, `MAX_MTP_N`.
  - `rss_mib(pid: int) -> int` (`ps -o rss= -p pid` / 1024).
  - CLI: `tune_mac.py [--quick]` — refuses to run if `thinking_off_body()` is `{}` or if `127.0.0.1:{LOCAL_PORT}` is already serving; warns if `current_limit_mb() < target_mb()`.

Flow (spec "Mac tuner"): for each candidate on the `long` preset: start llama-server with `build_args(apply(base, cand), LOCAL_PORT, key)` (logs to `logs/tune-mac/<tag>.log`), record load time and `rss_mib`, `bench_endpoint(…, engine="llama.cpp-metal", engine_version=tune.engine_version(), preset="long", config={**cand, "gpu_limit_mb": current, "load_s": …, "rss_mib": …}, workloads=["code","prose"], runs=3, extra_body=thinking_off_body())`, stop. Failed load → candidate scores None. Winner = `pick_best`. Then load the winner at `fast`, `long`, `max`: record load time/memory and verify one request of `filler_text(int(ctx * 0.85))` with `max_tokens=16` (fail → "does not fit"). Write winner keys with `update_env`. Print a table: preset, ctx, fits, load_s, rss_mib. Finally run `code prose tool long32k long100k` on the default preset, `write_report()`.

- [ ] **Step 1: Write the failing tests**

```python
def test_candidates_full_grid(): c = tune_mac.candidates(); assert len(c) == 12 and {"quant": "UD-IQ4_XS", "mtp_n": 2, "engram": "cpu"} in c
def test_model_path_finds_first_shard(tmp_path):
    (tmp_path / "Q").mkdir(); (tmp_path / "Q/x-00001-of-00002.gguf").write_text(""); (tmp_path / "Q/x-00002-of-00002.gguf").write_text("")
    assert tune_mac.model_path("Q", tmp_path).name == "x-00001-of-00002.gguf"
def test_model_path_missing(tmp_path):
    with pytest.raises(FileNotFoundError): tune_mac.model_path("Q", tmp_path)
def test_preset_updates():
    u = tune_mac.preset_updates({"quant": "UD-Q4_K_XL", "mtp_n": 1, "engram": "gpu"}, "models/qwen4-35b-a3b/UD-Q4_K_XL/a-00001-of-00002.gguf")
    assert u == {"MODEL": "models/qwen4-35b-a3b/UD-Q4_K_XL/a-00001-of-00002.gguf", "ENGRAM": "gpu", "FAST_MTP_N": "1", "LONG_MTP_N": "1", "MAX_MTP_N": "1"}
def test_apply_overrides(tmp_path): ...   # base from a temp presets file; apply → mtp_n/engram/model replaced, ctx unchanged
```

- [ ] **Step 2: Run** `.venv/bin/pytest tests/test_tune_mac.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `scripts/tune_mac.py`.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` — Expected: all pass.
- [ ] **Step 5: Commit**

```bash
git add scripts/tune_mac.py tests/test_tune_mac.py
git commit -m "feat: Mac tuner (quant x MTP x engram)"
```

- [ ] **Step 6: Live tuning run** (router stopped): `.venv/bin/python scripts/tune_mac.py`. Expected: 12 candidates benchmarked, winner written to `config/presets.mac.env`, preset table printed, `docs/benchmarks.md` regenerated with `MacBook-Pro.local` rows for code/prose/tool/long32k/long100k. Report the preset table to the user; if `max` fits at the same speed, ask whether to move `LOCAL_PRESET` to `max` (spec) before continuing.

- [ ] **Step 7: Commit results**

```bash
git add config/presets.mac.env docs/benchmarks.md bench/results/results.jsonl
git commit -m "bench: tuned Mac presets and benchmarks"
```

- [ ] **Step 8: Service + fake-3090 acceptance (Stage 1)**
  1. `python tests/fake_openai_server.py --port 9090 &`; `config/router.local.env`: `REMOTE_URL=http://127.0.0.1:9090`.
  2. `.venv/bin/python scripts/router_service.py install`. Expected: `/router/status` remote `up`, `routing_to: remote`; a chat request returns `X-Router-Backend: remote`.
  3. Kill the fake. Within ~10 s status shows remote `down`; next request returns `X-Router-Backend: local` after a cold start.
  4. Restart the fake. Within ~5 s remote `up`; local server stops after in-flight requests finish (`local.state == "stopped"`).
  5. Log out and back in. Expected: router running again (`scripts/router_service.py status`).
  6. Remove the `REMOTE_URL` line from `config/router.local.env` (local-only until Stage 2) and `launchctl kickstart -k gui/$UID/com.local-llm.router`.

- [ ] **Step 9: Final check** — `.venv/bin/pytest -q` all pass; spec Stage 1 done criteria each confirmed; report Stage 2 (live 3090) as pending.
