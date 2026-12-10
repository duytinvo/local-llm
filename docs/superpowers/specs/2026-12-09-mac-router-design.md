# Sub-project 1b: Mac Server + Router — Design

Date: 2026-12-09
Status: Approved
Builds on: `2026-12-09-3090-baseline-design.md` (1a). Branch `feat/mac-router`, cut from `feat/3090-baseline`.

## Intent

Every app on the MacBook Pro talks to one OpenAI-compatible endpoint,
`http://127.0.0.1:8080/v1`, and keeps working whether or not the RTX 3090 box is reachable.
When the 3090 is healthy it does the work (faster, and the Mac stays cool and free).
When it isn't (travelling, Linux box off, Tailscale down), the Mac serves the same model
family itself, loading it only on demand so it costs nothing day to day.

This is the model layer of the roadmap (see 1a "Roadmap context"); the UI, RAG, agent,
coding, and voice layers will all point at this one URL.

## Goals

- One stable local URL for all apps, the same API key as the 3090.
- Route to the 3090 over Tailscale while it is healthy; otherwise to a local llama.cpp
  (Metal + MTP) server that the router starts on demand and stops when idle or when the
  3090 returns.
- Tune the Mac server (quant, MTP depth, engram placement) with the 1a `bench/` harness,
  results tagged by machine alongside the 3090's.

## Non-goals

- Load-balancing or splitting requests across both machines.
- Picking the context size per request (see Approaches → context; may be added later).
- Strata (1c), MLX, LiteLLM, multi-user features, UI.
- Serving other devices on the tailnet from the Mac.

## Anti-goals (would be a failure even if it "works")

- A reply stitched together from two different machines/models.
- The local model sitting in memory while the 3090 is healthy, or loading without a request.
- Apps having to know or care which machine answered (beyond an optional header).
- The router silently swallowing errors (a failed upstream must surface as an error).

## Constraints

- Hardware: Apple M5 Max, 64 GB unified memory, macOS 26.5, ~1.4 TB free.
  Hostname `MacBook-Pro.local`.
- **Apple-silicon only toolchain.** No Rosetta. The Homebrew in `/usr/local` and the old
  `uv`/Python builds are x86_64 and do not run. Python is uv-managed CPython 3.12 arm64
  (`.venv`). Plain `git` is broken until Xcode is fixed; the Command Line Tools git works.
- macOS ships bash 3.2: `scripts/serve.sh` does not run here (bash 5 features, CUDA flags).
  New Mac code is Python; any new shell must be bash-3.2 compatible.
- Qwen4 flags need a very recent llama.cpp (≥ b12973); verify with `scripts/check_flags.sh`
  (`LLAMA_SERVER=` override supported).
- Hugging Face Xet stalls on the home network; `scripts/download.sh` already sets
  `HF_HUB_DISABLE_XET=1`.
- llama.cpp's `/health` does not require the API key; everything under `/v1` does.

## Approaches

### Routing mechanism (decided before this session)

A small custom proxy, not LiteLLM, because the proxy must also start and stop the local
server.

### Router implementation

| Option | Trade-off |
|---|---|
| **A. asyncio + aiohttp (chosen)** | One new dependency. Concurrent requests, health loop, and subprocess control in one event loop; chunk-by-chunk streaming; client disconnect cancels the handler, which closes the upstream connection so generation stops. |
| B. Standard library (`ThreadingHTTPServer` + `http.client`) | No dependency, but disconnects are only noticed on the next failed write (abandoned generations run on), and timeouts/clean shutdown are more hand-written code. |
| C. Starlette/uvicorn + httpx | Same behaviour as A with 3–4 dependencies and a server wrapper; more than a single proxy needs. |

The user picked A.

### Failure during a request

| Option | Trade-off |
|---|---|
| **A. Pass the error to the app (chosen)** | Simplest; apps see the failure. |
| B. Retry locally if no bytes were sent yet | Hides connect failures/timeouts; more logic. |
| C. Resume a half-finished reply locally | Seamless but complex, and the Mac quant differs. |

The user picked A: the router never retries or re-routes a request once it has sent it.

### Local context size

| Option | Trade-off |
|---|---|
| A. Always 32K | Least memory; long documents fail while away. |
| **B. One preset, default `max` (196,608) (chosen; was `long` until tuning)** | Memory isn't tight; reserved-but-unused context doesn't slow decode. |
| C. Size per request (32K, restart at 128K) | Covers both, but a second cold start, request draining, boundary errors, more states. |

