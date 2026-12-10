# Local Model Server — Design (Sub-project 1)

Date: 2026-12-09
Status: Superseded by 2026-12-09-3090-baseline-design.md

## Context

Goal: a local assistant covering chat + document Q&A, a tool-using personal agent,
coding help, and voice. It is decomposed into sub-projects; this spec covers only
the first: a reliable local model server that every later layer talks to.

The original plan was to use Basalt (github.com/jesdga95/basalt). Basalt requires an
NVIDIA Blackwell GPU (compute capability 12.0/12.1) and has no fallback. This machine
has an RTX 3090 (Ampere, sm_86), so Basalt cannot run here. We use llama.cpp instead,
exposing the same OpenAI-compatible API, so a later move to Basalt on Blackwell
hardware only changes the endpoint.

### Hardware / environment

- GPU: RTX 3090, 24 GB VRAM, driver 580.95 (CUDA 13 capable)
- RAM: 62 GB; CPU: 24 threads; disk: ~360 GB free
- OS: Ubuntu 24.04; no CUDA toolkit or cmake installed yet

### Usage requirements

- Single user, one request at a time.
- Long context matters (64K+ routinely, occasionally much more).
- Must support tool calling and image input for later layers.

## Decisions

| Decision | Choice | Reason |
|---|---|---|
| Engine | llama.cpp `llama-server`, built natively (CUDA, sm_86) | Best single-user perf on Ampere, fine-grained MoE offload and KV-cache control, fast new-model support |
| Model | `unsloth/Qwen4-35B-A3B-GGUF`, **UD-Q4_K_XL** (~36.2 GB) + `mmproj-F16.gguf` (0.9 GB) | Good quality/speed balance; fits VRAM+RAM with headroom |
| Deployment | systemd **user** service | Starts on boot, restart on failure, logs in journald |
| Exposure | `127.0.0.1:8080`, API key required | Not reachable from the network |

No Q4 quant fits in 24 GB VRAM, so expert-tensor offload to system RAM
(`--n-cpu-moe`) is mandatory in every preset.

## Repository layout

```
~/projects/local-llm/
  llama.cpp/                 # clone, built with -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=86 (git-ignored)
  models/qwen4-35b-a3b/      # GGUF shards + mmproj (git-ignored)
  config/presets.env         # preset definitions (see below)
  scripts/
    setup.sh                 # install CUDA toolkit + cmake + build deps, clone & build llama.cpp
    download.sh              # hf download of the chosen quant + mmproj into models/
    serve.sh <preset>        # launch llama-server with the preset's flags
    bench.sh                 # sweep --n-cpu-moe per preset, record results
    smoke_test.py            # end-to-end API checks
  systemd/llm.service        # user unit running `serve.sh fast`
  docs/benchmarks.md         # written by bench.sh
```

## Presets

Defined in `config/presets.env`. Each preset sets: context size, KV cache type, and
`N_CPU_MOE` (number of layers whose expert tensors stay in RAM).

| Preset | Context | KV cache (`-ctk/-ctv`) | Goal |
|---|---|---|---|
| `fast` | 32,768 | q8_0 | Highest tokens/s for everyday chat (default service preset) |
| `long` | 131,072 | q8_0 | Documents and codebases |
| `max` | 262,144 | q4_0 | Occasional very large inputs |

`N_CPU_MOE` values are **not guessed**: `bench.sh` determines them. For each preset it
starts with all expert layers on CPU and decreases `--n-cpu-moe` until the server fails
to load or the first request OOMs, then keeps the last working value plus a safety
margin of 1. Results (value, prompt-processing t/s, generation t/s, peak VRAM) go to
`docs/benchmarks.md` and the chosen values are written to `config/presets.env`.

## Server invocation

Common flags for every preset:

```
llama-server
  -m models/qwen4-35b-a3b/<first shard>.gguf
  --mmproj models/qwen4-35b-a3b/mmproj-F16.gguf
  -ngl 99 --n-cpu-moe $N_CPU_MOE
  -c $CTX -ctk $KV -ctv $KV
  -fa on --jinja
  --host 127.0.0.1 --port 8080
  --api-key-file ~/.config/local-llm/key
  --metrics
```

`--jinja` enables the model's chat template, which is required for tool calling.
Reasoning output is returned separately (`reasoning_content`) rather than mixed into
`content`.

Resulting API: `http://127.0.0.1:8080/v1` — `/chat/completions` (streaming, tools,
images), `/models`, plus `/health` and `/metrics`.

## Operations

- `setup.sh` is idempotent: skips already-installed packages and an up-to-date build.
- API key generated once by `setup.sh` into `~/.config/local-llm/key` (mode 600),
  never stored in the repo.
- systemd user unit: `Restart=on-failure`, `RestartSec=5`; `loginctl enable-linger`
  so it starts at boot without a login.
- Switching presets: `systemctl --user edit` override or `serve.sh <preset>` manually
  after stopping the service.

## Error handling

- `download.sh` verifies all shards exist and sizes match the HF listing; resumes
  partial downloads.
- `serve.sh` validates the preset name and that model files exist before launching.
- If llama-server exits during load with a CUDA OOM, `serve.sh` prints the message
  and suggests the next lower-VRAM preset or increasing `N_CPU_MOE`.
- `serve.sh` polls `/health` until ready (timeout 300 s) so callers and tests
  don't race model loading.

## Testing

`scripts/smoke_test.py` uses the `openai` Python client against the local endpoint
(reads the key from `~/.config/local-llm/key`). Checks:

1. Basic chat: non-empty reply.
2. Streaming: multiple chunks received, concatenation non-empty.
3. Tool call: given a `get_weather(city)` tool, the response contains a structured
   tool call with valid JSON arguments naming the requested city.
4. Vision: a generated test image (solid red square) is described as red.
5. Long context (only against `long` preset, flag `--long`): a ~100K-token filler
   document with a hidden passphrase; the model must return the passphrase.

Exit code non-zero on any failure, with a per-check pass/fail table.

## Done criteria

- `setup.sh`, `download.sh` run cleanly on this machine.
- `bench.sh` has recorded numbers for all three presets in `docs/benchmarks.md`.
- The systemd service starts on boot with the `fast` preset and `/health` is OK.
- `smoke_test.py` passes (and `--long` passes against the `long` preset).

## Out of scope (later sub-projects)

- Chat UI and RAG (sub-project 2), agent with tools and memory (3), coding
  integration (4), voice (5).
- llama-swap / on-demand model switching.
- Speculative decoding: only investigate whether llama.cpp can use the repo's
  MTP/DFlash drafter GGUFs; note findings in `docs/benchmarks.md`, do not implement.
