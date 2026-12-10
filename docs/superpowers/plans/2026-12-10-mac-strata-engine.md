# Mac router: Strata local engine — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Mac router starts Strata (`strata serve`) as its local engine by default. It falls back to llama-server, for the rest of the router's life, when Strata fails to start or exits on its own.

**Architecture:**
- A small `Engine` value (command, env, ready check, ready timeout) is what `LocalServer` starts. The existing constructor arguments still build a llama.cpp engine, so current callers and tests are unchanged.
- `LocalServer` takes an optional `fallback` engine and switches to it once, on a counted Strata failure: in the start path, or in the watcher after an unexpected exit.
- Strata-specific code lives in `router/strata.py`: profile generation, run profile, command, env, ready check, version and problems, plus a small CLI used by `setup_mac.sh`.

**Tech Stack:** Python 3.12, asyncio, aiohttp, pytest (`asyncio_mode = auto`), bash 3.2 for `setup_mac.sh`.

**Spec:** `docs/superpowers/specs/2026-12-10-mac-strata-engine-design.md` (approved). Read it before starting any task.

## Global Constraints

- The API key is never in argv, in a log, or in a file the router writes. Strata gets it only as `STRATA_API_KEY` in the child's environment, read from `cfg.key_file` at each start.
- Every server binds `127.0.0.1`. Strata is started with `--host 127.0.0.1 --port LOCAL_PORT`.
- Two engines are never loaded at once. Before starting the fallback, the old process group must be gone.
- Settings and defaults:
  - `LOCAL_ENGINE=strata` (`strata` | `llama.cpp`; anything else is a config error);
  - `STRATA_BIN` defaults to `~/.local/bin/strata`;
  - `STRATA_PROFILE` defaults to `config/strata.mac.json`;
  - `STRATA_READY_TIMEOUT_S=300`.
- Ready means: llama-server's `/health` returns 200; Strata's `/health` returns 200 **and** its JSON has `"loaded": true`.
- Failures that count (switch to llama.cpp):
  - Strata exits during load;
  - the Strata ready timeout passes;
  - the Strata binary or profile is missing, or the profile is stale (its recorded `strata_version` is not the installed one);
  - Strata exits on its own after becoming ready.

  Failures that do **not** count: port in use, a missing key file, router shutdown, and an exit during a stop the router asked for.
- The fallback is sticky until the router restarts.
- Pictures: Strata needs `mmproj-BF16.gguf` in the model folder: 902,822,144 bytes, SHA-256 `db3ccef727493272bd338ca87a3e186caaf5fe442118de1c561f7e07ac15a70e`, from `unsloth/Qwen4-35B-A3B-GGUF`, Xet off.
- The `model` field: Strata accepts any model name (verified 2026-12-10 with `"model": "x"`), so the router doesn't rewrite it.
- `setup_mac.sh` stays bash 3.2-compatible, never runs sudo, and stays idempotent.
- Nothing in the test suite needs a GPU, the model, or a real Strata install.

## Review Focus

1. **Concurrent waiters during a failing Strata start** must all be served by one llama-server start, not one start each and not a 503. Test `test_fallback_serves_concurrent_waiters_once` (Task 4).
2. **The engine child ignoring SIGTERM:** the router must SIGKILL the group and wait until it is gone before starting llama-server. Test `test_terminate_waits_for_group_child` (Task 3).
3. **An orphaned Strata from a killed router** (pidfile left behind) is reaped with its child before the next start. `~/.local/bin/strata` is a launcher, so the recorded command may not match `ps` exactly. Test `test_reap_orphan_strata_group` (Task 3).
4. **Strata's prepared files deleted after setup** (e.g. someone cleans `models/.../prepared`): the start counts as a Strata failure and falls back, and status names the missing path. Test `test_missing_profile_path_falls_back` (Task 4).
5. **A key file rotated or created after the router started:** each start reads the key afresh into `STRATA_API_KEY`, and a missing key doesn't count as a Strata failure. Test `test_key_read_per_start_and_missing_key_not_counted` (Task 4).