The user picked B, with these refinements: the Mac gets its own presets file using the
**same three names** as the 3090 (`fast`/`long`/`max`), the router setting picks one
(default `max`), and all three are benchmarked on the Mac. The default started as `long`;
tuning on 2026-12-09 showed `max` runs at the same speed, so the user moved it to `max`.
Presets that prove identical may be dropped.
The context size is a single setting so C can be added later without restructuring.

## Design

### Components

```
router/                    # new package (Python 3.12, asyncio + aiohttp)
  __main__.py              # `python -m router`  (entry point, signal handling)
  config.py                # load config/router.env + defaults
  app.py                   # aiohttp app: auth, routing, streaming proxy, /router/status
  health.py                # background health monitor for the 3090
  local_server.py          # start/stop/idle-stop of the local llama-server (the Mac launcher)
config/router.env          # router settings (committed, no secrets)
config/presets.mac.env     # Mac presets: fast/long/max, quant, MTP, engram placement
scripts/setup_mac.sh       # bash-3.2-safe setup: llama.cpp Metal build, key, venv deps
scripts/router_service.py  # install/uninstall/status of the launchd agent
scripts/gpu_limit.py       # print/generate the GPU wired-memory limit commands + LaunchDaemon plist
scripts/tune_mac.py        # Mac tuner (quant × MTP × engram), writes presets.mac.env
tests/test_router_*.py     # unit tests, no GPU, no network
```

`aiohttp` is added to `requirements.txt`.

### Configuration

