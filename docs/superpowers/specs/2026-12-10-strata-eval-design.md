# Sub-project 1c: Strata evaluation on the 3090 — design

Date: 2026-12-10. Branch: `feat/strata-1c`. Status: approved by the user 2026-12-10.

## Intent

The 3090 currently serves Qwen4-35B-A3B with tuned llama.cpp (sub-project 1a). Decode speed is
the user's top priority. Strata is a newer engine whose authors and community report higher
decode speed on a single 3090. 1c finds out, with our own harness and workloads, whether Strata
is actually faster on this machine, and whether it keeps the features we depend on.

1c ends with **measurements and a written recommendation**. Switching the live service to
Strata, if recommended, is a separate, later job (user decision, 2026-12-10).

## Goals

1. Build upstream Strata from source for sm_86 on this box, reproducibly, by script.
2. Serve Qwen4-35B-A3B with Strata behind an OpenAI-compatible endpoint, `127.0.0.1` only, with
   our existing API key.
3. Measure Strata with the unchanged 1a bench harness, in two configurations (user decision:
   "measure both"):
   - **Matched quant:** Strata on the same UD-IQ4_XS weights llama.cpp uses. This isolates the
     engine.
   - **Lower-bit:** Strata on UD-IQ3_XXS (~3-bit). This shows what Strata's headline numbers
     really cost, together with a quality comparison against llama.cpp.
4. Check features: tool calling, streaming, vision, thinking off, long context.
5. Write `docs/strata-eval.md`: numbers, feature results, quality comparison, and a
   recommendation (adopt / don't adopt / adopt with conditions) against the criteria below.

## Non-goals

- Switching `llm.service`, `serve.sh` or the tailnet endpoint to Strata (separate job).
- DFlash2 drafting. It needs a patched fork and the RadixArk draft model; we would have to
  maintain it ourselves. Only Strata's built-in MTP is evaluated. (Our call; can be revisited if
  MTP results are close.)
- Docker or AppImage installs (user picked source build).
- Re-tuning llama.cpp. The 1a numbers in `bench/results/results.jsonl` are the baseline; if the
  llama.cpp build has changed since, the baseline is re-measured with `bench.run`, not tuned.
- The Mac. Strata's Mac build speeds up prefill only (research notes); out of scope.

## Anti-goals

- A comparison that is not like-for-like presented as one (different quant, prompt, context or
  thinking state without saying so).
- The 3090 left offline: the `llm` service not coming back after an evaluation run, for any
  reason (crash, Ctrl-C, OOM, reboot mid-run).