---

### Task 1: Settings

**Files:**
- Modify: `router/config.py`, `config/router.env`, `.gitignore`
- Test: `tests/test_router_config.py`

**Interfaces:**
- Produces: `RouterConfig` fields, all with defaults so existing `RouterConfig(...)` calls in tests keep working:
  - `local_engine: str = "strata"`
  - `strata_bin: Path = Path.home() / ".local/bin/strata"`
  - `strata_profile: Path = ROOT / "config/strata.mac.json"`
  - `strata_ready_timeout_s: float = 300.0`
- Produces: the module constant `ENGINES = ("strata", "llama.cpp")` in `router/config.py`.

- [ ] **Step 1: Write the failing tests**

```python
def test_engine_defaults(tmp_path):
    cfg = load_config(env_file=tmp_path / "none", local_file=tmp_path / "none2", environ={})
    assert cfg.local_engine == "strata"
    assert cfg.strata_bin == Path.home() / ".local/bin/strata"
    assert cfg.strata_profile.name == "strata.mac.json"
    assert cfg.strata_ready_timeout_s == 300.0

def test_engine_from_env_and_unknown_rejected(tmp_path):
    env = {"LOCAL_ENGINE": "llama.cpp", "STRATA_BIN": "/x/strata",
           "STRATA_PROFILE": "/x/p.json", "STRATA_READY_TIMEOUT_S": "60"}
    cfg = load_config(env_file=tmp_path / "n", local_file=tmp_path / "n2", environ=env)
    assert (cfg.local_engine, cfg.strata_bin, cfg.strata_profile, cfg.strata_ready_timeout_s) == \
        ("llama.cpp", Path("/x/strata"), Path("/x/p.json"), 60.0)
    with pytest.raises(ValueError, match="LOCAL_ENGINE"):
        load_config(env_file=tmp_path / "n", local_file=tmp_path / "n2", environ={"LOCAL_ENGINE": "vllm"})
```

- [ ] **Step 2: Run them and check they fail**

Run `.venv/bin/pytest tests/test_router_config.py -k engine -q`. Expected: FAIL (`AttributeError: local_engine`).

- [ ] **Step 3: Implement**
- Add the four `RouterConfig` fields and `ENGINES`.
- In `load_config`, add `LOCAL_ENGINE`, `STRATA_BIN`, `STRATA_PROFILE` and `STRATA_READY_TIMEOUT_S` to `keys`. Raise `ValueError(f"LOCAL_ENGINE={v!r} is not one of strata, llama.cpp")` for an unknown value.
- Add the commented block from spec §Configuration to `config/router.env`.
- Add `config/strata.mac.json` to `.gitignore`.

- [ ] **Step 4: Run the full suite**

Run `.venv/bin/pytest -q`. Expected: all pass (180 passed, 22 skipped before this task, plus 2 new).

- [ ] **Step 5: Commit** `config: LOCAL_ENGINE and Strata settings`

---

### Task 2: Strata profile (`router/strata.py`, part 1)

**Files:**
- Create: `router/strata.py`
- Test: `tests/test_router_strata.py`

