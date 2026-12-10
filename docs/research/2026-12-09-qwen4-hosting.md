# Fastest way to host Qwen4-35B-A3B on the M5 Max and the RTX 3090

Date: 2026-12-09. Deep-research run: web search across 5 angles, about 19 sources fetched, each claim
checked by 3 adversarial votes (2 refutes kill it). Inputs for 1a (3090 baseline) and
1c (Strata). The model is about 5 days old and engines change daily, so treat the numbers as a dated
snapshot.

## Bottom line

Mainline **llama.cpp** is still the fastest engine with all features (tool calling, vision, MTP) on
both machines. Keep the engram table (`per_layer_token_embd`) off the GPU on CUDA, load everything else
on the GPU, and use the built-in MTP head.

| Machine | Expected decode | Best setup found |
|---|---|---|
| M5 Max 64 GB | ~91 without MTP, ~99–118 with MTP | llama.cpp Metal, UD-Q4_K_XL, MTP depth 1 (our tuning: 84 → 99–113 tok/s) |
| RTX 3090 | ~120–133 | llama.cpp CUDA, all layers on the GPU, engram in RAM, Q4_K_M; MTP gains are small |

## Findings

### Engram placement matters most (high confidence, 3-0)
- llama.cpp commit 95da4ba (2026-08-27): qwen4exp keeps the table on the host. It is 26.8 GiB at
  IQ4_NL and is read as 16 small gathers per token with almost no locality.
- On a 3090, `-ot per_layer_token_embd=CUDA0` fails to allocate at Q4 (32,644 MiB). At IQ1_S it runs
  **2.25 tok/s vs 138.8** with the table in RAM. The likely cause is that CUDA has no GET_ROWS for
  IQ4_NL, so the work falls back to the CPU over PCIe.
- Unsloth recommends `--load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU --spec-type
  draft-mtp --spec-draft-n-max 2` on mainline llama.cpp from PR #33626 onward. MTP is built into every
  GGUF, with no `-md`. MTP acceptance is ~0.89 at depth 1, ~0.68 at depth 2 and ~0.5 at depth 3;
  depths 3–4 are slower than 2.

### M5 Max
- **llama.cpp Metal** (Unsloth, 128 GB M5 Max): UD-Q4_K_XL 91.2 tok/s without MTP, **118.5 on code at
  MTP depth 1** (1.30×), 118.8 at depth 3. Our 64 GB results are within noise of this. *(high, 3-0)*
- **MLX**:
  - mlx-lm 4-bit (34 GB): 75 tok/s at a 512-token prompt, 69 at 4K. Text only, no MTP.
  - **Ollama 0.40.21** (MLX runner, NVFP4): median 102 tok/s on longer replies, 75–90 on fixed
    writing tests. On Ollama's GGUF runner MTP was *slower* (84.1 vs 95.6).
  - **oMLX** supports images, MTP and SSD offload of the engram table, but no speed numbers were
    found.
  
  *(medium)*
- Our tuning on this Mac (bench/results): engram placement (gpu vs cpu) and quant (Q4_K_XL vs IQ4_XS)
  differ by ≤4 tok/s. MTP is the main lever (+10–15 tok/s, up to ~113 on code).

### RTX 3090
- **llama.cpp, all layers on GPU, engram in RAM** (InsiderLLM, b1579b025, `-ngl 99 -fa 1 -lzm off`):
  - UD-Q4_K_M: **126.6 tok/s** at depth 0, 122.0 at 4K and 120.7 at 8K. pp512 is 4,614 tok/s and VRAM
    peaks at 22.3 GiB.
  - Lazy reading from NVMe: 123.5. IQ1_S: 138.8. *(3-0)*
- **MTP on the 3090 is marginal** (updated Dec 7 weights, b13012): depth 2 is 120.1 short (0.98×) and
  133.3 long (1.12×), against 122.4/118.5 without MTP. Depth 3 is slower. The often-quoted **157 tok/s
  is Qwen3.6**, not Qwen4.
- **`LLAMA_MMAP_RANDOM=1`** (env var, prefetch on by default, qwen4exp only): the engram table's
  resident RAM goes from **26.8 GiB to 1.2 GiB** with no speed loss in a cold perplexity run. Decode
  tok/s was not measured. This is worth adding to the 1a tuner for long context on the 62 GB box.
  *(high, primary source)*
