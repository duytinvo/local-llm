# Strata on the 3090: evaluation and recommendation (sub-project 1c)

Date: 2026-12-10. Machine: `aiml` (RTX 3090 24 GB, sm_86, 62 GB RAM). Design:
`docs/superpowers/specs/2026-12-10-strata-eval-design.md`.

Every number here is copied from generated files: `bench/results/strata-summary.md`,
`bench/results/results.jsonl` (also rendered in `docs/benchmarks.md`) and
`bench/results/quality/compare.md`. The full run log is `logs/strata-eval-full.log` (not in git).

## Result in brief

At matched quant (UD-IQ4_XS), Strata passes all five criteria. Decode is 1.38× (code) and 1.42× (prose) llama.cpp `fast` at
32K, and 1.88× / 1.96× llama.cpp `long` on the 32K / 100K documents at 128K context. Tool calls, streaming, vision (CPU), thinking off and 128K context all work.
Its quality score is the same as llama.cpp's (94.3%).

**Recommendation: adopt, with conditions** (see the end). The switch is a separate job and the user's decision.

## Setup

| Item | Value |
|---|---|
| Strata | upstream https://github.com/Niko1221/Strata, release `v0.2.29`, commit `3f72fa282604d2405e00a73c928c5076bc0c0df0` (engine reports `0.1.77`) |
| Build | `scripts/setup_strata.sh`: CMake `-DSTRATA_ENABLE_CUDA=ON -DSTRATA_GEOMETRY=q4_lite -DCMAKE_CUDA_ARCHITECTURES=86`, `--target strata`; CPU vision helper built from `terminal/tools/vision`. CUDA 13.0.88, gcc 13.3, no patches. |
| Weights | The same Unsloth GGUFs llama.cpp uses, converted into a Strata pack per quant (`models/strata/<quant>/`). The PLE/engram table is read from the source GGUF's shard 2 and kept in RAM. |
| Server | `scripts/serve_strata.sh`: Strata's HTTP front on `127.0.0.1:8081`, key passed in the environment (never argv), MTP on, CPU vision on |
| llama.cpp baseline | `llama.cpp f7c9e791e` rows already in `results.jsonl` (1a tuning). `llama.cpp/` HEAD is still `f7c9e791e`, so no re-measurement was needed. |
| Harness | Unchanged 1a harness: greedy, thinking off, 512 max tokens, median of 3 after warm-up |
| Thinking off | `detect_thinking.py` on 8081 found `{"chat_template_kwargs":{"enable_thinking":false}}`, the same field llama.cpp uses on this host |
| Offline time | The full run took the 3090's `llm` service offline from 10:29 to 10:44 MST; it came back healthy |

Engine flags used for every run (the context and the two swept values change):

```
--pack <pack> --native <pack>/trunk40.gguf --native-dense-gguf <pack>/trunk40.gguf
--ple-gguf <source shard 2> --expert-profile <pack>/expert-profile-40x256.bin --expert-cache auto
--prefill 4096 --vram-reserve-mib 512 --max-context <ctx> --kv int8
--mtp <pack>/mtp-rt --spec 3 --spec-min-p 0.35 --mtp-hnorm stream --mtp-q4 all --vision
```

### MTP sweep (S1: UD-IQ4_XS, 32K)

llama.cpp's baseline is tuned, so Strata got a small sweep too. The winner is the best mean of code and prose decode
with the tool workload passing.

| spec | spec_min_p | code t/s | prose t/s | tool ok |
|---|---|---|---|---|
| 2 | 0.25 | 241.6 | 193.8 | True |
| 2 | 0.35 | 238.8 | 202.9 | True |
| 3 | 0.25 | 269.8 | 196.6 | True |
| **3** | **0.35** | **266.5** | **204.9** | True |
| 4 | 0.25 | 281.1 | 178.0 | True |
| 4 | 0.35 | 282.2 | 180.3 | True |