**Interfaces:**
- Produces:
  - `class ProfileError(ValueError)`
  - `installed_version(strata_bin: Path) -> str | None`: `strata_bin.resolve().parents[1].name` when the resolved path ends in `terminal/<version>/bin/strata`, else `None`. (`~/.local/bin/strata` → `terminal/current/bin/strata` → `terminal/0.1.77/bin/strata`.)
  - `find_launch_config(state_dir: Path, model_dir: Path) -> Path`: the newest `*.json` in `state_dir` (excluding `*.choices.json`) whose `own_gguf_dir` resolves to `model_dir`. Raises `ProfileError` if there is none.
  - `generate_profile(src: Path, dest: Path, version: str) -> dict`:
    - copies the run config;
    - drops every top-level field whose name contains `key` (case-insensitive), and `port`;
    - sets `host` to `"127.0.0.1"` and `strata_version` to `version`;
    - checks paths: every `args` value that starts with `/`, plus `tokenizer` and `cwd`, must exist, else `ProfileError` naming the path;
    - writes `dest` with mode 0600 and returns the dict.
  - `scrub_launch_keys(state_dir: Path) -> list[Path]`: removes `api_key` from each launch `*.json` in `state_dir` that has a non-empty one, keeping the file's mode, and returns the files changed.
  - `profile_problem(cfg: RouterConfig) -> str | None`: `None` when Strata can start. Otherwise one of:
    - `"strata not found: <path>"`;
    - `"Strata profile not found: <path> (run scripts/setup_mac.sh)"`;
    - `"Strata profile is for <x>, installed is <y> (run scripts/setup_mac.sh)"`;
    - the first missing path in the profile.
  - CLI `python -m router.strata` with subcommands:
    - `generate --state-dir D --model-dir M [--out P]`: find, generate, print the version;
    - `scrub-keys [--state-dir D]`;
    - `check`: exit 0 when `profile_problem(load_config())` is `None`, else print it and exit 1.

  The default `--state-dir` is `~/.local/state/strata/launch`.

- [ ] **Step 1: Write the failing tests.** Fixture: a fake launch config written to `tmp_path`, with `api_key`, `port: 8090`, `host: "0.0.0.0"`, `args` holding two real files under `tmp_path` and `--max-context 131072`, plus `tokenizer`, `cwd` and `own_gguf_dir`. Also a fake install `tmp/terminal/0.1.77/bin/strata` with the symlinks `terminal/current` → `0.1.77` and `bin/strata` → `terminal/current/bin/strata`.

```python
def test_generate_strips_key_port_forces_host(launch_cfg, tmp_path):
    out = tmp_path / "strata.mac.json"
    d = generate_profile(launch_cfg, out, "0.1.77")
    text = out.read_text()
    assert "api_key" not in d and "port" not in d and SECRET not in text
    assert d["host"] == "127.0.0.1" and d["strata_version"] == "0.1.77"
    assert out.stat().st_mode & 0o777 == 0o600

def test_generate_missing_path_is_error(launch_cfg_missing_file, tmp_path):
    with pytest.raises(ProfileError, match="trunk40.gguf"):
        generate_profile(launch_cfg_missing_file, tmp_path / "p.json", "0.1.77")

def test_find_launch_config_picks_newest_for_model_dir(state_dir, model_dir): ...
    # two configs for model_dir (newest wins), one for another dir, one *.choices.json ignored

def test_installed_version_follows_symlinks(fake_install):
    assert installed_version(fake_install / "bin/strata") == "0.1.77"
    assert installed_version(Path("/nonexistent/strata")) is None

def test_profile_problem_cases(cfg_factory):
    # one assertion per message: missing binary, missing profile, stale version, missing path, None when fine

def test_scrub_launch_keys(state_dir):
    changed = scrub_launch_keys(state_dir)
    assert changed and all(SECRET not in p.read_text() for p in state_dir.glob("*.json"))
    assert all(p.stat().st_mode & 0o777 == 0o600 for p in changed)
```

