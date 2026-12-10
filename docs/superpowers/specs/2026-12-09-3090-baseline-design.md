# Sub-project 1a: RTX 3090 Baseline, Benchmark Harness, Tailscale Access — Design

Date: 2026-12-09
Status: Approved
Supersedes: `2026-12-09-local-model-server-design.md` (and its plan)

## Roadmap context

Goal: a local assistant (chat + documents, tool-using agent, coding, voice), built on a
local model layer. The model layer is split into three sub-projects, each with its own
spec → plan → implementation:

| # | Sub-project | Delivers |
|---|---|---|
| **1a** (this spec) | 3090 baseline + bench harness + Tailscale | Tuned llama.cpp on the RTX 3090, reachable from the tailnet; engine-agnostic benchmark |
| 1b | Mac server + router | On the M5 Max (64 GB): llama.cpp Metal + MTP, started on demand by a local proxy at `127.0.0.1:8080` that routes to the 3090 when healthy and falls back to the local server otherwise |
| 1c | Strata on the 3090 | Strata engine behind the same API/port; adopted only if the 1a harness shows it is faster on our workloads **and** tool calling works |

Application layers (UI, RAG, agent, coding, voice) come after all three.

## Findings that shape this design

Sources: unsloth.ai Qwen4 docs, kimono-oyaji 3090 benchmark, atomic.chat guide,
01.me "Qwen4 RTX 3090 300 tokens" article.

- Qwen4-35B-A3B has a ~20B-parameter n-gram "engram" table
  (`per_layer_token_embd`, the ~11.5 GB second GGUF shard in every quant). Lookups are
  cheap, so it can live in host RAM while everything else sits in VRAM.
- Keeping it fully in RAM beats mmap: 134 vs 110–118 tok/s (01.me).
- Moving MoE layers to CPU is very expensive on decode: 100.5 → 76.4 → 62.6 → 47.5 → 35.4
  tok/s at 0/4/8/16/24 layers (kimono-oyaji). So `--n-cpu-moe` is a last resort, used only
  to buy context.
- 24 GB GPUs: unsloth and atomic.chat both recommend an IQ4_XS-class quant
  (GPU shard ≈ 20.5–21.2 GB, ~64K context).
- MTP head is built into every GGUF: `--spec-type draft-mtp --spec-draft-n-max N`.
  Helps English code (118 → 157 tok/s on 3090), ~nothing for prose. ~1.5 GB extra at 32K.
  Unsloth recommends depth 2; depths 3–4 were slower.
- CUDA graphs: disabling them drops llama.cpp from 118 to 90 tok/s.
- `--moe-cache-mib` reported by unsloth (131–138 vs 69–72 tok/s at 24 GB); semantics
  unverified.
- Qwen4 support needs a very recent llama.cpp (mainline from ggml-org/llama.cpp#33626,
  ≥ b12973).

## Hardware / environment

RTX 3090 24 GB (sm_86, driver 580.95, CUDA 13 capable); 62 GB RAM; 24 threads; Ubuntu
24.04; ~360 GB free disk. Not yet installed: CUDA toolkit, cmake, Tailscale.

## Decisions

