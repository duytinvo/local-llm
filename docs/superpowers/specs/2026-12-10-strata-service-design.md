# Strata as the 3090's `llm` service — design

Date: 2026-12-10. Branch: `feat/strata-service`. Status: approved by the user 2026-12-10.
Follows sub-project 1c (`docs/strata-eval.md`, PR #11), which recommended adopting Strata with conditions.

## Intent

The 3090 serves Qwen4-35B-A3B to the tailnet (and to the Mac router) through the `llm` systemd user
service, today running tuned llama.cpp. 1c measured Strata v0.2.29 at 1.38–1.42× llama.cpp's decode at
32K and ~2× on long documents, with the same answer quality at matched quant. The user wants the
service to run Strata so every client gets that speed, without clients changing anything.

The user also sends requests over 128K tokens, so Strata must be measured and fitted at 192K
(llama.cpp's `max` preset, 196608) before it replaces llama.cpp.

## Goals

1. **Measure Strata at 192K** (UD-IQ4_XS, `ctx` 196608, the 1c sweep winner `--spec 3 --spec-min-p 0.35`)
   with the `long` workloads (`code prose tool long32k long100k`) and the smoke test, using the 1c runner
   (one short offline run, `llm` restored after).
2. **Choose the Strata preset(s)** from that measurement (decision rule below).
3. **One `llm` service whose engine is chosen by config** (approach A, user's pick): `ENGINE=strata` or
   `ENGINE=llama.cpp`, plus the preset, in a git-tracked `config/llm.env`. Strata serves on
   `127.0.0.1:8080` with the existing key, so `tailscale serve` and the Mac router need no change.
4. **One-command switch and rollback:** `scripts/llm_engine.sh <strata|llama.cpp> [preset]`.
5. **Cut over** to Strata UD-IQ4_XS, then run the real-app checks; roll back if any fails.
6. **Docs:** README (3090 section and status), CLAUDE.md, and the 1c report's "switch" note.
   The README states that Strata serves **one request at a time** (FIFO queue; llama-server ran
   several slots in parallel): concurrent clients take turns. User decision 2026-12-10: clients
   rarely overlap and waiting is fine, so there is no concurrency test or latency bar.

## Non-goals

- UD-IQ3_XXS (user decision: stay on UD-IQ4_XS).
- Anything on the Mac (its local engine, its presets), except the one router health fix below.
- Re-tuning llama.cpp, or a full Strata tuner. Upgrading Strata past the pinned v0.2.29.
- DFlash2, contexts above 196608.

## Anti-goals

- The tailnet endpoint answering requests while Strata is still loading or after its engine died
  (`/health` 200 while not usable).
- A rollback that needs more than one command, or that has bit-rotted (llama.cpp must stay installed,
  tuned and tested).
- The key on a command line, in a log, or in the repo. Anything bound beyond `127.0.0.1`.
- `strata_eval.sh` silently comparing Strata against Strata after the switch.

## Constraints

- RTX 3090 24 GB, 62 GB RAM. Strata UD-IQ4_XS at 128K: peak VRAM 23597 MiB (~670 MiB free per its log),
  10042 of 10240 experts cached on the GPU, peak RSS 37066 MiB. At 192K the KV cache grows; with
  Strata's KV growth the expert cache shrinks, so decode may drop. Expect it; measure it.
- Strata's `/health` always returns 200 with a `"loaded"` field (`strata/terminal/serve/server.py`, the
  `/health` handler); llama-server returns 503 while loading. The Mac router's remote probe
  (`router/health.py`, `_default_probe`) only checks `status == 200`.
- Stopping Strata: a single SIGTERM to the HTTP front gives a clean stop; a second TERM makes it a hard
  kill (1c Task 6 review). systemd's stop sends TERM to the whole cgroup.
- `strata_eval.sh` phase 1 benchmarks "llama.cpp" on 8080 by assumption.
- CLAUDE.md rules: bind 127.0.0.1 only, key from `~/.config/local-llm/key`, bash 5 on Linux, no sudo,
  generated numbers never hand-edited, Strata pinned in `config/strata.env`.

## Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| **A. One `llm` service, engine chosen by `config/llm.env`** | Name `llm` stays everywhere (logs, docs, eval script); choice is in git; one wrapper script. | **Chosen by the user.** |
| B. Two units (`llm-llamacpp`, `llm-strata`) with `Conflicts=` | Explicit, but renames `llm` across docs/scripts/habits; easy to enable both at boot. | Rejected. |
| C. `systemctl --user edit llm` override pointing at Strata | Least code, but config lives outside the repo; preset choice becomes hand edits. | Rejected. |

## Design

### 1. 192K measurement (before anything changes)

- Extend the 1c runner minimally: an `S5` run (UD-IQ4_XS, preset label `max`, ctx 196608, workloads
  `code prose tool long32k long100k`, smoke `--long`), selectable with `strata_eval.sh --only S5
  --skip-sweep` (winner 3 / 0.35 from the 1c sweep rows). Step-down on failure to start: 163840, then
  stop and report (no further fallback — below that, 128K already exists).
- The summary gains a row comparing S5 with S2 (Strata 128K) and with llama.cpp `max`. It is
  written to its own generated file, `bench/results/strata-192k-summary.md`; an S5 run never
  rewrites the 1c summary (`bench/results/strata-summary.md`), and the 1c summary never shows S5.
- Offline window: one Strata load plus five workloads (1c's S2 took a few minutes).

### 2. Preset decision rule (approved by the user 2026-12-10, applied to the S5 numbers)

"192K fits" means all of (our call, same bar as 1c): the server starts at 196608, smoke `--long`
passes, `long100k` completes, and Strata's own swap stays ≤ 64 MiB. The 0.90× comparison is
against S2 (Strata at 128K); S5 vs llama.cpp `max` is reported alongside.

- **192K fits and its `code`/`prose`/`long100k` decode is ≥ 0.90× S2's** → one Strata preset,
  `max` (196608), used for everything.
- **192K fits but slower than that** → Strata presets `long` (131072, default) and `max` (196608),
  switched with `llm_engine.sh strata max` when needed.
- **192K doesn't fit even at 163840** → stop and ask the user (keep llama.cpp for >128K, or not).
- `fast` (32K) is not offered for Strata: 1c showed 128K decodes as fast as 32K.

### 3. Engine selection

- `config/llm.env` (tracked): `ENGINE=strata|llama.cpp`, `PRESET=<name>`. Default after the cutover:
  `ENGINE=strata`, `PRESET=<from the rule>`.
- Strata preset values live in a **generated** file, `config/strata.presets.env` (our call), written by
  `strata_eval.py` like the tuners write `config/presets.env`: `STRATA_QUANT=UD-IQ4_XS`,
  `STRATA_SPEC`/`STRATA_SPEC_MIN_P` (the sweep winner, 3 / 0.35) and `STRATA_<PRESET>_CTX` for the
  presets the decision rule keeps. `config/strata.env` stays the hand-written, pinned build file.
  `config/llm.env`'s `PRESET` is set by `llm_engine.sh` (the cutover runs it with the rule's preset).
- `scripts/serve_llm.sh` (new, what `llm.service` runs): reads `config/llm.env`, then `exec`s
  `scripts/serve.sh <preset>` (llama.cpp) or `scripts/serve_strata.sh <quant> --ctx … --spec …
  --spec-min-p …` in **service mode** (below). Exit 2 on a bad engine/preset.
- `serve_strata.sh` service mode: an explicit flag (e.g. `--service`) that allows port 8080 (the
  8080 refusal stays for every other use), sets `STRATA_PORT=8080`, logs to `logs/strata-service.log`,
  and runs in the foreground for systemd. Stop (our call): the unit uses `KillMode=mixed`, so systemd
  TERMs only the main process; `serve_strata.sh` forwards exactly one TERM to the front, which stops
  the engine and vision reader cleanly; systemd SIGKILLs leftovers after `TimeoutStopSec`.
- **Engine watchdog** (our call): Strata's front stays up when its engine dies; `/health` then says
  `"loaded": false`, and Strata only reloads on the next chat request (and gives up after 3 deaths in
  10 min). In service mode, `serve_strata.sh` polls `/health` after the first load; if `loaded` stays
  false for 30 s, it logs why and exits non-zero (not 2), so `Restart=always` restarts the whole unit.
- `systemd/llm.service`: `ExecStart=@ROOT@/scripts/serve_llm.sh`; keep `Restart=always`,
  `RestartPreventExitStatus=2`; raise `TimeoutStartSec`/`TimeoutStopSec` enough for Strata's load
  and clean stop (builder measures). `install_service.sh` reinstalls it.
- `scripts/llm_engine.sh <strata|llama.cpp> [preset]`: validates, writes the git-ignored `config/llm.local.env` (see the design change below), restarts
  `llm`, waits for a usable server (Strata: `/health` 200 **and** `"loaded": true`; llama.cpp:
  `/health` 200), prints the result. With no args, prints the current engine/preset and health.

**Design change (2026-12-10, user decision): local override.** A rollback rewrote the tracked
`config/llm.env` and left the checkout dirty. Now `config/llm.env` is the tracked default
(`ENGINE=strata`, `PRESET=max`) and `llm_engine.sh` writes only `config/llm.local.env` (git-ignored,
exactly `ENGINE=`/`PRESET=`, atomic, after `serve_llm.sh --dry-run` validates the effective result),
like `config/router.local.env`. The effective value of each key is the local file's if set, else the
tracked file's (`llm_cfg` in `scripts/lib_llm.sh`), used by `serve_llm.sh`, `llm_engine.sh` and the
`strata_eval.sh` guard. A missing local file means no override; a missing `llm.env` is still exit 2
for `serve_llm.sh` unless the local file sets both keys.

### 4. Health semantics for the router

- `router/health.py`: the remote probe treats a 200 whose JSON has `"loaded": false` as **down**
  (llama-server's body has no `loaded` field, so it is unaffected). Tests with the existing fakes.
  This is the only Mac-router change, and it is needed for correct failover during a Strata restart.

### 5. Cutover and checks

1. Merge-ready branch with steps 1–4 and tests green.
2. `llm_engine.sh strata <preset>`; confirm `/health` loaded, tailnet URL answers, Mac router routes
   to remote (`/router/status`).
3. **Real-app checks**, run by the builder from this box through the tailnet URL with the real key
   (a script, `scripts/strata_live_checks.py`, results in the PR): multi-turn tool use (call →
   tool result → answer), parallel tool calls in one turn, tool calls while streaming, thinking-off
   field honoured, a long non-greedy output (temperature 0.7, 2048 tokens) that ends cleanly, an
   unauthenticated request refused (401/403), and a >128K-token request if the preset allows it.
4. **User checklist** (in the PR): editors/agents on the Mac work as before.
5. Any failed check → `llm_engine.sh llama.cpp fast` and report.

### 6. Keeping the eval honest

- `strata_eval.sh` phase 1 refuses to run (exit 2, clear message) unless `config/llm.env` says
  `ENGINE=llama.cpp`, or it switches the service to llama.cpp for the baseline and restores the
  configured engine afterwards. (Builder's call which; the restore trap must restore the configured
  engine either way.)

## Risks

- 192K may not fit or may be much slower: handled by the decision rule.
- Strata crashes under real traffic: the front exiting → `Restart=always`; the engine dying behind a
  live front → the watchdog exits → `Restart=always`. The router health fix keeps the Mac off the 3090
  meanwhile. Rollback is one command.
- Upgrades: unchanged rule — pinned; pack check, smoke test and bench before serving a new version.
- RAM: ~37 GB for Strata leaves less for other work on the box; documented in README/CLAUDE.md.

## Left to the builder

- Exact systemd timeouts; the service-mode flag name; how `serve_llm.sh` passes preset values.
- The live-check script's prompts within the list above.
- Which of the two `strata_eval.sh` phase-1 behaviours to implement.