Winner: `--spec 3 --spec-min-p 0.35`, used for S1–S4. Deeper drafts help code and hurt prose: spec 4 has the best
code numbers and the worst prose numbers.

## Criteria: UD-IQ4_XS (matched quant)

| # | Criterion | Result | Detail |
|---|---|---|---|
| 1 | Decode at 32K ≥ 1.10× llama.cpp `fast` (code, prose) | PASS | code 267.0 vs 193.2 (1.38×); prose 202.9 vs 143.0 (1.42×) |
| 2 | Tool calling and streaming | PASS | tool workload ok; smoke tools ok; stream ok |
| 3 | Long context within 10% of llama.cpp `long` (decode, TTFT) | PASS | long32k decode 1.88×, TTFT 0.41×; long100k decode 1.96×, TTFT 0.43× |
| 4 | Runs in 62 GB without swapping | PASS | peak Strata process-tree swap (VmSwap) 0 MiB (limit 64 MiB) |
| 5 | Vision works (CPU) | PASS | smoke vision ok |

128K fitted for both quants, so no context step-down was needed.

On criterion 4: system-wide swap grew 263 MiB during S2 and 290 MiB during S3 while Strata loaded, but Strata's own
swap (process-tree VmSwap) stayed at 0 MiB in every run. By the controller's ruling, the criterion is judged on
Strata's own swap. System-wide growth also counts other processes paged out, and only drives the 2048 MiB abort.

### Decode and TTFT side by side

| Workload | llama.cpp decode t/s | Strata IQ4_XS decode t/s | llama.cpp TTFT s | Strata IQ4_XS TTFT s |
|---|---|---|---|---|
| code, 32K (`fast` / S1) | 193.2 | 267.0 | 0.124 | 0.157 |
| prose, 32K (`fast` / S1) | 143.0 | 202.9 | 0.12 | 0.187 |
| tool, 32K (`fast` / S1) | 301.2 | 397.8 | 0.129 | 0.192 |
| code, 128K (`long` / S2) | 141.2 | 261.1 | 0.227 | 0.148 |
| prose, 128K (`long` / S2) | 101.5 | 201.2 | 0.224 | 0.182 |
| tool, 128K (`long` / S2) | 228.8 | 374.5 | 0.175 | 0.199 |
| long32k (`long` / S2) | 143.3 | 269.9 | 17.477 | 7.228 |
| long100k (`long` / S2) | 132.4 | 260.0 | 55.195 | 23.969 |

On short prompts (about 60–190 tokens) Strata's TTFT is a few tens of milliseconds higher than llama.cpp `fast`.
Under the 128K preset it is lower than llama.cpp `long` on code (0.148 vs 0.227) and prose (0.182 vs 0.224), but
higher on tool (0.199 vs 0.175).
On the 32K and 100K documents it is much lower (prefill 4275.7 / 4023.7 t/s vs llama.cpp `long`'s 1768.1 /
1747.4 t/s).

### Why the long-context gain is so large

At 128K, llama.cpp does not fit on the GPU: the tuned `long` preset uses `LONG_N_CPU_MOE=7`
(`config/presets.env`), so the experts of 7 of the 40 layers run on the CPU, and decode drops from 193.2/143.0
(`fast`) to 141.2/101.5. Strata keeps all weights in RAM and caches experts in VRAM. At 128K with UD-IQ4_XS its log
says `expert cache auto: … -> 10042 slots` (of 10240 experts, so 198 are not on the GPU) and the decode hit rate was
98.6–100% (`logs/strata-UD-IQ4_XS-131072.log`). In practice almost everything stays on the GPU, so Strata at 128K
runs at about the same speed as at 32K (S2 code 261.1, prose 201.2 vs S1 267.0, 202.9). At 32K, all 10240 experts
fit. The gap at 128K is therefore mostly about placement, not only kernels. VRAM is tight there: the log reports
670 MiB free with everything loaded.

## UD-IQ3_XXS (lower bit, a separate decision)