- Overwriting llama.cpp's configuration or results: `config/presets.env`, `config/client.<host>.env`
  (llama.cpp's thinking-off field), or existing rows of `results.jsonl`.
- Swapping the box to death: Strata's RAM use pushing the system into heavy swap or the OOM
  killer taking out other processes.
- The API key appearing in the repo, logs or command lines.

## Constraints

- **Hardware:** RTX 3090 24 GB (sm_86), 62 GB RAM, driver 580.95 (CUDA 13 OK), 317 GB free disk.
- **RAM is tight.** One community setup states 64 GB host RAM minimum (128 GB recommended); the
  most careful 3090 measurements (Strata issue #7832) were on a 93 GB box. The PLE/engram table
  alone is ~11.5 GB in RAM. Conversion steps may also be memory-heavy.
- **GPU is exclusive.** llama.cpp uses 23.6/24 GB, so `llm.service` must be stopped while Strata
  runs. During that time the tailnet endpoint is down and the Mac router falls back to its local
  model (this is designed 1b behaviour, not a failure).
- **Security rules from CLAUDE.md apply** (bind 127.0.0.1, key from `~/.config/local-llm/key`,
  never on a command line — use a file or environment variable read inside the script).
- **Engine state is a dated snapshot.** Strata releases move fast (0.2.25–0.2.29 seen across
  sources in one week). Record the exact commit used.

## What we know about Strata (2026-12-10, third-party sources, unverified)

Sources: Strata README, issue #7832, Harbor wiki (Strata backend), bgeneto/qwen4-35b-a3b-strata-3090,
ezra-ch/qwen4-35b-strata-rtx3090.

- **Upstream = https://github.com/Niko1221/Strata** (the repo whose README, releases and issue
  #7832 are cited). Not the `qwen4-opt` fork, `saatvik-viniak/Strata`, or the recipe repos; those
  are only references for flags and known build problems.
- Other links: https://github.com/Niko1221/Strata/issues/7832,
  https://github.com/av/harbor/wiki/2.2.30-Backend-Strata,
  https://github.com/bgeneto/qwen4-35b-a3b-strata-3090,
  https://github.com/ezra-ch/qwen4-35b-strata-rtx3090.

- **Build (sm_86):** CMake with `-DSTRATA_ENABLE_CUDA=ON -DSTRATA_GEOMETRY=q4_lite
  -DCMAKE_CUDA_ARCHITECTURES=86`, then `cmake --build build --target strata` (a plain `--build`
  fails linking `strata-device`). Vision is a separate build under `terminal/tools/vision`.
  Reported working on main 0.2.28 (needs `--native-dense-gguf <trunk>` in its config).
  One build serves both quants: the UD-IQ3_XXS 3090 recipe (ezra-ch) also uses
  `STRATA_GEOMETRY=q4_lite`. (Our call from that source; if IQ3_XXS fails to load, add a second
  build directory.)
- **Weights:** Unsloth GGUFs are converted to a Strata pack with
  `terminal/tools/qwen4_split_gguf.py` and `iq_pack.py`. UD-IQ4_XS gives a "Balanced" pack
  (~22.6 GB) plus the PLE table (~11.5 GB, in RAM). UD-IQ3_XXS is used by another 3090 recipe.
- **Server:** OpenAI API at `/v1`, `/health` unauthenticated, Bearer key on the rest; an HTTP
  front (`terminal/serve/server.py`) takes `--port`. Bind default reported as 127.0.0.1 in one
  source. Unknown: whether streaming honours `stream_options.include_usage` (our harness needs
  token counts), and the per-request thinking-off field.
- **Features:** tool calls supported; vision can run on the CPU (~1 GB RSS, no VRAM).
- **MTP:** flags seen in #7832: `--spec 4 --spec-min-p 0.35 --mtp-hnorm stream --mtp-q4 all`
  (the last one needs a `draft_vocab.bin` that one tool doesn't write).
- **Reported speed (UD-IQ4_XS, MTP, 4.4K prompt, 512 out, greedy):** prose ~204 tok/s,
  code ~251 tok/s. Our llama.cpp `fast`: prose 143, code 193. Fork README claims higher numbers
  that its author could not reproduce.

## Approaches considered

How Strata gets onto the box:

| Approach | Trade-off | Decision |
|---|---|---|
| **A. Build from source on the host** | Mirrors how llama.cpp is handled; full control over flags and memory, which matters at 62 GB; no new system dependencies. We own build problems (#7832 documents the known ones). | **Chosen by the user.** |
| B. Docker image (`ghcr.io/niko1221/strata`, cuda13) | No build, but needs the NVIDIA container toolkit (sudo), adds a container layer around RAM/GPU limits, and the prebuilt image may not be compiled with the Qwen4 geometry. | Rejected. |
| C. AppImage release 0.2.29 | Quickest to try; same geometry unknown, least control. | Fallback only, for a first number if the build fails repeatedly. |

Quant comparison: (a) matched 4-bit only, (b) allow lower-bit with a quality check, (c) measure
both. **User picked (c).**

## Design

### New files

- `scripts/setup_strata.sh` — idempotent:
  - Clone upstream Strata into `strata/` (git-ignored, like `llama.cpp/`) at a pinned commit
    (variable at the top; default: latest release tag at implementation time), build the engine
    and the CPU vision helper for sm_86.
  - Download UD-IQ3_XXS (via `download.sh`/`models.py`, keeping `HF_HUB_DISABLE_XET=1`).
  - Convert UD-IQ4_XS and UD-IQ3_XXS into Strata packs under `models/strata/<quant>/`
    (git-ignored by `models/`). Skip a conversion whose output already exists.
  - Never runs `sudo`.
- `scripts/serve_strata.sh <quant> [--ctx N] [--dry-run]` — Linux/bash 5, modelled on `serve.sh`:
  - Starts Strata's server on **`127.0.0.1:8081`** with our key (read from the key file into the
    environment or a config file, never argv), MTP on, CPU vision on, logs to `logs/strata-*.log`.
  - Port 8081 rather than 8080 on purpose: `tailscale serve` proxies 8080, so with 8080 free the
    Mac router sees the 3090 as down and falls back cleanly instead of silently being served by
    an engine under test.
- `scripts/strata_eval.sh` — the one command that runs the whole evaluation:
  1. Stops `llm.service`; installs a trap (EXIT, INT, TERM) that stops Strata and starts
     `llm.service` again, then waits for its `/health`.
  2. For each quant (IQ4_XS, IQ3_XXS): start `serve_strata.sh`, wait for health, run the
     feature checks, the bench, and the quality prompts; stop it.
  3. Records peak RSS, peak VRAM and swap use during each run (sampled, like `tune.py` does).
  4. Optionally (flag) re-measures the llama.cpp baseline first if `llama.cpp/` HEAD differs
     from the version in the latest llama.cpp rows of `results.jsonl`.
- `bench/quality.py` — runs a fixed prompt set against an endpoint and saves answers to
  `bench/results/quality/<engine>-<quant>.jsonl`; a compare mode writes a side-by-side Markdown
  file for the user and scores what can be scored automatically (see Quality comparison).
- `docs/strata-eval.md` — the report (written at the end, numbers from the harness output).

### Changes to existing files

- `.gitignore`: add `strata/`.
- `bench/harness.py`: only if Strata's stream has no `usage` chunk — fall back to the server's
  `timings` or to a streamed-chunk count, and record which source was used in the result row.
  Must stay backwards-compatible (llama.cpp rows unchanged; existing tests pass).
- `scripts/detect_thinking.py`: add `--base-url` and `--out` so it can probe Strata on 8081 and
  write `config/client.strata.env` instead of overwriting llama.cpp's per-host file. Add any
  Strata-specific candidate fields found in its docs.
- `scripts/smoke_test.py`: already takes `--base-url`; reused as the feature check (basic,
  stream, tools, vision, `--long`).
- `models.py` / `download.sh`: add UD-IQ3_XXS as a downloadable quant.

### What "matched quant" means (user decision, 2026-12-10)

S1/S2 count as matched, and toward the recommendation criteria, when:

- The Strata pack keeps the **same per-tensor quant types** as the source UD-IQ4_XS GGUF.
  `setup_strata.sh` (or a small Python check) compares tensor types in the pack against the GGUF
  and fails loudly on any mismatch. A repack that changes precision makes the run
  "not matched", reported as such, and it does not count toward the criteria.
- These differences are accepted and listed in the report, because they don't change the model's
  output in a way that would unfairly favour Strata:
  - MTP draft-head quantisation (`--mtp-q4`): speculative tokens are verified by the full
    model, so it affects speed only.
  - KV cache int8 (Strata) vs q8_0 (llama.cpp): both 8-bit.
- The quality comparison backs this up: matched Strata answers should be near-identical to
  llama.cpp's.
- **Accepted pack differences (user decision, 2026-12-10, after seeing the v0.2.29 pack):**
  Strata v0.2.29 stores 272 of 881 compared tensors differently, with no setting to avoid it.
  Experts, attention, shared experts, token embedding and output head all keep their exact types.
  The differences, accepted as "matched" and listed in the report:
  - 80 router tensors F32 → BF16 (values already BF16-exact; lossless).
  - 192 small projections (`hc_*_down_inject` Q8_0, `hc_*_up` Q6_K (Q8_0 in UD-IQ3_XXS), `ssm_beta_alpha` Q8_0,
    `output_hc_*` Q8_0) → BF16; max abs error 0.0156, ~0.65 GiB total. BF16 is larger, so this
    cannot make Strata look faster than it is.
  The pack check treats exactly these tensor-name patterns and target type as accepted, and still
  fails on any other difference.

### Tuning Strata (user decision, 2026-12-10)

llama.cpp's baseline is tuned, so Strata gets a small sweep too, on **S1 only** (UD-IQ4_XS, 32K):
`--spec` (draft depth) ∈ {2, 3, 4} × `--spec-min-p` ∈ {two values around #7832's 0.35}, about
6 configs, using the `code` and `prose` workloads. The winner (best mean of code and prose
decode, tool workload must pass) is used for S2–S4. Each tried config is a row in
`results.jsonl`, like the llama.cpp tuner. No full tuner like `tune.py`, and no separate sweep
for UD-IQ3_XXS. Expected extra offline time: about one hour.

### Measurements

Same harness, same workloads, same settings as 1a (temperature 0, thinking off, 512 max tokens,
median of 3 after warm-up). Engine label `strata`, engine version = Strata commit, preset label
describes the context, config JSON records quant, MTP settings, context, KV type.

| Run | Quant | Context | Workloads |
|---|---|---|---|
| S1 | UD-IQ4_XS | 32K (= llama.cpp `fast`) | code, prose, tool |
| S2 | UD-IQ4_XS | 128K (= `long`) | code, prose, tool, long32k, long100k |
| S3 | UD-IQ3_XXS | 32K | code, prose, tool |
| S4 | UD-IQ3_XXS | 128K | code, prose, tool, long32k, long100k |

If 128K does not fit in RAM/VRAM, step down (96K, 64K) and record the largest that fits; that is
itself a finding.

### Feature checks (per quant)

`smoke_test.py --base-url http://127.0.0.1:8081` (basic, streaming, tool call, vision) and
`--long`; thinking-off detection; `stream_options.include_usage` present or not. Each recorded
pass/fail in the report.

### Quality comparison

Same prompts on llama.cpp UD-IQ4_XS (baseline), Strata UD-IQ4_XS and Strata UD-IQ3_XXS, greedy,
thinking off:

- **Scored automatically** (our call on the set; ~40 prompts total): arithmetic and
  short-answer facts with exact answers; tool-call prompts checked for the right function and
  arguments; code tasks checked by running small given tests; a long-document needle question
  (fact planted in the `long32k` document).
- **For the user to judge:** ~10 open prose/explanation prompts, written side by side in
  `bench/results/quality/compare.md`.

Matched-quant Strata answers should be near-identical to llama.cpp's; large differences there
point to an engine bug, not quantisation, and are reported as such.

### Recommendation criteria (our proposal; user can change)

Recommend adopting Strata only if, at **matched quant (UD-IQ4_XS)**:

1. Decode on `code` and `prose` at 32K is at least **10% faster** than llama.cpp `fast`
   (smaller gains aren't worth a second engine to maintain).
2. Tool calling passes (harness `tool` workload and smoke test) and streaming works.
3. Long context (128K, or the largest that fits) is not more than 10% slower in decode or TTFT
   than llama.cpp `long`, or the report states the trade-off explicitly.
4. It runs in 62 GB without swapping under the eval workload.
5. Vision works (CPU mode is acceptable).

The UD-IQ3_XXS results are reported alongside with the quality scores; recommending the lower-bit
quant needs quality scores within a few points of the baseline plus the user's read of the
side-by-side, and is called out as a separate decision.

Results also go to `docs/benchmarks.md` via `bench.report` (generated, not hand-edited).

## Risks

- **RAM:** the build, conversion or serving could exceed 62 GB. Mitigation: conversion one quant
  at a time, RSS/swap sampled, run aborted if swap use grows past a threshold (builder's call on
  the number); a failure to fit is a reportable result.
- **Build breakage upstream:** pin the commit; fall back to the 0.2.29 AppImage for a first
  number if the build is blocked for more than a short timebox.
- **Unknown thinking-off field / missing usage chunk:** handled by the detect_thinking and
  harness changes above; if thinking can't be turned off, measure with it on and say so.
- **3090 offline during eval:** trap-based restore; the eval script prints the restore command
  at start in case the box itself goes down.

## Left to the builder

- Exact Strata commit/tag and the remaining MTP flags (start from #7832's; record what was used);
  the two `--spec-min-p` values for the sweep.
- Swap threshold and sampling interval for the memory monitor.
- The concrete quality prompt set within the shape above.
- Code layout inside the new scripts; tests for the pure-Python parts (`quality.py`,
  harness fallback, `detect_thinking` options) using the existing fake servers.
