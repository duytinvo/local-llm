# local-llm

A private, OpenAI-compatible LLM endpoint for a local assistant: **Qwen4-35B-A3B**
(MoE, ~3B active, vision) served by Strata on both machines, with llama.cpp as the fallback
(and the 3090's rollback engine), tuned for decode speed.

- **Linux / RTX 3090 (24 GB)**: the main server, running Strata since 2026-12-10 (llama.cpp
  is the rollback engine). UD-IQ4_XS, 196608-token context, MTP speculative decoding. Exposed
  to your tailnet over HTTPS.
- **MacBook (M5 Max, 64 GB)**: a router on `127.0.0.1:8080` that forwards to the 3090 when
  it is reachable. When it isn't, the router starts a local engine on demand (Strata on Metal,
  falling back to llama-server) and stops it again once the 3090 is back, or after it has been
  idle.

Apps on either machine use the same endpoint and never need to know which backend answered:

```
http://127.0.0.1:8080/v1        API key: ~/.config/local-llm/key
```

```
 Mac app ──► router :8080 ──(3090 up)──► https://<linux-host>.<tailnet>.ts.net ──► Strata :8080 (3090)
                         └─(3090 down)─► Strata :8081 (Metal, started on demand; llama-server if Strata fails)
```

## Status

| Sub-project | What | State |
|---|---|---|
| 1a | 3090 baseline: build, presets, benchmark harness, tuner, systemd, Tailscale | live: tuned, running as a service, on the tailnet |
| 1b | Mac server + router | merged (#1, #3); tuned on the M5 Max; Strata is now its default local engine, with llama.cpp fallback |
| 1c | [Strata](https://github.com/Niko1221/Strata) engine on the 3090 | switched 2026-12-10: the `llm` service runs Strata v0.2.29, preset `max` (192K); see "Strata on the 3090" and `docs/superpowers/specs/2026-12-10-strata-service-design.md` |
| — | Ollama vs Strata on the 3090 | evaluated 2026-12-10 (#20): Ollama 0.40.21 rejected, Strata stays; see "Ollama vs Strata on the 3090" |

Architecture diagrams: [`docs/architecture.md`](docs/architecture.md). Designs and plans: `docs/superpowers/specs/`, `docs/superpowers/plans/`.
Research notes: `docs/research/`. Benchmarks: `docs/benchmarks.md`.

## Use it

```python
from openai import OpenAI
from pathlib import Path

client = OpenAI(base_url="http://127.0.0.1:8080/v1",
                api_key=Path("~/.config/local-llm/key").expanduser().read_text().strip())
model = client.models.list().data[0].id          # the GGUF name; differs per machine
r = client.chat.completions.create(
    model=model,
    messages=[{"role": "user", "content": "Hello"}],
    extra_body={"chat_template_kwargs": {"enable_thinking": False}},   # thinking off; see below
)
print(r.choices[0].message.content)
```

Streaming, tool calls and images (`image_url` content parts) all work the same way. Other
apps (chat UIs, editors, agents) use the same three things: pick "OpenAI-compatible", then
enter the base URL `http://127.0.0.1:8080/v1`, the key and the model id from `/v1/models`.

**From the shell.** This sends the key through a header file, so it stays out of argv and
shell history:

```bash
curl -s http://127.0.0.1:8080/v1/chat/completions \
  -H @<(printf 'Authorization: Bearer %s\n' "$(cat ~/.config/local-llm/key)") \
  -H 'Content-Type: application/json' \
  -d '{"model":"local","messages":[{"role":"user","content":"What is 17*23?"}],
       "chat_template_kwargs":{"enable_thinking":false}}'
```

**First request after an idle period.** On the Mac, the router starts the local engine on
the first request and stops it after `IDLE_TIMEOUT_S` (600 s) without requests. That first
request waits for the engine to load: about 10–30 s for Strata, more on a cold disk. To load
it ahead of time, send any small request (the curl above will do). Then
`curl -s 127.0.0.1:8080/router/status` shows `"state": "ready"` under `local`.

**Thinking off:** `scripts/detect_thinking.py` finds the request field that turns Qwen's
thinking off and writes it as `THINKING_OFF_JSON=...` to `config/client.$(hostname -s).env`
(falling back to `config/client.env`). Merge that JSON into the request body (in the
OpenAI SDK, `extra_body=`). On both machines today it is
`{"chat_template_kwargs":{"enable_thinking":false}}`, the value used above.

## Linux / 3090 setup

Ubuntu 24.04, NVIDIA driver installed. `setup.sh` is idempotent and uses sudo for apt.

```bash
scripts/setup.sh              # CUDA toolkit 13, Tailscale, venv, llama.cpp (sm_86), API key
scripts/check_flags.sh        # every required llama-server flag must print "ok"
scripts/download.sh           # ~33 GB to models/ (--verify-only to just check sizes)
sudo tailscale up --operator=$USER   # then enable MagicDNS + HTTPS certs in the admin console

scripts/serve.sh fast &       # first run; then:
.venv/bin/python scripts/detect_thinking.py
.venv/bin/python scripts/smoke_test.py         # basic, stream, tools, vision
kill %1

.venv/bin/python scripts/tune.py               # ~1–2 h; rewrites config/presets.env + docs/benchmarks.md

scripts/install_service.sh    # systemd user service "llm" (runs scripts/serve_llm.sh), linger on: starts at boot
scripts/expose.sh             # tailscale serve: https://<linux-host>.<tailnet>.ts.net/v1
                              # (--off removes it, but resets *every* tailscale serve config on the host)
```

**llama.cpp presets** (the rollback engine; `config/presets.env`, written by the tuner; all use MTP depth 2 and q8_0 KV).
Decode speeds were measured on the 3090 with llama.cpp f7c9e791e (details in `docs/benchmarks.md`):

| preset | context | expert layers on CPU | code / prose tok/s | ~97K-token doc | for |
|---|---|---|---|---|---|
| `fast` | 32K | 0 | 193 / 143 | n/a | everyday chat and code (rollback default) |
| `long` | 128K | 7 | 141 / 102 | 132 tok/s, 55 s to first token | documents, codebases |
| `max` | 192K | 11 | 123 / 92 | 120 tok/s, 65 s to first token | very large inputs |

The tuner only accepts configs that leave ≥ 768 MiB of VRAM free. Configs with less loaded
fine but crashed later with CUDA OOM on new request shapes.

**Service:**
- The `llm` unit runs `scripts/serve_llm.sh`, which reads `ENGINE` and `PRESET` from
  `config/llm.env` (tracked default: Strata `max`), overridden key by key by
  `config/llm.local.env` (git-ignored) when it exists. `scripts/lib_llm.sh` holds the shared
  parser and unit renderer.
- Logs: `journalctl --user -u llm -f`; Strata also writes `logs/strata-service.log`, which
  is never rotated: truncate it by hand now and then, with the service stopped.
- Restart: `systemctl --user restart llm`. `Restart=always` brings it back after a crash.
- Stop: `systemctl --user stop llm`. `Restart=always` doesn't undo an explicit stop. It
  starts again at boot, or with `systemctl --user start llm`.
- Watchdog: if Strata reports `loaded: false` for 30 s after its first load, the service
  exits 3 and systemd restarts it. So an authenticated `POST /unload` to Strata restarts the
  unit after 30 s; to free the GPU, stop the service instead.
- Binds `127.0.0.1` only and always requires the key.

**Switch engine or preset** (only with `llm_engine.sh`):

```bash
scripts/llm_engine.sh                     # status (the effective engine and preset)
scripts/llm_engine.sh strata [preset]     # Strata (preset from config/strata.presets.env)
scripts/llm_engine.sh llama.cpp fast      # rollback; llama.cpp presets fast / long / max
```

`llm_engine.sh` writes the git-ignored `config/llm.local.env` and never touches the tracked
`config/llm.env`, so a switch or rollback leaves `git status` clean. To go back to the tracked
default, run `scripts/llm_engine.sh strata max` (or delete `config/llm.local.env` and restart `llm`).

**One request at a time:** Strata serves a single request at once (FIFO queue), so
concurrent clients take turns. Strata also takes ~37 GB RAM; heavy jobs on the box can push
it into swap. The Mac router treats a remote `/health` with `"loaded": false` as down.

## Strata on the 3090

Live engine since 2026-12-10: Strata v0.2.29 (pinned in `config/strata.env`), UD-IQ4_XS, one
preset, `max` = 196608 context, MTP spec 3 / min-p 0.35, generated into
`config/strata.presets.env`. Measured at 192K (`bench/results/strata-192k-summary.md`):

| engine | code | prose | tool | long32k | long100k | ~97K-token doc, first token |
|---|---|---|---|---|---|---|
| Strata `max` | 275.5 | 203.9 | 428.7 | 274.8 | 253.1 | 23.7 s |
| llama.cpp `max` | 123.2 | 91.7 | 197.8 | 127.1 | 120.1 | 64.9 s |

(decode tok/s; 2.11-2.24x.) Peak VRAM 23596 MiB, peak RSS 37070 MiB, Strata swap 0. On code,
prose and long100k, 192K decode is within ±6% of Strata at 128K (tool was 1.14×), hence a
single preset.

- **Live checks** (`scripts/strata_live_checks.py`, through the tailnet URL, 2026-12-10):
  multi_turn_tools, parallel_tools, stream_tools, thinking_off, long_sampled, auth_required
  and over_128k all passed. Checks run at temperature 0 (except long_sampled), and
  parallel_tools passes if any of 3 tries makes two or more calls: in one sample the model
  sometimes chooses a single call.
- **Re-measure presets:** switch to llama.cpp first (the eval refuses to run unless
  `ENGINE=llama.cpp`), then `scripts/strata_eval.sh --only S5 --skip-sweep`.
- **Upgrades:** Strata stays pinned. Run the pack check, smoke test and bench before serving
  a new version. Full evaluation: `docs/strata-eval.md`.

## Strata on the 3090 (evaluation)

Sub-project 1c measured upstream Strata v0.2.29 (3f72fa282) against the tuned llama.cpp
presets above, with the same harness, workloads and UD-IQ4_XS weights. Full report and
recommendation: `docs/strata-eval.md`; generated summary: `bench/results/strata-summary.md`.

| UD-IQ4_XS, MTP spec 3 / min-p 0.35 | llama.cpp | Strata | ratio |
|---|---|---|---|
| code / prose tok/s at 32K (`fast`) | 193.2 / 143.0 | 267.0 / 202.9 | 1.38× / 1.42× |
| ~97K-token doc at 128K (`long`): decode | 132.4 tok/s | 260.0 tok/s | 1.96× |
| ~97K-token doc at 128K (`long`): time to first token | 55.2 s | 24.0 s | 0.43× |
| quality (35 scored prompts) | 94.3% | 94.3% | same |

Tool calls, streaming and vision (on the CPU) pass. Peak VRAM 23,597 MiB (about 23 GiB) at 128K, and Strata
itself never swapped. Single runs vary by about ±10%. Strata's pack stores 272 small tensors
as BF16 instead of the GGUF's types (experts, attention, embedding and head are unchanged);
the spec accepts these as matched.

```bash
scripts/setup_strata.sh       # pinned upstream build (sm_86), UD-IQ3_XXS download, packs + type check
scripts/serve_strata.sh UD-IQ4_XS --ctx 32768   # manual run on 127.0.0.1:8081 (stop llm first)
scripts/strata_eval.sh        # the whole evaluation; takes llm (and the tailnet) offline, then restores it
```

Since 2026-12-10 `llm.service` runs Strata (see "Strata on the 3090" above); llama.cpp stays installed for rollback.

## Ollama vs Strata on the 3090 (evaluation)

Could Ollama replace Strata as the 3090 engine? **No (FAIL).** On the verdict config (`ollama-2`: 2 parallel
slots of 131072) decode was 0.37× (code), 0.46× (prose) and 0.22× (long100k) of Strata, and long100k
time to first token was 2.01×. `two_agents` took 1.65× Strata's wall time (7.9 s against Strata's serial
4.7 s). A short chat request behind a long document waited 43.9 s for its first token (bar: 5.0 s).
Ollama 0.40.21 put only about 19 of 30 GB on the GPU. It passed function (all live checks except
auth, which needs a proxy because Ollama has no API key), context (96,445 prompt tokens, not
truncated) and swap. The `llama.cpp-np2` config (2 slots of 131072) ran out of GPU memory at start.
Strata stays the 3090 engine. Full tables: `bench/results/engine-compare-summary.md`;
design: `docs/superpowers/specs/2026-12-10-ollama-3090-design.md`; other numbers: `docs/benchmarks.md`.

- **Install:** `scripts/setup_ollama.sh` (pinned and checksummed, no sudo) unpacks Ollama into
  `~/.local/ollama-<ver>` and merges the split GGUF into `models/ollama/` (git-ignored). Versions and paths
  are in `config/ollama.env`.
- **Env:** the run sets `OLLAMA_HOST=127.0.0.1:11434`, flash attention, q8_0 KV cache and
  `OLLAMA_NUM_PARALLEL` per config. Ollama has no API key, so a remote setup would need a proxy.
- **llama.cpp `max`** (no `-np`, as the rollback service) ran 4 slots sharing its 196608 KV pool
  by default. In that run its short chat behind the long document got a first token in 4.9 s but
  then decoded at 7.3 t/s (done at 74.9 s), and `two_agents` took 7.2 s (1.51× Strata). The
  summary file labels it 1 slot because it predates the parser fix; the server log shows
  `n_slots = 4`.
- **Disk:** `ollama create` copies the merged GGUF into `models/ollama/store`, a second ~30 GB copy
  next to the ~30 GB `models/ollama/Qwen4-35B-A3B-UD-IQ4_XS.gguf`. `ollama rm` the models (or
  delete the store) to reclaim it.
- **Re-run:** `scripts/engine_compare.sh [--only cfg,...] [--runs 3] [--skip-live]`. It takes `llm` (and
  the tailnet endpoint) offline, runs each engine alone on 8081 (Strata), 8082 (llama.cpp) and 11434
  (Ollama), writes the summary, and restores `llm`.

## Mac setup

Apple silicon. `setup_mac.sh` is idempotent, bash 3.2-safe and never runs sudo: it prints
any sudo commands (GPU wired-memory limit) as TODOs at the end.

```bash
scripts/setup_mac.sh          # venv, llama.cpp (Metal), Strata, key, preset's model files, GPU limit, Tailscale check
echo 'REMOTE_URL=https://<linux-host>.<tailnet>.ts.net' > config/router.local.env
.venv/bin/python scripts/router_service.py install   # launchd agent: starts the router at login
.venv/bin/python scripts/router_service.py status
```

- **The API key must match.** Copy `~/.config/local-llm/key` from the Linux box to the Mac.
- **Router settings:** `config/router.env`. Machine-specific overrides go in
  `config/router.local.env` (git-ignored).
- **Local presets:** `config/presets.mac.env`. The router uses `LOCAL_PRESET` (default
  `max`). Re-tune with `.venv/bin/python scripts/tune_mac.py` (`--quick` for a short run).
- **Tuned winner** (`tune_mac.py`, 2026-12-09, llama.cpp-metal f7c9e791e): UD-Q4_K_XL,
  engram table on the GPU, MTP depth 1, q8_0 KV, GPU limit 56 GiB. All three presets
  (`fast` 32K, `long` 128K, `max` 192K) share it; only the context differs. Measured on
  `long` (details in `docs/benchmarks.md`):

  | code / prose tok/s | tool calls tok/s | ~32K-token doc | ~97K-token doc | RSS |
  |---|---|---|---|---|
  | 91 / 78 | 139 | 114 tok/s, 20 s to first token | 84 tok/s, 82 s to first token | ~26 GiB |

- **Local engine:** `LOCAL_ENGINE` in `config/router.env` is `strata` (default) or `llama.cpp`.
  Other settings: `STRATA_BIN` (default `~/.local/bin/strata`), `STRATA_PROFILE` (default
  `config/strata.mac.json`, generated and git-ignored) and `STRATA_READY_TIMEOUT_S` (300).
  Strata counts as ready when `/health` returns 200 with `"loaded": true`.
- **Strata setup:** step 5b of `setup_mac.sh` installs Strata (its `install.sh`, user-space)
  if missing, fetches `mmproj-BF16.gguf` (checksum-verified) into the model folder, prepares
  Strata's data from our model files, generates `config/strata.mac.json`, scrubs plain-text
  keys from Strata's saved launch configs, and prints the Strata version. Failures there
  are non-fatal: the router falls back to llama.cpp.
- **Fallback to llama.cpp:** if Strata fails to start (exits while loading, isn't ready within
  `STRATA_READY_TIMEOUT_S`, the binary or profile is missing, or the profile is stale after
  `strata update`) or exits on its own after becoming ready, the router switches to
  llama-server and stays on it until the router restarts. A missing key, a port in use or a
  router shutdown don't trigger the switch. `/router/status` shows `local.engine`
  (`configured`, `in_use`, `fallback_reason`), and `local.problem` names a Strata problem
  with "(falls back to llama.cpp)".
- **The key and Strata:** the key reaches Strata only through the `STRATA_API_KEY`
  environment variable, never argv or a file the router writes. The run profile for each
  start is `logs/strata-run.json` (mode 0600, no key).
- **Updating Strata is manual:** run `strata update`, stop the router's local engine (e.g.
  stop the router service), re-run `scripts/setup_mac.sh` (until then a version mismatch
  makes the profile stale and the router falls back), then re-run the bench. The setup
  skips preparing Strata while the local engine is running (two engines don't fit in
  memory) and lists it as a to-do.
- **Engine comparison:** Strata, llama.cpp and Ollama (GGUF and MLX) were benchmarked back to
  back on the M5 Max (`long` preset, thinking off, `run=ollama-comparison`). See
  [Engine comparison](#engine-comparison) below, and [`docs/benchmarks.md`](docs/benchmarks.md)
  for every run.
- **Ollama for the bench** (not a router engine). Setup notes from the comparison:
  - **Model file:** Ollama rejects our split GGUF ("has 1 shards, expected 2"). Merge it once
    with `llama.cpp/build/bin/llama-gguf-split --merge <first part> <out>.gguf`. Build that
    tool with `cmake --build build --target llama-gguf-split` in `llama.cpp/`, because
    `setup_mac.sh` only builds `llama-server`.
  - **Server:** the comparison ran `OLLAMA_HOST=127.0.0.1:11434 OLLAMA_FLASH_ATTENTION=1
    OLLAMA_KV_CACHE_TYPE=q8_0 ollama serve`, which applied to both Ollama rows. Ollama at its
    defaults may give different numbers.
  - **Context:** set `PARAMETER num_ctx 131072` (and `temperature 0`) in the Modelfile. Otherwise the long-document
    tests are cut short, and the harness now fails them for it.
  - **Thinking off:** pass `--extra-body '{"reasoning_effort":"none"}'`. `think: false` and
    `chat_template_kwargs` don't turn it off on the OpenAI endpoint. Ollama streams
    thinking output as `reasoning`.
  - **Model id:** Ollama lists models with a `:latest` suffix, so use
    `--model <name>:latest`.
  - **MLX build:** `qwen4:35b-a3b-nvfp4`, which runs on Ollama's MLX runner.
- **Strata helper CLI** (`.venv/bin/python -m router.strata …`; `setup_mac.sh` runs these,
  but each can be run on its own):
  - `check`: are the Strata binary and `config/strata.mac.json` present, and is the profile
    current for the installed Strata (version and paths)?
    Prints the problem and exits 1 if not.
  - `generate --model-dir <dir> [--state-dir …] [--out …]`: rebuild the profile from
    Strata's saved launch config for that model folder.
  - `fetch-mmproj <model-dir>`: download and verify `mmproj-BF16.gguf` (Strata's picture
    reader); a bad download is removed.
  - `scrub-keys [--state-dir …]`: remove plain-text API keys from Strata's saved launch
    configs.
- **Status:** `curl -s 127.0.0.1:8080/router/status` shows remote health, local server
  state, and where requests are going. Every response carries an `X-Router-Backend:
  remote|local` header.
- **Watch the local engine:** Strata comes with a live terminal dashboard. Run it while the
  router's local engine is up. It passes the key through an environment variable, never argv:

  ```bash
  STRATA_MONITOR_KEY="$(cat ~/.config/local-llm/key)" ~/.local/bin/strata monitor \
    --url http://127.0.0.1:8081 --credential-env STRATA_MONITOR_KEY
  ```

  - **Views:** `1`–`6` switch views (Overview, Serving, Requests, Engine, Hardware, Logs),
    `r` refreshes and `q` quits.
  - **Snapshot:** `--once` prints one snapshot instead of the dashboard (`--json` for
    machine-readable output).
  - **When it shows nothing:** it watches Strata on `LOCAL_PORT` (8081) directly. When the
    engine is stopped (idle, or the 3090 is up) it can't connect. After a fallback to
    llama-server there is no Strata to watch; use `/router/status` and `logs/` instead.
- **Turn the local model off:**
  - **Do nothing:** the router stops the engine by itself after `IDLE_TIMEOUT_S` (600 s)
    with no requests.
  - **Stop the engine now, keep the router:**
    `launchctl kickstart -k gui/$(id -u)/com.local-llm.router` restarts the router.
    Shutting down stops the engine cleanly. The router comes back on `:8080` with the engine
    stopped, and the next request starts it again. This also clears a sticky fallback to
    llama.cpp.
  - **Turn everything off:** `.venv/bin/python scripts/router_service.py uninstall` stops the
    router and its engine, and keeps it from starting at login. `install` turns it back on.
  - **Don't kill the Strata process directly.** The router counts an engine exit it didn't
    ask for as a Strata failure and switches to llama-server until the router restarts.

## Engine comparison

Decode tok/s, greedy, thinking off, 512 max tokens, median of 3. The last column is the time
to first token on the ~97K-token document. The figures are copied from the measured rows in
`bench/results/results.jsonl`; see [`docs/benchmarks.md`](docs/benchmarks.md) for every run.

**RTX 3090 (`aiml`), 2026-12-10, back to back, one engine loaded at a time**
(`bench/results/engine-compare-summary.md`). All engines run our UD-IQ4_XS. Strata and
llama.cpp use the `max` preset (192K context). Ollama runs with flash attention and a q8_0 KV
cache, and fits only about 19 of 30 GB on the GPU.

| engine | code | prose | tool | long32k | long100k | ~97K-token doc, first token |
|---|---|---|---|---|---|---|
| Strata v0.2.29 3f72fa282 (MTP 3 / 0.35) | 266.9 | 214.5 | 439.1 | 281.5 | 249.3 | 23.1 s |
| Ollama 0.40.21 GGUF (1 slot, 196608) | 107.8 | 107.3 | — | 83.6 | 56.7 | 35.8 s |
| Ollama 0.40.21 GGUF (2 slots, 131072) | 100.0 | 98.7 | — | 79.0 | 55.6 | 46.5 s |
| llama.cpp f7c9e791e | 124.8 | 89.9 | 195.9 | 132.1 | 117.3 | 67.2 s |

- Ollama's tool call shows no decode rate, for the same reason as on the Mac (below).
- Strata and llama.cpp measured within about 5% of this in the earlier 192K fit run
  (`bench/results/strata-192k-summary.md`): Strata 275.5 / 203.9 / 428.7 / 274.8 / 253.1 and
  23.7 s; llama.cpp 123.2 / 91.7 / 197.8 / 127.1 / 120.1 and 64.9 s.

**MacBook M5 Max (64 GB), `long` preset (128K context), 2026-12-10, back to back, one engine
loaded at a time** (`run=ollama-comparison`). Strata, llama.cpp and Ollama GGUF run our
UD-Q4_K_XL; Ollama MLX runs Ollama's own NVFP4 build, so it isn't like-for-like.

| engine | code | prose | tool | long32k | long100k | ~97K-token doc, first token |
|---|---|---|---|---|---|---|
| Strata 0.1.77 (vision on) | 99.8 | 99.8 | 149.0 | 111.1 | 94.1 | 40.2 s |
| Ollama 0.40.21 MLX (NVFP4) | 110.0 | 80.1 | 126.3 | 123.6 | 108.9 | 81.0 s |
| Ollama 0.40.21 GGUF | 87.0 | 86.5 | — | 83.2 | 66.3 | 65.6 s |
| llama.cpp 9aeaa889c | 95.5 | 84.6 | 142.6 | 91.9 | 80.7 | 87.4 s |

- Ollama GGUF's tool call shows no decode rate. Ollama sends the whole call in one chunk, so
  there is nothing to time between tokens.
- Single runs vary by about ±10%. Strata on the Mac measured faster earlier the same day with
  vision off: 110.8 / 107.9 / 179.1 / 127.9 / 120.4, and 30.0 s.

## Benchmark any endpoint

```bash
.venv/bin/python -m bench.run --engine llama.cpp \
  --engine-version $(git -C llama.cpp rev-parse --short HEAD) \
  --preset fast --workloads code prose tool long32k long100k
```

Results are appended to `bench/results/results.jsonl` and summarised in `docs/benchmarks.md`.

## Operate

- **Tests:** `.venv/bin/pytest -q`, or one file with `.venv/bin/pytest tests/test_router_app.py -q`.
  No GPU or model is needed: the tests use stub servers in `tests/`. The `serve.sh` tests
  run only on Linux, and the `setup_mac.sh` tests only where `/bin/bash` is 3.2.
- **Contributing:** work goes on a `feat/…`, `fix/…` or `docs/…` branch and lands as a PR
  into `master`. `CLAUDE.md` has the repo's rules and gotchas and an overview of how the
  router works.
- **Logs:** `logs/` (server, router, local server). On Linux the service logs to
  `journalctl --user -u llm -f`.
- **Updating llama.cpp:** re-run the setup script, then `scripts/check_flags.sh`, then re-tune.
  Upstream renames flags. For example `--no-mmap` became `--load-mode none`, and the new
  `--lazy-mode` must be `off` to keep the engram table resident.
- **Slow model downloads:** `download.sh` disables HF Xet by default because it stalled on
  this network.