| # | Criterion | Result | Detail |
|---|---|---|---|
| 1 | Decode at 32K ≥ 1.10× llama.cpp `fast` | PASS | code 279.1 vs 193.2 (1.44×); prose 198.6 vs 143.0 (1.39×) |
| 2 | Tool calling and streaming | PASS | tool workload ok; smoke tools ok; stream ok |
| 3 | Long context within 10% of llama.cpp `long` | PASS | long32k decode 1.90×, TTFT 0.40×; long100k decode 1.89×, TTFT 0.42× |
| 4 | Runs in 62 GB without swapping | PASS | peak Strata process-tree swap (VmSwap) 0 MiB (limit 64 MiB) |
| 5 | Vision works (CPU) | PASS | smoke vision ok |

Quality score 97.1% (llama.cpp UD-IQ4_XS: 94.3%; see below for why that gap means little).

The lower-bit quant buys **little speed** on Strata: code 279.1 vs 267.0, prose 198.6 vs 202.9 (S3 vs S1). Its gain is
memory: peak VRAM 19543 vs 22858 MiB and peak RSS 30703 vs 33888 MiB at 32K. Strata's speed comes from the engine,
not from the smaller quant.

## Feature results

| Check | UD-IQ4_XS | UD-IQ3_XXS |
|---|---|---|
| basic chat | PASS | PASS |
| streaming (`stream` smoke, 20 chunks) | PASS | PASS |
| streamed usage chunk (`stream_options.include_usage`) | yes (final chunk with `choices: []`; every row has `token_source: usage`) | yes |
| tool call (smoke `get_weather`; harness `tool` workload) | PASS | PASS |
| vision on the CPU (smoke: "red") | PASS | PASS |
| long context needle (`smoke --long` at 128K) | PASS | PASS |
| thinking off (`chat_template_kwargs.enable_thinking=false`) | works (0 reasoning chars) | same field used |
| bind `127.0.0.1:8081`, key off argv and out of logs | yes | yes |

## Memory peaks

From the runs table in `strata-summary.md`. RSS is the server's process tree (engine, CPU vision helper and HTTP
front) and includes mmap'd model pages. VRAM is the whole GPU (nvidia-smi),
including the 1223 MiB in use before Strata started (desktop and others; Task 6 live check). "Strata swap" is the process tree's own VmSwap. "System swap growth" is system-wide, so it also counts
other processes paged out while Strata loaded; it only drives the 2048 MiB abort.

| Run | Quant | Context | Peak RSS MiB | Peak VRAM MiB | Strata swap MiB | System swap growth MiB |
|---|---|---|---|---|---|---|
| S1 | UD-IQ4_XS | 32768 | 33888 | 22858 | 0 | 0 |
| S2 | UD-IQ4_XS | 131072 | 37066 | 23597 | 0 | 263 |
| S3 | UD-IQ3_XXS | 32768 | 30703 | 19543 | 0 | 290 |
| S4 | UD-IQ3_XXS | 131072 | 33785 | 20787 | 0 | 14 |

Strata loads all experts into RAM (its log says "about 20 GB") and caches them on the GPU, so it needs much more
RAM than llama.cpp `fast`. On a 62 GB box, a peak of 33888–37066 MiB (UD-IQ4_XS) or 30703–33785 MiB (UD-IQ3_XXS)
leaves room for little else that is memory-heavy.

## What "matched quant" means here

S1/S2 count as matched under the spec's rules, with these accepted differences:

- **Pack tensor types (user decision, 2026-12-10).** Strata v0.2.29 stores 272 of 881 compared tensors differently,
  with no setting to avoid it:
  - 80 router tensors (`ffn_gate_inp`, `ffn_gate_inp_shexp`) F32 → BF16. The values are already BF16-exact, so this
    is lossless.
  - 192 small projections (`hc_*_down_inject` Q8_0, `hc_*_up` Q6_K (Q8_0 in UD-IQ3_XXS), `ssm_beta_alpha` Q8_0,
    `output_hc_*` Q8_0) → BF16. Max abs error 0.0156; `iq_pack.py` reports 0.65 GiB of converted trunk tensors. BF16 is larger, so this cannot make
    Strata look faster.
  - Experts, attention, shared experts, token embedding and output head keep their exact types.
    `scripts/strata_pack_check.py` reports `types match (881 tensors; 272 accepted differences)` for both quants
    and fails on any other difference.