- [ ] **Step 2: Run them and check they fail.** `.venv/bin/pytest tests/test_router_strata.py -q`: ImportError.
- [ ] **Step 3: Implement** the interfaces above in `router/strata.py`. Write files 0600 from creation (`os.open` with mode 0o600, or a umask), the same way `setup_mac.sh` writes the key.
- [ ] **Step 4: Run** `.venv/bin/pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `router: generate and check the Strata profile`

---

### Task 3: Engines in `LocalServer` (no fallback yet)

**Files:**
- Create: `router/engines.py`, `tests/fake_strata_server.py`
- Modify: `router/strata.py` (part 2), `router/local_server.py`
- Test: `tests/test_router_local.py`, `tests/test_router_strata.py`

**Interfaces:**
- Produces, in `router/engines.py`:
  ```python
  @dataclass(frozen=True)
  class Engine:
      name: str                                   # "strata" | "llama.cpp"
      cmd: Callable[[], list[str]]                # may raise EngineError (counts) or other errors (don't)
      env: Callable[[], dict[str, str]] = dict    # read per start
      ready_timeout_s: float = 180.0
      is_ready: Callable[[str], bool] = common.is_healthy   # blocking; base_url -> ready
  class EngineError(LocalServerError): """A failure of the engine itself: counts for fallback."""
  ```
  `EngineError` lives in `router/local_server.py`, next to `LocalServerError`, and is re-exported from `engines.py`. `LocalServer` raises it for "exited during load" and "not ready after …".
- Produces, in `router/strata.py`:
  - `write_run_profile(profile: Path, ctx: int, dest: Path) -> Path`: copies the profile with every `--max-context` value in its list fields set to `ctx`, mode 0600.
  - `build_cmd(strata_bin: Path, run_profile: Path, port: int) -> list[str]`: `[str(strata_bin), "serve", "--profile", str(run_profile), "--host", "127.0.0.1", "--port", str(port)]`.
  - `strata_env(key_file: Path) -> dict[str, str]`: `{"STRATA_API_KEY": <key stripped>}`. If the file is missing or empty it raises `LocalServerError` (not `EngineError`), with the same wording as `load_key`'s problem.
  - `is_loaded(base_url: str) -> bool`: 200 from `/health` and JSON `loaded is True`; any error → `False`.
- Changes, in `router/local_server.py`:
  - `LocalServer.__init__` gains `engine: Engine | None = None` (keyword). When it's `None`, it builds `Engine("llama.cpp", cmd_factory, lambda: dict(env or {}), ready_timeout_s)` from the existing arguments, so every existing call site works unchanged.
  - `_start`, `_wait_healthy` and `_watch` use `self._engine` (`cmd`, `env`, `ready_timeout_s`, `is_ready`).
  - A cmd factory exception that is already a `LocalServerError` is re-raised as is (so an `EngineError` keeps its class); any other exception is wrapped in `LocalServerError`, as today.
  - `_terminate(proc)`, after reaping, waits up to `stop_grace_s` for the whole process group to be gone (poll `os.killpg(pgid, 0)` until `ProcessLookupError`), then SIGKILLs the group and waits again (5 s).
  - The pidfile gets a third line, the pgid. `reap_orphan` also accepts a pid whose command **contains** `" serve --profile "` together with the recorded run-profile path, and it kills the recorded group (SIGTERM, then SIGKILL), not just the pid.
- `tests/fake_strata_server.py`:
  - **argv:** `serve --profile P --host H --port N`.
  - **Startup:** spawns one child (`python -c "import time; time.sleep(3600)"`) that ignores SIGTERM when `FAKE_STRATA_STUBBORN_CHILD=1`, and writes the child's pid to `FAKE_STRATA_CHILD_PID_FILE` if that is set.
  - **`/health`:** 200 with `{"loaded": false}` for `FAKE_STRATA_LOAD_S` seconds (default 0.3), then `{"loaded": true}`.
  - **Failure modes:** `FAKE_STRATA_MODE` is `ok` (the default), `crash` (exit 1 before serving), `never` (never loaded), or `die_after` (exit 1 `FAKE_STRATA_DIE_S` seconds after loaded).
  - **`POST /v1/chat/completions`:** a minimal non-streaming JSON answer.
  - **Shutdown:** SIGTERM exits 0 (the child is left to the group kill).

- [ ] **Step 1: Write the failing tests**

```python
async def test_strata_ready_only_when_loaded(make_strata):
    s = make_strata(FAKE_STRATA_LOAD_S="1.0")
    t0 = time.monotonic(); assert await s.ensure_ready() is True
    assert time.monotonic() - t0 >= 1.0 and await asyncio.to_thread(strata.is_loaded, s.base_url)

