# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

A private OpenAI-compatible endpoint for Qwen4-35B-A3B: a Linux RTX 3090 server running
Strata (llama.cpp as rollback; 1a) and a Mac router with an on-demand local fallback
(Strata, else llama.cpp; 1b). See
README.md for setup and usage.

Status: 1a, 1b and 1c are done. The `llm` systemd user service on the 3090 (on the tailnet)
has run Strata v0.2.29 since 2026-12-10 (preset `max`, 192K); llama.cpp is the rollback
engine. Ollama was evaluated on the 3090 and failed the replace-Strata bar (see README). 1b was merged via PRs #1 and #3. The Mac router starts Strata as its default local
engine, with a llama.cpp fallback, and treats a remote `/health` with `"loaded": false` as
down. Design: `docs/superpowers/specs/2026-12-10-strata-service-design.md`.

## Commands

```bash
.venv/bin/pytest -q                       # all tests (pytest.ini: pythonpath = scripts ., asyncio_mode = auto)
.venv/bin/pytest tests/test_router_app.py -q
scripts/check_flags.sh                    # verify llama-server supports every flag we pass
scripts/serve.sh fast --dry-run           # print the llama-server command for a preset (Linux)
scripts/llm_engine.sh                     # which engine/preset the llm service runs (Linux)
scripts/llm_engine.sh strata [preset]     # switch engine; rollback: scripts/llm_engine.sh llama.cpp fast
.venv/bin/python -m router                # run the Mac router in the foreground
curl -s 127.0.0.1:8080/router/status      # remote health, local engine state, fallback reason
.venv/bin/python -m bench.run --engine llama.cpp --engine-version <sha> --preset fast \
  --workloads code prose tool long32k long100k   # appends results.jsonl, rewrites docs/benchmarks.md
```

- Because of `pythonpath = scripts .`, router and bench code import shared helpers as `from common import ...`, not `scripts.common`.
- `tests/test_serve.py` only runs on Linux. `tests/test_setup_mac.py` only runs where `/bin/bash` is 3.2. Each skips itself elsewhere.

## How the router works (Mac, `router/`)

- `__main__.py` wires the parts together:
  - `load_config()` reads `router.env`, then `router.local.env`, then the environment.
  - `make_engines()` returns the Strata engine and the llama.cpp fallback.
  - These feed `LocalServer`, `RemoteHealth` and `make_app`.
- Each `/v1` request in `app.proxy`:
  1. Checks the key with `hmac.compare_digest`. The key file is re-read until it exists; until then `/v1` returns 503.
  2. `pick_backend(health.fresh_state())`: if the remote is `up` it goes there, otherwise local.
  3. For local, `local.ensure_ready(abandon=...)` starts the engine. Only one start runs at a time. The request falls back to the remote if the remote came back while it waited.
  4. The request is proxied inside `local.lease()`, which counts in-flight requests.
  5. Responses stream and carry `X-Router-Backend`.
- `RemoteHealth`:
  - Marks the remote down after `HEALTH_FAILS_DOWN` failures. Down listeners then abort the remote requests still in flight (`UpstreamAborted`). There's no read timeout, because a long prefill sends nothing for minutes.
  - Marks it up only after `HEALTH_UP_CONFIRM` successes. The on-up hook calls `local.request_stop()`, which drains leases first. If the remote goes down again, `cancel_stop()` calls off a stop that's still draining.
- `LocalServer` also runs `idle_watch` (stops the engine after `IDLE_TIMEOUT_S`) and `reap_orphan` (kills an engine left over from a router crash, found via the pid file and its command line). It starts and stops the engine as a whole process group.
- Much of the code in `local_server.py` exists to handle race conditions: start/stop overlap, flapping, cancellation. Its tests are in `tests/test_router_local.py`, against the fake servers. Keep the single-flight and shield patterns when you change it.

## Layout

- `scripts/`
  - Linux 3090: `setup.sh`, `serve.sh`, `tune.py`, `download.sh` → `models.py`.
  - Linux service: `serve_llm.sh` (what `llm.service` runs; reads `config/llm.env`, then
    `config/llm.local.env`),
    `llm_engine.sh` (switch engine/preset), `lib_llm.sh` (shared parser and unit renderer),
    `strata_live_checks.py` (live checks against the service).
  - Mac: `setup_mac.sh`, `tune_mac.py`, `router_service.py`, `gpu_limit.py`.
  - Shared: `common.py` (key, base URL, thinking-off body), `smoke_test.py`, `detect_thinking.py`.
- `router/`: aiohttp router (Mac).
  - `app.py`: proxy and routing.
  - `health.py`: remote monitor.
  - `local_server.py`: local engine lifecycle (start, leases, drain, stop) and the sticky fallback to llama.cpp.
  - `strata.py`: Strata profile generation and checks, run profile, command, env, ready check; CLI (`generate`, `scrub-keys`, `check`, `fetch-mmproj`).
  - `engines.py`: `Engine`, `EngineError`, `make_engines` (Strata first, llama.cpp fallback).
  - `presets.py`: Mac presets → llama-server args.
  - `config.py`
- `bench/`: workloads, harness, report. Results go to `bench/results/results.jsonl` and `docs/benchmarks.md`.
- `config/`
  - `presets.env` (Linux) and `presets.mac.env` are rewritten by the tuners.
  - `llm.env` (`ENGINE`, `PRESET` for the 3090 service) is the tracked default (Strata `max`).
    `llm.local.env` overrides it per key; it is git-ignored and written only by `llm_engine.sh`.
  - `strata.presets.env` is generated from the Strata eval; don't hand-edit.
  - `router.env`; `router.local.env` is git-ignored.
  - `strata.mac.json` is generated by `setup_mac.sh` and git-ignored.
  - `client.<host>.env` holds the thinking-off field. It's git-ignored, so commit one with `git add -f`.