- **Strata** (1c): 0.1.76 FAST mode (`STRATA_NV_Q4=1`), 3090 with MTP **173 → 199 tok/s**, 4K prefill
  3,187 → 3,981.
  - It uses 2–3-bit Compact quants (13.4–16.6 GB), which are not comparable to Q4.
  - The numbers are vendor-reported.
  - On Mac, Strata speeds up prefill 2.7–4.4× but leaves decode unchanged. KV cache is int8 only.
  
  *(medium)*
- **vLLM**: no Qwen4 single-3090 data. Qwen3.6 on *dual* 3090s ran ~187 tok/s without MTP, and MTP
  halved it, possibly due to misconfiguration. *(low)*

## Refuted in verification
- `--moe-cache-mib` doubles decode on 24 GB GPUs (69–72 → 131–138). **Refuted 1-2.**
- EXL3 quants keep vision and MTP. **Refuted 1-2**: the checkpoint was Qwen3.6.
- The AWQ 35B-A3B checkpoint cannot fit one 3090 in vLLM. **Refuted 0-3.**
- llama.cpp tool calling breaks down around 30K context. **Refuted 0-3.**
- MTP disabled in vLLM because of a profile-run OOM. **Refuted 1-2.**

## Gaps / open questions
- No verified Qwen4 data for ExLlamaV3/TabbyAPI, SGLang, ik_llama.cpp or LM Studio.
- No 128K–196K long-context measurements on either machine. Our Mac benchmarks are the first.
- oMLX throughput with MTP, vision and engram SSD offload on the M5 Max is unknown.
- 3090 decode and memory at 128K–196K context with q8_0/q4 KV and `LLAMA_MMAP_RANDOM` are unknown.
- Would a CUDA GET_ROWS kernel for IQ4_NL make partial GPU placement of the engram table worthwhile?

## Caveats
Most numbers come from a single source each: the quant vendor (Unsloth), an engine vendor (Strata) or
single-author blogs. None was replicated. Mac sources used 128 GB machines. MTP gains depend on the
build, the weight revision (Dec 7), prompt type (code > prose) and sampling.

## Implications for this project
- **1b (Mac):** no change. Our tuned setup (UD-Q4_K_XL, MTP 1, engram on the GPU) matches the best
  published result.
- **1a (3090):**
  - Expect ~125 tok/s rather than ≥150.
  - Keep MTP depth in the tuner, but expect 0–1 to win on short prompts.
  - Add `LLAMA_MMAP_RANDOM=1` as a tuner option to free RAM for long context.
  - `--moe-cache-mib` stays optional.
- **1c (Strata):** compare at a matching quant tier. The 199 tok/s figure is from 2–3-bit quants.

## Sources
Primary:
- https://unsloth.ai/docs/models/qwen4
- https://app.semanticdiff.com/gh/ggml-org/llama.cpp/commit/95da4ba86065dda8659981a508dfb52d8c3f1032
- https://github.com/ggml-org/llama.cpp/issues/20164
- https://huggingface.co/MilesQLi/Qwen3.6-35B-A3B-exl3

Blogs, secondary and forum:
- https://insiderllm.com/guides/qwen-4-35b-a3b-rtx-3090-3060/
- https://buttondown.com/insiderllm/archive/the-whole-qwen-35b-fits-on-a-3090-no-offload-at/
- https://yomotherboard.com/qwen-4-35b-a3b-benchmark-on-an-m5-max-macbook-pro/
- https://braindetox.kr/zh/posts/qwen4_on_device_release_2026.html
- https://ai-tldr.dev/releases/strata-v0-2-28/
- https://mykolaaleksandrov.dev/posts/2026/12/running-qwen4-35b-a3b-locally/
- https://mykolaaleksandrov.dev/posts/2026/12/strata-vs-llamacpp-qwen4/
- https://raw.githubusercontent.com/dmore/club-3090-recipes-serving-llm-cuda-rtx3090/master/BENCHMARKS.md
- https://alexander-ollman.github.io/qwen3.6-on-rtx3090/qwen3.6-on-rtx3090.html
- https://localbench.substack.com/p/kv-cache-quantization-benchmark
- https://prismix.dev/news/38e8d80cfe78
- https://forums.developer.nvidia.com/t/qwen3-5-tool-calling-finally-fixed-possibly/366451
- https://huggingface.co/froggeric/Qwen-Fixed-Chat-Templates/blob/main/README.md