- **MTP draft head.** Strata uses the GGUF's own in-file MTP block (`blk.40`), loaded as Q5_K and run as Q4_0 by
  `--mtp-q4 all`, with `draft_vocab.bin` (Strata's full default subset; #7832 used the English-only
  `draft_vocab_en.bin`). Drafts are verified by the full model, so this affects speed only.
- **KV cache.** Strata int8 vs llama.cpp q8_0. Both are 8-bit.
- **Rounding.** Strata computes cached experts on the GPU and part of short-prompt prefill on the CPU. Its log says
  replies "can differ slightly" from a run without that (it quotes a mean KL of about 0.004 below 1K tokens). This is
  why greedy answers are not byte-identical to llama.cpp's (next section).

## Quality

Same 45 prompts on all three, greedy, thinking off: 35 scored automatically, 10 open prompts for the user to read.

| Label | Score % | code | exact | needle | tool |
|---|---|---|---|---|---|
| llama.cpp-UD-IQ4_XS | 94.3 | 10/10 | 14/15 | 2/2 | 7/8 |
| strata-UD-IQ4_XS | 94.3 | 10/10 | 14/15 | 2/2 | 7/8 |
| strata-UD-IQ3_XXS | 97.1 | 10/10 | 14/15 | 2/2 | 8/8 |

- With 35 scored prompts, **one prompt is about 2.9 points** (derived: 100/35 = 2.857). 97.1 vs 94.3 is exactly one prompt, so it is not
  evidence that UD-IQ3_XXS is better.
- The prompts that differ (from `compare.md` and the answer files):
  - `exact_primes` ("sum of the first six prime numbers", expected 41) fails on all three. All three answer 28, the
    sum of the first five.
  - `tool_timer` ("Set a timer for 15 minutes") fails on both UD-IQ4_XS runs: llama.cpp and Strata both reply
    "I have set a timer for 15 minutes…" without calling `set_timer`. UD-IQ3_XXS calls `set_timer({"minutes":15})`.
    That one prompt is the whole 2.8-point difference (97.1 − 94.3, from the generated scores).
- **Matched quant is close to identical.** By my count of the answer files (derived, not a generated figure), 31 of 45
  answers from Strata UD-IQ4_XS are byte-identical to llama.cpp's. The other 14 are the 10 open prompts,
  `code_valid_parens` (a different but passing solution), `tool_weather` / `tool_stock` (same call and arguments;
  only the optional text before the call differs) and `tool_fx` (same call and values; the argument keys are in a
  different order). No difference points to an engine bug.
- The open prompts are side by side in `bench/results/quality/compare.md`. **Whether UD-IQ3_XXS is acceptable is
  the user's call after reading them**; the scores alone can't settle it.

## Run-to-run variance

The same config does not always give the same speed:

| When | Config | code t/s | prose t/s | tool t/s |
|---|---|---|---|---|
| Dry run, 10:01 | S1, spec 4 / 0.35 | 316.2 | 205.4 | 490.3 |
| Sweep, 10:34 | S1, spec 4 / 0.35 | 282.2 | 180.3 | 438.7 |
| Sweep, 10:33 | S1, spec 3 / 0.35 | 266.5 | 204.9 | 377.7 |
| S1 run, 10:35 | S1, spec 3 / 0.35 | 267.0 | 202.9 | 397.8 |