| Decision | Choice |
|---|---|
| Engine | llama.cpp `llama-server`, latest master, native CUDA build for sm_86 |
| Model | `unsloth/Qwen4-35B-A3B-GGUF` **UD-IQ4_XS** (2 shards, ~32 GB) + `mmproj-F16.gguf` |
| Engram placement | `-ot per_layer_token_embd=CPU` + `--load-mode none --lazy-mode off` (fully RAM-resident; `--no-mmap` was removed upstream in llama.cpp #28334) |
| Everything else | On GPU: `-ngl 99`, `--n-cpu-moe` 0 unless a preset's context requires more |
| Speculative decoding | MTP depth ∈ {0, 1, 2}, chosen per preset by the tuner |
| Bind | `127.0.0.1:8080`, API key required |
| Remote access | `tailscale serve` → tailnet-only HTTPS (`https://<host>.<tailnet>.ts.net`) |
| Service | systemd user unit, starts at boot (linger) |

## Flag verification gate

The first step after building llama.cpp is a check script (`scripts/check_flags.sh`) that
greps `llama-server --help` for each flag this design relies on and prints
present/missing:

`-ot`/`--override-tensor`, `--load-mode`, `--lazy-mode`, `--n-cpu-moe`, `--spec-type` (value `draft-mtp`),
`--spec-draft-n-max`, `-fa`, `--jinja`, `--mmproj`, `--api-key-file`, `--metrics`,
`--moe-cache-mib`, `--reasoning`.

Required flags missing → stop and update llama.cpp. Optional flags (`--moe-cache-mib`,
`--reasoning`) missing → feature skipped, noted in benchmarks. The request-level field to
disable thinking (`chat_template_kwargs: {"enable_thinking": false}` vs a `reasoning`
field) is determined here by sending both forms to the live server and checking which one
yields no `reasoning_content`; the result is recorded in `config/client.env`
(`THINKING_OFF_JSON=...`) and used by the harness and smoke test.

## Presets

`config/presets.env` defines per preset: target context, KV type, `N_CPU_MOE`, `MTP_N`
(0 = off), optional `MOE_CACHE_MIB`.

| Preset | Target context | KV | Expectation |
|---|---|---|---|
| `fast` | 32,768 | q8_0 | All on GPU, MTP on: max decode speed |
| `long` | 131,072 | q8_0 | Possibly a few MoE layers on CPU |
| `max` | 196,608 | q8_0 (q4_0 if needed) | Whatever fits; slowest |

Server-level sampling defaults (unsloth, thinking mode): `--temp 1.0 --top-p 0.95
--top-k 20 --min-p 0.0`. Clients override per request.

## Benchmark harness (`bench/`, engine-agnostic)

Reused unchanged by 1b (Mac) and 1c (Strata).

- Target: any OpenAI-compatible endpoint (`--base-url`, `--api-key`).
- Measurement from the client side over a streaming request: time to first token,
  decode tok/s = (completion tokens − 1) / (t_last − t_first), prefill tok/s =
  prompt tokens / TTFT. Token counts come from the final `usage` chunk
  (`stream_options: {"include_usage": true}`); if the server also returns `timings`
  (llama.cpp, Strata), those are recorded alongside.
- Workloads (fixed prompt files in `bench/workloads/`):
  - `code`: write a Python module from a spec (English code — where MTP helps)
  - `prose`: write an essay (where MTP doesn't)
  - `tool`: single tool-call turn (measures TTFT + correctness of the call)
  - `long32k`, `long100k`: summarize a ~32K / ~100K-token document
- Settings: temperature 0, thinking off, `max_tokens` 512, median of 3 runs after one
  warm-up.
- Output: one JSON record per (machine, engine, preset, workload) appended to
  `bench/results/results.jsonl`, plus a regenerated `docs/benchmarks.md` table.
  Each record carries `machine`, `engine`, `engine_version`, `preset`, `config`
  (flags that differ between runs), metrics, and timestamp.

## Tuner (`scripts/tune.py`)

For each preset:

1. For each MTP depth in {0, 1, 2}: find the smallest `N_CPU_MOE` in [0, 40] (the model's layer count) at which
   the server loads with the preset's context and serves a ~2K-token request (binary
   search, assuming fit is monotone in `N_CPU_MOE`; free VRAM is a noisy whole-GPU sample, so
   the result can be one layer above the true minimum, but whatever is chosen did fit; llama.cpp allocates the full KV cache at
   load, so a successful load is the main signal), **and still leaves ≥ 768 MiB of free
   VRAM** (`MIN_FREE_MIB`). Loading is not enough: CUDA builds a graph per new request
   shape, and a `long` config that loaded with 186 MiB free crashed on the tool workload.
2. For each fitting candidate, run the harness `code` + `prose` workloads.
3. If `--moe-cache-mib` exists and the candidate has `N_CPU_MOE > 0`, also try it with
   the remaining free VRAM minus `MIN_FREE_MIB` and a 512 MiB margin; a candidate whose free
   VRAM drops below `MIN_FREE_MIB` during its benchmark is rejected.
4. Pick the candidate with the highest mean decode tok/s across code + prose.
5. Verify the winner with one request filling ~85% of the preset's context, which must also
   leave ≥ `MIN_FREE_MIB` free. If it fails, add 1 to `N_CPU_MOE` (at most 40) and retry
   (up to 3 times), else mark the preset as not fitting.
6. Write the verified `N_CPU_MOE`, `MTP_N`, `MOE_CACHE_MIB` into `presets.env`.

All candidates' results go to `results.jsonl` so the choice is auditable.

## Remote access

- `scripts/setup.sh` installs Tailscale (official apt repo). The user runs
  `sudo tailscale up` once to log in.
- `scripts/expose.sh` runs `tailscale serve --bg --https=443 http://127.0.0.1:8080`
  and prints the tailnet URL; `scripts/expose.sh --off` runs `tailscale serve reset`.
- llama-server never binds a non-loopback address. The API key remains required.

## Carried over from the superseded design

- `setup.sh`: idempotent; system packages, CUDA toolkit 13.0, venv, llama.cpp build
  (`-DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86`), API key in
  `~/.config/local-llm/key` (0600), plus Tailscale.
- `download.sh` / `models.py`: download chosen quant + mmproj, verify sizes against HF.
- `serve.sh <preset> [--dry-run]`: validate, build args, launch, wait for `/health`
  (300 s), CUDA OOM hint.
- `smoke_test.py`: basic, stream, tool call, vision, `--long` needle test (~100K), now
  sending the thinking-off field (`config/client.<host>.env`, else `config/client.env`) on every check.
- systemd user unit running `serve.sh fast`, `Restart=always` (llama-server exits 0 on SIGTERM, which `on-failure` would not restart; `systemctl stop` still stops it), `RestartPreventExitStatus=2` (config errors), linger enabled.
- Unit tests for all pure logic, runnable without a GPU.

## Error handling

- `check_flags.sh` fails fast on missing required flags.
- `serve.sh` validates preset, files, binary, key; detects CUDA OOM during load and points
  at `N_CPU_MOE` / smaller preset.
- Tuner treats load failure, OOM, or request error as "does not fit"; logs per attempt
  under `logs/tune/`.
- Harness marks a workload failed (not zero speed) on HTTP error or empty output, and
  keeps running other workloads.
- `expose.sh` checks `tailscale status` and tells the user to run `sudo tailscale up` if
  not logged in.

## Testing

- Unit (no GPU): preset parsing / `serve.sh --dry-run` args (including MTP and engram
  flags), binary search, `presets.env` rewriting, harness metric math from synthetic
  stream timestamps, results → markdown rendering, model file matching/verification.
- Live: `smoke_test.py` (all checks pass on `fast`, `--long` on `long`), tuner run,
  harness run of all workloads on the chosen `fast` and `long` presets.
- Remote: from another tailnet device (or `curl` against the ts.net URL),
  `/v1/models` returns 200 with key and 401 without.

## Done criteria

- `check_flags.sh` reports all required flags present.
- Tuned `presets.env` committed; `docs/benchmarks.md` shows code/prose/tool/long32k/long100k
  results for `fast` and `long`.
- Expected ballpark (not a gate): `fast` decode ≥ 110 tok/s on prose, higher on code.
- systemd service up at boot with `fast`; smoke test passes.
- Tailnet URL reachable with key, rejected without.

## Out of scope

Mac server and router (1b), Strata (1c), Vulkan backend comparison, UI/RAG/agents/voice,
multi-user batching.