async def test_strata_never_loaded_is_engine_error(make_strata):
    s = make_strata(FAKE_STRATA_MODE="never", ready_timeout_s=1)
    with pytest.raises(EngineError, match="not ready after 1s"): await s.ensure_ready()

async def test_terminate_waits_for_group_child(make_strata, tmp_path):   # Review Focus 2
    pidf = tmp_path / "child.pid"
    s = make_strata(FAKE_STRATA_STUBBORN_CHILD="1", FAKE_STRATA_CHILD_PID_FILE=str(pidf))
    await s.ensure_ready(); child = int(pidf.read_text())
    await s.request_stop()
    assert not _alive(child)

async def test_reap_orphan_strata_group(make_strata, tmp_path):          # Review Focus 3
    # start, then forget the process (simulate a killed router: drop _proc, keep the pidfile),
    # a fresh LocalServer with the same pid_path reaps the server and its child

def test_build_cmd_has_no_key_and_binds_localhost(tmp_path):
    cmd = strata.build_cmd(Path("/b/strata"), tmp_path / "run.json", 8081)
    assert cmd[1:3] == ["serve", "--profile"] and cmd[cmd.index("--host") + 1] == "127.0.0.1"
    assert not any(KEY in c for c in cmd)

def test_strata_env_reads_key_and_missing_key_is_not_engine_error(tmp_path): ...
def test_write_run_profile_sets_max_context(profile_file, tmp_path): ...  # 196608 in every list field, 0600
```

`make_strata(**env, ready_timeout_s=5)` is a fixture next to `make`. It builds `LocalServer(engine=Engine("strata", cmd=lambda: [sys.executable, FAKE_STRATA, "serve", "--profile", str(run), "--host", "127.0.0.1", "--port", str(port)], env=lambda: env, ready_timeout_s=…, is_ready=strata.is_loaded), …)`.

- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement** the interfaces above.
- [ ] **Step 4: Run** `.venv/bin/pytest -q`. All existing `test_router_local.py` and `test_router_app.py` tests must pass unchanged.
- [ ] **Step 5: Commit** `router: engine abstraction, Strata ready check, process-group stop`

---

### Task 4: Fallback and engine status

**Files:**
- Modify: `router/local_server.py`
- Test: `tests/test_router_local.py`

**Interfaces:**
- Consumes: `Engine`, `EngineError` (Task 3).
- Produces:
  - `LocalServer.__init__(…, engine=None, fallback: Engine | None = None)`.
  - `LocalServer.engine_status -> dict`: `{"configured": <primary name>, "in_use": <current name>, "fallback_reason": str | None}`.
- Behaviour (spec §Fallback):
  - In `_start`, catch an `EngineError` from the primary while `fallback` is set and not yet used. Then:
    - record `fallback_reason = f"{primary.name}: {msg}"` (the message already carries the log tail);
    - log a warning;
    - switch `self._engine` to the fallback and start it in the same `_start`, so all waiters of this single-flight start are served.
  - If the fallback also fails, raise `LocalServerError` whose message contains both causes.
  - In `_watch`, an unexpected exit of the primary while `ready` sets `fallback_reason = f"{primary.name}: exited unexpectedly (exit code {rc})\n{tail}"` and switches the engine. The next `ensure_ready` starts the fallback.
  - The switch is one-way, for the object's lifetime.

- [ ] **Step 1: Write the failing tests** (fixture `make_pair(strata_env, …)`: primary is the fake Strata, fallback is the fake llama-server, both on the same port)

```python
async def test_crash_at_start_falls_back(make_pair):
    s = make_pair(FAKE_STRATA_MODE="crash")
    assert await s.ensure_ready() is True
    st = s.engine_status
    assert st["configured"] == "strata" and st["in_use"] == "llama.cpp"
    assert "exited during load" in st["fallback_reason"]

async def test_ready_timeout_falls_back(make_pair): ...          # FAKE_STRATA_MODE=never, strata timeout 1 s