The spec 3 numbers repeated closely; the spec 4 numbers moved by more than 10% between two sessions. The cause is not
known (MTP acceptance with deeper drafts is one candidate). It does not change any outcome: criterion 1 passes in
every config of the sweep and in both sessions. But treat any single Strata number as uncertain by 10% or more, and the
sweep's ranking between spec 3 and spec 4 as close.

## Recommendation: adopt, with conditions

Switched on 2026-12-10: the `llm` service now runs Strata (preset `max`, 192K); see `docs/superpowers/specs/2026-12-10-strata-service-design.md`.

Per criterion, at matched quant (UD-IQ4_XS):

1. **Decode at 32K:** 1.38× (code) and 1.42× (prose), far above the 1.10× bar, and above it even at the low end of
   the observed variance.
2. **Tool calling and streaming:** pass in the harness and the smoke test, with the usage chunk the harness needs.
   But only single-call, single-turn tool use was tested.
3. **Long context:** on the long-document workloads (`long32k`, `long100k`) better, not merely within 10%: decode
   1.88× / 1.96× and TTFT 0.41× / 0.43×. On short prompts under the 128K preset, TTFT is lower on code and prose
   but higher on tool (0.199 vs 0.175 s). One Strata 128K config is as fast as its 32K config, so a single preset could replace `fast` and `long`.
4. **Memory:** no swapping by Strata (its own swap 0 MiB, the measure the criterion uses; system-wide swap grew
   263 MiB in S2 and 290 MiB in S3 while it loaded). It peaks at 33888–37066 MiB RSS (UD-IQ4_XS) and, at 128K,
   leaves about 670 MiB of VRAM (from its log).
5. **Vision:** works on the CPU.

Quality at matched quant equals llama.cpp's.

Conditions for the switch, which is a separate, later job (user decision):

- **Service:** a systemd user unit for Strata (like `llm.service`), serving on `127.0.0.1:8080` so `tailscale serve`
  and the Mac router need no change (same port and OpenAI API). Strata's HTTP front and its Python dependencies
  (jinja2) become part of the setup. The key stays in the environment, as in `serve_strata.sh`.
- **Real-app checks before relying on it:** multi-turn and parallel tool calls, tool calls while streaming, and the
  thinking-off field (`chat_template_kwargs.enable_thinking`) in the actual clients (the Mac router, editors,
  agents). Also check longer outputs and non-greedy sampling, which the harness does not cover.
- **Contexts above 128K:** llama.cpp's `max` preset (196608) has no Strata equivalent measured yet.
- **Rollback:** keep llama.cpp, `serve.sh` and `llm.service` installed, so switching back is one command.
- **Upgrades:** Strata changes fast (0.2.25–0.2.29 within one week). Pin the commit, as `config/strata.env` does,
  and re-run the pack check, smoke test and bench after every upgrade before serving it.
- **RAM budget:** with 33888–37066 MiB (UD-IQ4_XS) taken by Strata, anything else heavy on the box (builds, conversions) can push it
  into swap; the eval's swap guard is not part of a service.

**UD-IQ3_XXS:** it passes every criterion too, but it is barely faster than UD-IQ4_XS on Strata; its only clear gain
is memory (peak VRAM 19543 vs 22858 MiB, peak RSS 30703 vs 33888 MiB at 32K). Its quality score differs from the baseline by a single prompt. Whether to use it
is the user's call after reading the open answers in `bench/results/quality/compare.md`. The default
recommendation is UD-IQ4_XS.

## Files

- Generated: `bench/results/strata-summary.md` (S1-S4), `bench/results/strata-192k-summary.md`
  (S5, the service presets), `bench/results/results.jsonl` (rows with engine `strata`),
  `bench/results/quality/`, `docs/benchmarks.md`.
- Scripts: `scripts/setup_strata.sh`, `scripts/serve_strata.sh`, `scripts/strata_eval.sh`, `scripts/strata_eval.py`,
  `scripts/strata_pack_check.py`, `bench/quality.py`, `config/strata.env`.
- Research note: `docs/research/2026-12-10-strata.md`.