`config/router.env` (parsed with `common.parse_env`), overlaid by a git-ignored
`config/router.local.env` for machine-specific values such as the real tailnet hostname
(builder's call: the hostname is kept out of git):

| Key | Default | Meaning |
|---|---|---|
| `ROUTER_PORT` | `8080` | Where apps connect (loopback only). |
| `REMOTE_URL` | *(empty)* | 3090 base URL, e.g. `https://<linux-host>.<tailnet>.ts.net` (no `/v1`). Set in `config/router.local.env`, not the committed file. |
| `LOCAL_PORT` | `8081` | Local llama-server port (loopback, router-only). |
| `LOCAL_PRESET` | `max` | Which preset in `presets.mac.env` to start. |
| `IDLE_TIMEOUT_S` | `600` | Stop the local server after this long with no requests. |
| `HEALTH_INTERVAL_S` | `5` | 3090 health-check period. |
| `HEALTH_FAILS_DOWN` | `2` | Consecutive failed checks before the 3090 is marked down. |
| `LOCAL_READY_TIMEOUT_S` | `180` | Max wait for the local server to answer `/health`. |
| `HEALTH_UP_CONFIRM` | `3` | Consecutive successful checks before the local server is stopped for the 3090 (routing switches back at the first). |
| `LOCAL_DRAIN_TIMEOUT_S` | `600` | How long a stop waits for running local requests before stopping anyway. |

The API key is the same file as on Linux, `~/.config/local-llm/key` (0600). The 3090 is
not set up yet, so the Mac generates it (user's decision) and the user copies it to the
Linux box before running 1a's `setup.sh` there (which keeps an existing key). The router checks apps' `Authorization: Bearer` against it,
forwards it to the 3090, and passes it to the local llama-server via `--api-key-file`.

### `config/presets.mac.env`

Same shape and preset names as `presets.env`, but Mac-specific keys:

```
MODEL=models/qwen4-35b-a3b/<QUANT>/...-00001-of-0000N.gguf
MMPROJ=models/qwen4-35b-a3b/mmproj-F16.gguf
ENGRAM=gpu            # gpu | cpu   (cpu → -ot per_layer_token_embd=CPU)
FAST_CTX=32768   FAST_KV=q8_0   FAST_MTP_N=…
LONG_CTX=131072  LONG_KV=q8_0   LONG_MTP_N=…
MAX_CTX=196608   MAX_KV=q8_0    MAX_MTP_N=…
```

No `N_CPU_MOE` / `MOE_CACHE_MIB` (no offload on unified memory). Initial values are
placeholders until `tune_mac.py` writes the winners.

### Local server launcher (`router/local_server.py`)

Builds the llama-server argument list from the chosen preset (a pure function, unit-tested
like `serve.sh --dry-run`):

```
-m MODEL --mmproj MMPROJ -ngl 99 -c CTX -ctk KV -ctv KV -fa on --jinja
--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0.0
--host 127.0.0.1 --port LOCAL_PORT --api-key-file KEY --metrics
[--spec-type draft-mtp --spec-draft-n-max MTP_N]      if MTP_N > 0
[-ot per_layer_token_embd=CPU -lm none]               if ENGRAM=cpu
                     (-lm none replaces --no-mmap, which llama.cpp removed in Dec 2026)
--lazy-mode off       always: the default (auto) reads tensors over 4 GiB, such as the
                      engram table, from disk on demand instead of keeping them resident
```

States: `stopped → starting → ready → stopping → stopped`.

- **Start (single-flight):** the first request that needs the local server triggers start;
  concurrent requests await the same start. Wait on `/health` (`common.is_healthy` logic,
  async) up to `LOCAL_READY_TIMEOUT_S`; if the process exits or times out, every waiter
  gets a 503 with the last ~20 log lines' cause, and state returns to `stopped` (the next
  request tries again).
- **In-flight count:** incremented when a request is forwarded locally, decremented when
  its response finishes or the client disconnects.
- **Stop:** when idle for `IDLE_TIMEOUT_S`, or when the 3090 has passed
  `HEALTH_UP_CONFIRM` checks in a row, wait until in-flight is 0 (at most
  `LOCAL_DRAIN_TIMEOUT_S`, so a hung request can't hold it forever), then SIGTERM, then
  SIGKILL after 15 s. If the 3090 goes down again while the stop is still draining, the
  stop is called off and the server keeps running. New requests during a stop follow
  normal routing: to the 3090 at once if it is up; otherwise they wait for the stop to
  finish and trigger a fresh start.
- **Logs:** llama-server stdout/stderr to `logs/local-server.log` (rotated per start).
- **Port in use** at start (something already on `LOCAL_PORT`): fail with a clear 503,
  don't adopt an unknown process.
- Router shutdown (SIGTERM from launchd) stops the local server.

### Health monitor (`router/health.py`)

Every `HEALTH_INTERVAL_S`: `GET {REMOTE_URL}/health`, 3 s timeout. Up on one 200;
down after `HEALTH_FAILS_DOWN` consecutive failures. Starts in "unknown", which routes
like "down" only after the first check completes. The router does one immediate check
at startup.

**After sleep:** if the last check is older than `3 × HEALTH_INTERVAL_S` (laptop just
woke), the next request triggers an immediate check and waits for it (≤ 3 s) before
routing, so it doesn't route on stale state. (Builder's call, chosen to keep choice A from
erroring on every wake.)

Once the 3090 has answered `HEALTH_UP_CONFIRM` checks in a row, ask the local server to
stop (drain first). Not at the first success: a flapping 3090 would otherwise unload and
reload the 20 GB local model each time. When the state becomes down: call off a stop that
is still draining, and abort requests in flight to the 3090 (a 502 before the response
headers, a cut-off stream after), since a 3090 that lost power or its network path sends
no reset and those requests would otherwise wait forever.

### Request routing (`router/app.py`)

For every request under `/v1/`:

1. Check the bearer key → 401 OpenAI-style JSON error if wrong/missing.
2. Pick the backend from current health: 3090 up → remote; otherwise → local (start it if
   needed, awaiting readiness — this is the accepted 10–30 s cold start).
3. Forward method, path, query, and body unchanged; replace `Authorization` with the key;
   drop hop-by-hop headers. No timeout on reading the response body (long generations);
   10 s connect timeout.
4. Stream the response back chunk by chunk (SSE untouched), status and headers preserved,
   plus `X-Router-Backend: remote|local`.
5. If the app disconnects, close the upstream connection (cancels generation).
6. Upstream connect error / reset / 5xx is passed to the app as-is (5xx) or as a 502
   OpenAI-style error (connection failure). **No retry, no re-route** (choice A).

Not under `/v1/`: `GET /health` → 200 if the router is running (for apps that probe);
`GET /router/status` (no key, loopback only) → JSON:
`{problem, remote: {url, state, last_check, last_ok}, local: {state, preset, pid,
in_flight, idle_s, last_error, problem}, routing_to}`. `problem` is a missing/unreadable
API key; `local.problem` a bad preset or missing llama-server/model/mmproj file.

Model id: llama-server reports the GGUF file name, so `/v1/models` differs between
machines. Apps in this project read the id from `/v1/models` (as `bench/` does), so this is
left as-is. (Builder may add `--alias qwen4-35b-a3b` to the Mac launcher; changing the
3090 side is out of scope.)

### Running as a service

`scripts/router_service.py install` writes
`~/Library/LaunchAgents/com.local-llm.router.plist` (RunAtLoad, KeepAlive on crash, ExitTimeOut 40 s,
`WorkingDirectory` = repo root, program `.venv/bin/python -m router`, logs to `logs/`) and
`launchctl bootstrap gui/$UID …`. `uninstall` reverses it; `status` shows launchctl state
plus `/router/status`.

### Mac setup (`scripts/setup_mac.sh`, idempotent, no sudo)

- Check arm64 + Command Line Tools present (for the compiler and git).
- `cmake` installed into `.venv` from PyPI (no Homebrew needed; the `/usr/local` brew is
  x86 and unusable).
- Clone/update `llama.cpp` (git from Command Line Tools), build with
  `-DGGML_METAL=ON -DCMAKE_BUILD_TYPE=Release`, then run `scripts/check_flags.sh` with
  `LLAMA_SERVER` set. `--n-cpu-moe` is a required flag there; it exists in Metal builds too.
- Create `~/.config/local-llm/` (0700); if `key` is missing, generate one
  (`secrets.token_urlsafe(32)`, 0600) and print how to copy it to the Linux box
  (e.g. `scp ~/.config/local-llm/key <linux-host>:.config/local-llm/key`).
- `uv pip install -r requirements.txt` into `.venv`.
- Tailscale: check `tailscale status` (the macOS app); if absent, print install/login
  instructions. Installing it is a manual step.
- GPU memory limit (user's decision: raise it, persistently). macOS lets Metal wire about
  75% of RAM by default (~48 GB of 64), which may not fit `long`/`max` with the larger
  quant. Setup checks `sysctl iogpu.wired_limit_mb`; if it is below the target
  (`GPU_WIRED_LIMIT_MB`, default 57344 = 56 GB, leaving 8 GB for macOS), it prints the
  commands for the user to run with sudo: `sudo sysctl iogpu.wired_limit_mb=57344` now,
  and installing a root LaunchDaemon (`/Library/LaunchDaemons/com.local-llm.gpu-wired-limit.plist`,
  plist generated by `scripts/gpu_limit.py`) that re-applies it at boot. Setup never runs
  sudo itself. `tune_mac.py` records the current limit in each result's `config` and
  warns if it is below the target.

Models: the UD-IQ4_XS shards (~32 GB) are already on the Mac, but loose in `models/`.
Setup moves them to `models/qwen4-35b-a3b/UD-IQ4_XS/` (where `download.sh` puts them)
and verifies them with `download.sh --quant UD-IQ4_XS --verify-only`. UD-Q4_K_XL and
`mmproj-F16.gguf` are downloaded with `scripts/download.sh` (bash-3.2-safe).

Thinking-off field: `detect_thinking.py` is run against the Mac's local server and writes
`config/client.<short hostname>.env`; `common.thinking_off_body()` prefers that file and
falls back to `config/client.env`. (Builder's call: the two llama.cpp builds may differ,
and without it Mac benchmarks would run with thinking on.) `tune_mac.py` refuses to run
if no thinking-off field is found.

### Mac tuner (`scripts/tune_mac.py`)

Benchmarks run with the raised GPU memory limit (see Mac setup).

Run with the router stopped (it uses `LOCAL_PORT` directly). For the `long` preset:

1. For each quant in {UD-Q4_K_XL, UD-IQ4_XS} × MTP depth in {0, 1, 2} × engram in
   {gpu, cpu}: start llama-server through `router.local_server` (same args builder), run
   `bench` workloads `code` + `prose` against `http://127.0.0.1:LOCAL_PORT/v1`, record
   load time and resident memory, stop.
2. Pick the highest mean decode tok/s across code + prose.
3. With the winner, load `fast`, `long`, `max`; for each, record load time and memory, and
   verify one request at ~85% of the context (as 1a's tuner). A preset that fails is
   marked "does not fit".
4. Write the winners into `presets.mac.env`; print a memory/speed table so the user can
   decide whether to move the default to `max` or drop presets.
5. Run the full workload set (`code prose tool long32k long100k`) on the default preset.

All runs append to `bench/results/results.jsonl` with `engine=llama.cpp-metal`, the
llama.cpp commit, and `config` holding quant/MTP/engram/preset. `machine` is the Mac
hostname automatically.

**Benchmarking through the router is not used for results**: a request served by the 3090
via the router would be recorded as `machine=MacBook-Pro.local`. Benchmarks target a
backend directly.

### Error handling summary

| Situation | Result |
|---|---|
| Wrong/missing key | 401 |
| 3090 drops mid-request | Error passes through (502 if connection lost) |
| 3090 down, local start fails/times out | 503 with cause; next request retries the start |
| Local server crashes while serving | In-flight requests error; state → stopped; next request restarts |
| `REMOTE_URL` unset | Router runs local-only and logs a warning |
| Model files / llama-server missing | Router starts, `/router/status` shows it in `local.problem`; local-routed requests get 503 naming the missing file |
| API key missing | Router starts, logs a warning, `/router/status` shows it in `problem`; every `/v1` request gets 503 `router_misconfigured` naming the file; the file is re-read per request, so creating it fixes this without a restart |

## Testing

Unit tests (pytest, no GPU, no network), using aiohttp's test server and fake upstreams
(extend `tests/fake_llama_server.py` or an in-process aiohttp fake):

- Argument builder per preset/MTP/engram; preset file parsing and validation.
- Auth: 401 on bad key; key replaced when forwarding.
- Routing: remote when up; local when down; `X-Router-Backend` set.
- Streaming passthrough: SSE chunks arrive in order and incrementally.
- Client disconnect closes the upstream request.
- Upstream failure mid-stream → error passed through, no retry.
- Health state machine: fail counts, up on one success, stale-after-sleep check.
- Local server lifecycle with a fake llama-server process: single-flight start, readiness
  timeout, crash during load, idle stop, drain-then-stop on 3090 return, restart after
  stop.
- `tune_mac.py` pure helpers (candidate selection, presets file rewriting).

Live (manual, on the Mac): `check_flags.sh` passes; `smoke_test.py` against the local
server; router against a fake 3090 (up, stopped, restarted); `tune_mac.py` run; launchd
agent survives logout/login. The same router test against the real 3090 is Stage 2.

## Done criteria

The 3090 is not running yet (1a's live tasks 10–14 are pending), so 1b is done in two
stages (user's decision).

### Stage 1: Mac-only (this sub-project's gate)

- llama.cpp Metal build passes `check_flags.sh`.
- Tuned `presets.mac.env` committed; `docs/benchmarks.md` shows Mac rows
  (`MacBook-Pro.local`, code/prose/tool/long32k/long100k).
- Expected ballpark (not a gate): ~90 tok/s decode without MTP, ~115 with, on the M5 Max.
- Router runs as a launchd agent; with `REMOTE_URL` empty it serves locally:
  apps at `127.0.0.1:8080/v1` work, cold start on first request, idle stop after
  `IDLE_TIMEOUT_S`.
- Remote/local switching (3090 up → down → up, drain-then-stop, mid-request failure passed
  through) verified against a fake 3090 (a local fake upstream on another port set as
  `REMOTE_URL`), in unit tests and once by hand.
- All unit tests pass on the Mac (the existing `serve.sh`/`tune.py` tests are Linux-only
  and may be skipped on macOS with a clear reason).

### Stage 2: live with the 3090 (after 1a's live tasks)

- `REMOTE_URL` set in `config/router.local.env`; `/router/status` shows remote up.
- Requests go to the 3090; disconnecting Tailscale sends the next request to the Mac;
  reconnecting stops the local server after drain.
- `docs/benchmarks.md` shows Mac rows next to the 3090's.

## Left to the builder

- Exact module boundaries inside `router/`, log format, status JSON field names.
- How to measure resident memory of llama-server on macOS (e.g. `ps -o rss`, or
  `footprint`), as long as the tuner reports it.
- Whether to add `--alias` on the Mac launcher.
- Skipping Linux-only tests on macOS (`pytest.mark.skipif(sys.platform == "darwin")`).