async def test_fallback_serves_concurrent_waiters_once(make_pair):     # Review Focus 1
    s = make_pair(FAKE_STRATA_MODE="crash")
    r = await asyncio.gather(*(s.ensure_ready() for _ in range(3)))
    assert r == [True, True, True] and len(fake_pids(s.port)) == 1

async def test_exit_after_ready_switches_for_next_start(make_pair):
    s = make_pair(FAKE_STRATA_MODE="die_after", FAKE_STRATA_DIE_S="0.5")
    await s.ensure_ready(); await asyncio.sleep(1.0)
    assert s.state == "stopped" and s.engine_status["in_use"] == "llama.cpp"
    await s.ensure_ready(); assert s.engine_status["in_use"] == "llama.cpp"

async def test_requested_stop_does_not_switch(make_pair):
    s = make_pair(); await s.ensure_ready(); await s.request_stop()
    assert s.engine_status["in_use"] == "strata" and s.engine_status["fallback_reason"] is None

async def test_idle_restart_stays_on_fallback(make_pair): ...    # after a fallback, idle stop, then ensure_ready → llama.cpp

async def test_port_in_use_does_not_switch(make_pair): ...       # start_health_server on the port; LocalServerError; in_use stays strata

async def test_both_fail_names_both(make_pair): ...              # strata crash + FAKE_OOM=1 for llama → message has both causes

async def test_missing_profile_path_falls_back(make_pair_real_strata_cmd, tmp_path):   # Review Focus 4
    # the primary's cmd calls strata.profile_problem-style check and raises EngineError("…/trunk40.gguf…")
    # → in_use llama.cpp, reason names the path

async def test_key_read_per_start_and_missing_key_not_counted(make_pair_with_key_file, tmp_path):   # Review Focus 5
    # key file absent → LocalServerError, in_use still strata; write key → next ensure_ready uses strata
    # and the child saw STRATA_API_KEY == new key (fake server writes it to FAKE_STRATA_ENV_FILE)

async def test_no_fallback_configured_raises_as_before(make_strata): ...   # engine only → EngineError propagates
```

For Review Focus 5, add to `fake_strata_server.py`: when `FAKE_STRATA_ENV_FILE` is set, write `STRATA_API_KEY`'s value there. That file is test-only, under `tmp_path`.

- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement** the behaviour above. Keep `_start`'s cleanup (terminate, pidfile, state) per attempt. `_terminate` already waits for the group (Task 3), so the fallback never overlaps.
- [ ] **Step 4: Run** `.venv/bin/pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `router: fall back to llama.cpp when Strata fails`

---

### Task 5: Wiring, status and problems

**Files:**
- Modify: `router/engines.py`, `router/__main__.py`, `router/app.py`, `router/presets.py`
- Test: `tests/test_router_app.py`

**Interfaces:**
- Consumes: `strata.*` (Tasks 2–3), `Engine` and `LocalServer(engine=, fallback=)` (Tasks 3–4).
- Produces: `make_engines(cfg: RouterConfig) -> tuple[Engine, Engine | None]` in `router/engines.py`.
  - The **llama** engine: `cmd` is today's lambda from `__main__`; `ready_timeout_s` is `cfg.local_ready_timeout_s`.
  - The **strata** engine:
    - `cmd` raises `EngineError(problem)` when `strata.profile_problem(cfg)` returns a problem;
    - otherwise it writes the run profile to `cfg.log_dir / "strata-run.json"` with the preset's `ctx` (`load_preset(cfg.presets_file, cfg.local_preset).ctx`) and returns `strata.build_cmd(cfg.strata_bin, run, cfg.local_port)`;
    - `env` is `lambda: strata_env(cfg.key_file)`;
    - `ready_timeout_s` is `cfg.strata_ready_timeout_s`; `is_ready` is `strata.is_loaded`.
  - It returns `(strata, llama)` when `cfg.local_engine == "strata"`, else `(llama, None)`.
