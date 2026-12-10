# CLAUDE.md

A private OpenAI-compatible endpoint for Qwen4-35B-A3B via llama.cpp: a Linux RTX 3090
server (sub-project 1a) and a Mac router with an on-demand local fallback (1b). See
README.md for setup and usage.

Status: 1a and 1b are done. 1a runs as the `llm` systemd user service on the 3090, on the
tailnet. 1b was merged via PRs #1 and #3. 1c (Strata on the 3090) is next, and only if the
bench harness shows it is faster and tool calling works.

## Commands

```bash
.venv/bin/pytest -q                       # all tests (pytest.ini: pythonpath = scripts ., asyncio_mode = auto)
.venv/bin/pytest tests/test_router_app.py -q
scripts/check_flags.sh                    # verify llama-server supports every flag we pass
scripts/serve.sh fast --dry-run           # print the llama-server command for a preset (Linux)
.venv/bin/python -m router                # run the Mac router in the foreground
```

## Layout

- `scripts/`
  - Linux 3090: `setup.sh`, `serve.sh`, `tune.py`, `download.sh` → `models.py`.
  - Mac: `setup_mac.sh`, `tune_mac.py`, `router_service.py`, `gpu_limit.py`.
  - Shared: `common.py` (key, base URL, thinking-off body), `smoke_test.py`, `detect_thinking.py`.
- `router/`: aiohttp router (Mac).
  - `app.py`: proxy and routing.
  - `health.py`: remote monitor.
  - `local_server.py`: llama-server lifecycle.
  - `presets.py`: Mac presets → llama-server args.
  - `config.py`
- `bench/`: workloads, harness, report. Results go to `bench/results/results.jsonl` and `docs/benchmarks.md`.
- `config/`
  - `presets.env` (Linux) and `presets.mac.env` are rewritten by the tuners.
  - `router.env`; `router.local.env` is git-ignored.
  - `client.<host>.env` holds the thinking-off field. It's git-ignored, so commit one with `git add -f`.
- Strata evaluation (RTX 3090, separate engine):
  - `scripts/`: `setup_strata.sh`, `serve_strata.sh`, `strata_eval.sh` (+ `strata_eval.py`), `strata_pack_check.py`.
  - `bench/quality.py`, `config/strata.env`, `docs/strata-eval.md`. The `strata/` checkout is git-ignored.
- `docs/superpowers/`
  - `specs/` and `plans/` are the source of truth for design decisions.
  - Read the relevant spec before changing behaviour, and update it when the design changes.
- `tests/`
  - `fake_llama_server.py`, `fake_openai_server.py`: stubs used instead of real servers.
  - Nothing in the test suite needs a GPU or the model.

## Rules and gotchas

- **Security:**
  - llama-server and the router bind `127.0.0.1` only. Remote access is via `tailscale serve` (tailnet-only HTTPS).
  - The API key lives in `~/.config/local-llm/key` (mode 0600). Never put it in the repo, in logs or in command lines.
- **The engram table (`per_layer_token_embd`, ~11.5 GB) must stay in RAM:**
  - Pass `-ot per_layer_token_embd=CPU --load-mode none --lazy-mode off`.
  - llama.cpp removed `--no-mmap` (#28334).
  - `--lazy-mode` defaults to streaming tensors over 4 GiB from disk.
  - After any llama.cpp update, run `scripts/check_flags.sh` before anything else.
- **Shell portability:**
  - `serve.sh` is Linux/bash 5 only.
  - `setup_mac.sh` must stay bash 3.2-compatible: macOS `/bin/bash`, no `${x^^}`, `declare -A`, `mapfile` or `exec {fd}>`.
- **Model files** (`models/`, `*.gguf`) and the `llama.cpp/` checkout are git-ignored. Never commit them.
- **Downloads:** `download.sh` sets `HF_HUB_DISABLE_XET=1`, because Xet stalled on this network.
- **Benchmark numbers come from measurements.** `config/presets*.env` and `docs/benchmarks.md` are written by the tuners. Don't hand-edit numbers.
- **Hardware:** the 3090 is sm_86 (Ampere). Blackwell-only engines (e.g. Basalt) don't run on it.
- **Git:**
  - `master` is the GitHub default branch. Never commit to it directly.
  - All work, Linux and Mac, goes on a feature branch (`feat/…`, `fix/…`, `docs/…`) and lands as a PR into `master`.
  - `feat/3090-baseline` and `feat/mac-router` are merged and deleted. Don't recreate them.
  - Remote: github.com/duytinvo/local-llm (private).
- **Strata eval:**
  - Run `scripts/strata_eval.sh`, never `strata_eval.py` directly. The `.sh` owns stopping and restoring `llm`.
  - The eval takes `llm` (and the tailnet endpoint) offline while it runs.
  - Strata uses `127.0.0.1:8081`, never 8080.
  - Packs are gated by `models/strata/<quant>/.done`. The pack check's accepted differences come from the spec.
- **Workflow:** superpowers skills. Brainstorm → spec → plan → subagent-driven implementation with spec and quality reviews.