- Strata evaluation (RTX 3090, separate engine):
  - `scripts/`: `setup_strata.sh`, `serve_strata.sh`, `strata_eval.sh` (+ `strata_eval.py`), `strata_pack_check.py`.
  - `bench/quality.py`, `config/strata.env`, `docs/strata-eval.md`. The `strata/` checkout is git-ignored.
- Ollama vs Strata (3090; verdict FAIL, Strata stays):
  - `scripts/`: `setup_ollama.sh`, `engine_compare.sh` (+ `engine_compare.py`); `bench/concurrency.py`
    (two_agents, chat_behind_doc); `config/ollama.env`.
  - Results: `bench/results/engine-compare-summary.md`; spec `docs/superpowers/specs/2026-12-10-ollama-3090-design.md`.
- `docs/superpowers/`
  - `specs/` and `plans/` are the source of truth for design decisions.
  - Read the relevant spec before changing behaviour, and update it when the design changes.
- `tests/`
  - `fake_llama_server.py`, `fake_strata_server.py`, `fake_openai_server.py`: stubs used instead of real servers.
  - Nothing in the test suite needs a GPU or the model.

## Rules and gotchas

- **Security:**
  - llama-server and the router bind `127.0.0.1` only. Remote access is via `tailscale serve` (tailnet-only HTTPS).
  - The API key lives in `~/.config/local-llm/key` (mode 0600). Never put it in the repo, in logs or in command lines.
- **Strata key:** it goes in only through the `STRATA_API_KEY` environment variable. Never argv, and never a file the router writes.
- **`config/strata.mac.json` is generated** (`python -m router.strata generate`). Don't hand-edit it; re-run `setup_mac.sh`.
- **Engine fallback is sticky:** once the router falls back to llama.cpp it stays there until the router restarts.
- **The engram table (`per_layer_token_embd`, ~11.5 GB) must stay in RAM:**
  - Pass `-ot per_layer_token_embd=CPU --load-mode none --lazy-mode off`.
  - llama.cpp removed `--no-mmap` (#28334).
  - `--lazy-mode` defaults to streaming tensors over 4 GiB from disk.
  - After any llama.cpp update, run `scripts/check_flags.sh` before anything else.
- **Shell portability:**
  - `serve.sh` is Linux/bash 5 only.
  - `setup_mac.sh` must stay bash 3.2-compatible: macOS `/bin/bash`, no `${x^^}`, `declare -A`, `mapfile` or `exec {fd}>`.
- **Model files** (`models/`, `*.gguf`, `packs/` with Strata's prepared data), `logs/` and the `llama.cpp/` checkout are git-ignored. Never commit them.
- **Linux ops:**
  - `systemd/llm.service` is installed by `install_service.sh` (`journalctl --user -u llm -f`).
  - `expose.sh` publishes the service with `tailscale serve`. `expose.sh --off` resets *all* serve config on that host.
- **Downloads:** `download.sh` sets `HF_HUB_DISABLE_XET=1`, because Xet stalled on this network.
- **Benchmark numbers come from measurements.** `config/presets*.env` and `docs/benchmarks.md` are written by the tuners. Don't hand-edit numbers.
- **Hardware:** the 3090 is sm_86 (Ampere). Blackwell-only engines (e.g. Basalt) don't run on it.
- **Git:**
  - `master` is the GitHub default branch. Never commit to it directly.
  - All work, Linux and Mac, goes on a feature branch (`feat/…`, `fix/…`, `docs/…`) and lands as a PR into `master`.
  - `feat/3090-baseline` and `feat/mac-router` are merged and deleted. Don't recreate them.
  - Remote: github.com/duytinvo/local-llm (private).
- **Switching engines (3090):** only with `scripts/llm_engine.sh`. It writes only the git-ignored
  `config/llm.local.env`, never the tracked default `config/llm.env` (change that one by commit,
  when the deployed default changes). Don't hand-edit `config/strata.presets.env`. Strata serves one
  request at a time (FIFO) and takes ~37 GB RAM.
- **Strata eval:**
  - Run `scripts/strata_eval.sh`, never `strata_eval.py` directly. The `.sh` owns stopping and restoring `llm`.
  - The eval takes `llm` (and the tailnet endpoint) offline while it runs.
  - Strata uses `127.0.0.1:8081`, never 8080. The service now runs Strata on 8080, but the
    eval's own instance still uses 8081.
  - The eval refuses to run unless the effective `ENGINE` (`config/llm.env`, then
    `config/llm.local.env`) is `llama.cpp`: switch back first.
  - Packs are gated by `models/strata/<quant>/.done`. The pack check's accepted differences come from the spec.
- **Engine comparison (Ollama):**
  - Run `scripts/engine_compare.sh`, never `engine_compare.py` directly. The `.sh` takes `llm` (and the
    tailnet endpoint) offline and restores it.
  - Ports: 8081 Strata, 8082 llama.cpp, 11434 Ollama. Never 8080.
  - Ollama lives in `~/.local/ollama-<ver>` (`setup_ollama.sh`); its merged GGUF is under git-ignored `models/`.
- **Workflow:** superpowers skills. Brainstorm → spec → plan → subagent-driven implementation with spec and quality reviews.