- `__main__` builds `LocalServer(engine=primary, fallback=fallback, …)` with the same port, timeouts and paths as today.
- `/router/status`: `local` gains `"engine": local.engine_status`.
- `presets.local_problem(cfg)`: when `cfg.local_engine == "strata"` and `strata.profile_problem(cfg)` returns a problem, it returns `f"{problem} (falls back to llama.cpp)"`; otherwise, today's llama check.

- [ ] **Step 1: Write the failing tests**

```python
def test_make_engines_strata_default(tmp_path):
    p, f = make_engines(_files_cfg(tmp_path))          # local_engine defaults to "strata"
    assert (p.name, f.name) == ("strata", "llama.cpp") and p.ready_timeout_s == 300.0

def test_make_engines_llama_only(tmp_path):
    cfg = RouterConfig(**{**_files_cfg(tmp_path).__dict__, "local_engine": "llama.cpp"})
    p, f = make_engines(cfg); assert p.name == "llama.cpp" and f is None

def test_strata_cmd_raises_engine_error_on_problem(tmp_path):   # strata_bin missing → EngineError("strata not found")

async def test_status_has_engine_block(router, aiohttp_client): ...   # local.engine == {"configured", "in_use", "fallback_reason"}

def test_local_problem_reports_strata_then_falls_back(tmp_path): ...  # missing profile → "... (falls back to llama.cpp)"
```

Update `test_main_wires_flapping_protection` only if it reaches into `LocalServer` internals that changed. It should still find `cancel_stop` among the down listeners.

- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement** the interfaces above.
- [ ] **Step 4: Run** `.venv/bin/pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `router: start Strata by default; engine in /router/status`

---

### Task 6: Mac setup

**Files:**
- Modify: `scripts/setup_mac.sh`, `router/strata.py` (CLI `fetch-mmproj`)
- Test: `tests/test_setup_mac.py`, `tests/test_router_strata.py`

**Interfaces:**
- Produces: `python -m router.strata fetch-mmproj MODEL_DIR`. It downloads `mmproj-BF16.gguf` from `unsloth/Qwen4-35B-A3B-GGUF` into `MODEL_DIR`, with `HF_HUB_DISABLE_XET=1`, and checks size and SHA-256 against `MMPROJ_BF16 = ("mmproj-BF16.gguf", 902_822_144, "db3ccef727493272bd338ca87a3e186caaf5fe442118de1c561f7e07ac15a70e")`. If a correct file is already present, it skips the download; on a mismatch it exits 1.
- New step in `setup_mac.sh`, **step 5b: Strata**, after step 5. It uses `$MODEL_DIR` and `$QUANT` from step 5:
  1. If `$HOME/.local/bin/strata` is missing:
     - fetch `https://github.com/Niko1221/Strata/releases/latest/download/install.sh` into a `mktemp -d` folder with `curl -fsSL --connect-timeout 15 --max-time 120`;
     - run `sh` on it;
     - on failure, add a `todo` and skip the rest of 5b (not fatal: the router falls back).
  2. `"$PY" -m router.strata fetch-mmproj "$MODEL_DIR"`. On failure, add a `todo`.
  3. If `"$PY" -m router.strata check` fails:
     - prepare with `strata launch --model <lower-case $QUANT> --family qwen4-35b-a3b --model-path "$ROOT/$MODEL_DIR" --context <MAX_CTX from presets> --kv int8 --vision gpu --mtp on --effort off --tune skip --access local --port "${STRATA_PREP_PORT:-8092}" --no-api-key --no-tui --yes`;
     - then `strata launch --stop`;
     - then `"$PY" -m router.strata generate --model-dir "$ROOT/$MODEL_DIR"`.

     Lower-case with `tr '[:upper:]' '[:lower:]'` (bash 3.2). Get `MAX_CTX` with `"$PY" -c` and `load_preset(...,"max").ctx`, or add a `max-ctx` subcommand to `router.presets` (your call).
  4. `"$PY" -m router.strata scrub-keys`.
  5. `say "Strata $(strata --version)"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_setup_prepares_strata():
    t = SETUP.read_text()
    assert "router.strata fetch-mmproj" in t and "router.strata generate" in t
    assert "router.strata scrub-keys" in t and "--no-api-key" in t and "--vision gpu" in t
    assert "--api-key " not in t                      # never a key on a command line
    assert "releases/latest/download/install.sh" in t

def test_fetch_mmproj_skips_good_file_and_rejects_bad(tmp_path, monkeypatch): ...
    # monkeypatch MMPROJ_BF16 to a tiny file's size/sha: a present good file → no download call;
    # a wrong file → exit 1
```

