# Handoff: starting sub-project 1b (Mac server + router)

Written 2026-12-09 on the Linux/3090 machine, for a fresh session on the MacBook Pro.

## Where things are

- Roadmap and the 1a design: `docs/superpowers/specs/2026-12-09-3090-baseline-design.md`
  (section "Roadmap context").
- 1a (RTX 3090 baseline) is implemented on branch `feat/3090-baseline`. Tasks 1–9 are done:
  62 unit tests passing, no GPU needed.
  - The live tasks (10–14: first run, tuning, systemd, Tailscale, README) are waiting
    on the CUDA install and the model download on the Linux box.
  - Plan: `docs/superpowers/plans/2026-12-09-3090-baseline.md`.
- **Start 1b from `feat/3090-baseline`**, not `master`. 1b reuses `bench/` (an
  engine-agnostic benchmark that writes `bench/results/results.jsonl`) and
  `scripts/common.py`.

## Decisions already made for 1b (from brainstorming with the user)

- **Mac role: both.** The Mac uses the 3090 when it's reachable and its own local
  server otherwise.
- **Routing.** A small custom proxy on the Mac at `http://127.0.0.1:8080/v1`. Every app
  points there.
  - It forwards to the 3090 over Tailscale
    (`https://<linux-host>.<tailnet>.ts.net/v1`, published by `tailscale serve`; the
    API key is still required) while that endpoint is healthy.
  - Otherwise it falls back to a local llama-server.
  - **Not LiteLLM**, because the proxy must start and stop the local server.
- **The Mac model loads only on demand.** The router starts the local llama-server
  only when the 3090 is unreachable, and stops it again when it's idle or when the
  3090 comes back. A cold start of about 10–30 s on the first fallback request is
  accepted.
- **Engine on the Mac:** llama.cpp with Metal plus MTP. Expect about 90 tok/s decode,
  about 116 with MTP (atomic.chat, on an M5 Max).
  - `--spec-type draft-mtp --spec-draft-n-max 1|2`. The MTP head is built into the
    GGUF.
  - MLX was slower in the same tests (about 75 tok/s) and has no MTP or vision, so
    don't use it.
  - Strata (sub-project 1c) is for the 3090 only.
- **Quant on the Mac:** memory isn't tight on 64 GB, but decode speed is limited by
  memory bandwidth, so Q4 is still fastest. Candidates are UD-Q4_K_XL or UD-IQ4_XS;
  benchmark them with `bench/`. The engram (`per_layer_token_embd`) placement
  question differs on unified memory, so test it there.
- The router and the Mac server should report into the same `bench/` results, tagged
  `machine=<mac hostname>`, so all engines and machines compare side by side.

## Gotchas found so far

- **Hugging Face Xet transfers stalled** on the home network (about 4 KB/s, against
  about 1 MB/s over plain HTTPS). `scripts/download.sh` now sets
  `HF_HUB_DISABLE_XET=1`.
- **`scripts/serve.sh` is Linux-only.** It needs bash 5 features (`${VAR^^}`,
  `exec {fd}>`, `wait` on a process substitution), while macOS ships bash 3.2. It also
  passes CUDA-oriented flags. The Mac needs its own launcher. Write it in Python
  inside the router, rather than porting the bash script.
- The Qwen4 llama.cpp flags (`--spec-type draft-mtp`, `-ot`, `--load-mode none`, `--lazy-mode off`,
  `--moe-cache-mib`, `--reasoning`) need a very recent llama.cpp. Verify them with
  `scripts/check_flags.sh`; it honours `LLAMA_SERVER=/path/to/llama-server`.
  (llama.cpp removed `--no-mmap` in Dec 2026, #28334; `--load-mode none` (`-lm none`) replaces it, and the new `--lazy-mode` defaults to streaming >4 GiB per-layer-embedding tensors from disk, so set `--lazy-mode off` too.)
- The field that turns thinking off per request is detected live by
  `scripts/detect_thinking.py` and stored per host in `config/client.$(hostname -s).env`
  (git-ignored pattern: commit with `git add -f`); readers fall back to `config/client.env`.

## Next step on the Mac

Brainstorm, spec, plan and build 1b, starting from the decisions above. Mac hardware:
M5 Max, 64 GB unified memory.