The existing bash-3.2, no-sudo and no-bash4 tests cover the new lines automatically.

- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement** the CLI subcommand and step 5b.
- [ ] **Step 4: Run** `.venv/bin/pytest -q` and `/bin/bash -n scripts/setup_mac.sh`. Expected: all pass.
- [ ] **Step 5: Commit** `setup_mac: install and prepare Strata for the router`

---

### Task 7: Docs and live verification on the Mac

**Files:**
- Modify: `README.md` (Mac section), `CLAUDE.md`

- [ ] **Step 1: Docs.**
  - **README, Mac section:** `LOCAL_ENGINE` and its default; the fallback and the `engine` block in `/router/status`; that `setup_mac.sh` installs Strata; that updates are manual (`strata update`, re-run `setup_mac.sh` and the bench); and the PR #7 numbers (link `docs/benchmarks.md`, don't copy figures by hand).
  - **CLAUDE.md:** add `router/strata.py` and `router/engines.py` to Layout. Add rules:
    - the Strata key only goes in through `STRATA_API_KEY`;
    - `config/strata.mac.json` is generated;
    - the fallback is sticky until the router restarts.

    Update the Status line.
- [ ] **Step 2: Run setup.** Run `scripts/setup_mac.sh`. Expected: step 5b ends with `Strata strata 0.2.29 (build 0.1.77 …)`, `config/strata.mac.json` exists with mode 0600 and no `api_key`, and `grep -c api_key ~/.local/state/strata/launch/*.json` shows no non-empty keys.
- [ ] **Step 3: Restart the router with the 3090 unreachable.** Put `REMOTE_URL=http://127.0.0.1:9` in `config/router.local.env` temporarily, or stop the 3090's `tailscale serve`, then restart the router (launchd: `launchctl kickstart -k gui/$(id -u)/<label from scripts/router_service.py>`).
- [ ] **Step 4: Check Strata end to end.**
  - Run `.venv/bin/python -m bench.run --base-url http://127.0.0.1:8080/v1 --engine strata-metal-router --engine-version 0.1.77 --preset max --workloads code tool long100k --runs 1`. Expected: all ok, long100k TTFT ≈ 30 s.
  - Then `curl -s -H "Authorization: Bearer $(cat ~/.config/local-llm/key)" http://127.0.0.1:8080/router/status`. Expected: `"in_use": "strata"`.
  - Send a picture request through port 8080, using the same red/yellow/blue test image as on 2026-12-10. Expected: a correct description.
- [ ] **Step 5: Check the key stays out.** `ps -axo command | grep -c "$(head -c 12 ~/.config/local-llm/key)"` prints `0`, and `grep -rl "$(cat ~/.config/local-llm/key)" logs/ config/` prints nothing.
- [ ] **Step 6: Check the live fallback.** Set `STRATA_BIN=/nonexistent/strata` in `config/router.local.env`, restart the router, and send one code request. Expected: it's answered, status shows `"in_use": "llama.cpp"` with `fallback_reason` starting `strata: strata not found`. Then remove the override, restore `REMOTE_URL`, and restart.
- [ ] **Step 7: Run** `.venv/bin/pytest -q`. Expected: all pass.
- [ ] **Step 8: Commit** `docs: Strata as the Mac router's local engine`. Don't commit the bench rows from Step 4, which ran through the router rather than a tuned engine (`git checkout bench/results/results.jsonl docs/benchmarks.md`).
