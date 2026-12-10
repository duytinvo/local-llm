# Benchmarks

Generated from `bench/results/results.jsonl` (latest result per machine/engine/preset/config/workload). Greedy, thinking off, 512 max tokens, median of 3 runs.

Mac full-workload rows were measured on the `long` preset; the router default is `max` (same speed, larger context).

## MacBook-Pro.local

### Summary

Each cell: decode tok/s / time to first token; long documents also show how fast the prompt was read.

| workload | strata-metal 0.1.77 · long · Dec 10 12:37 | llama.cpp-metal 9aeaa889c · long · Dec 10 12:27 | ollama-mlx 0.40.21 · long · Dec 10 12:19 | ollama-gguf 0.40.21 · long · Dec 10 11:54 | llama.cpp-metal f7c9e791e · long · Dec 10 09:43 | strata-metal 0.1.77 · long · Dec 10 09:39 | llama.cpp-metal f7c9e791e · long · Dec 9 23:46 |
|---|---|---|---|---|---|---|---|
| code | 99.8 / 0.15 s | 95.5 / 0.14 s | 110.0 / 0.14 s | 87.0 / 0.12 s | 101.6 / 0.13 s | 110.8 / 0.14 s | 90.5 / 0.16 s |
| prose | 99.8 / 0.27 s | 84.6 / 0.14 s | 80.1 / 0.14 s | 86.5 / 0.12 s | 87.0 / 0.13 s | 107.9 / 0.23 s | 78.4 / 0.15 s |
| tool call | 149.0 / 0.23 s | 142.6 / 0.19 s | 126.3 / 0.24 s | — / 0.39 s | 149.6 / 0.18 s | 179.1 / 0.19 s | 138.5 / 0.21 s |
| ~32K-token document | 111.1 / 11.4 s (2,721 tok/s read) | 91.9 / 24.5 s (1,260 tok/s read) | 123.6 / 20.7 s (1,493 tok/s read) | 83.2 / 17.0 s (1,818 tok/s read) | 99.9 / 21.6 s (1,428 tok/s read) | 127.9 / 9.2 s (3,365 tok/s read) | 113.7 / 19.5 s (1,582 tok/s read) |
| ~100K-token document | 94.1 / 40.2 s (2,400 tok/s read) | 80.7 / 87.4 s (1,103 tok/s read) | 108.9 / 81.0 s (1,191 tok/s read) | 66.3 / 65.6 s (1,471 tok/s read) | 85.7 / 79.3 s (1,217 tok/s read) | 120.4 / 30.0 s (3,219 tok/s read) | 84.4 / 82.5 s (1,169 tok/s read) |

- strata-metal 0.1.77 · long · Dec 10 12:37: ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) run=ollama-comparison vision=on
- llama.cpp-metal 9aeaa889c · long · Dec 10 12:27: ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=ollama-comparison
- ollama-mlx 0.40.21 · long · Dec 10 12:19: ctx=131072 host=M5 Max 64GB model=qwen4:35b-a3b-nvfp4 run=ollama-comparison runner=mlx thinking_off=reasoning_effort=none
- ollama-gguf 0.40.21 · long · Dec 10 11:54: ctx=131072 flash_attention=on host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL (merged) run=ollama-comparison thinking_off=reasoning_effort=none
- llama.cpp-metal f7c9e791e · long · Dec 10 09:43: ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison
- strata-metal 0.1.77 · long · Dec 10 09:39: ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off
- llama.cpp-metal f7c9e791e · long · Dec 9 23:46: engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062

### All results

| engine | preset | config | workload | decode t/s | prefill t/s | TTFT s | ok |
|---|---|---|---|---|---|---|---|
| llama.cpp-metal 9aeaa889c | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=ollama-comparison | code | 95.5 | 495.4 | 0.145 | ✓ |
| llama.cpp-metal 9aeaa889c | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=ollama-comparison | long100k | 80.7 | 1103.0 | 87.435 | ✓ |
| llama.cpp-metal 9aeaa889c | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=ollama-comparison | long32k | 91.9 | 1259.8 | 24.53 | ✓ |
| llama.cpp-metal 9aeaa889c | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=ollama-comparison | prose | 84.6 | 451.4 | 0.138 | ✓ |
| llama.cpp-metal 9aeaa889c | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=ollama-comparison | tool | 142.6 | 979.3 | 0.194 | ✓ |
| llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | code | 101.6 | 532.1 | 0.133 | ✓ |
| llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | long100k | 85.7 | 1216.9 | 79.256 | ✓ |
| llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | long32k | 99.9 | 1428.0 | 21.639 | ✓ |
| llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | prose | 87.0 | 475.1 | 0.13 | ✓ |
| llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | tool | 149.6 | 1056.0 | 0.178 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=0 quant=UD-IQ4_XS rss_mib=22113 | code | 81.1 | 545.6 | 0.13 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=0 quant=UD-IQ4_XS rss_mib=22113 | prose | 81.0 | 470.2 | 0.128 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=1 quant=UD-IQ4_XS rss_mib=23057 | code | 97.0 | 515.9 | 0.138 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=1 quant=UD-IQ4_XS rss_mib=23057 | prose | 83.3 | 453.8 | 0.139 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=2 quant=UD-IQ4_XS rss_mib=23063 | code | 112.5 | 506.3 | 0.14 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=2 quant=UD-IQ4_XS rss_mib=23063 | prose | 81.3 | 452.2 | 0.139 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=5.0 mtp_n=2 quant=UD-Q4_K_XL rss_mib=26633 | code | 112.4 | 479.0 | 0.15 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=5.0 mtp_n=2 quant=UD-Q4_K_XL rss_mib=26633 | prose | 80.2 | 417.8 | 0.148 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=5.1 mtp_n=1 quant=UD-Q4_K_XL rss_mib=26935 | code | 106.5 | 577.8 | 0.121 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=5.1 mtp_n=1 quant=UD-Q4_K_XL rss_mib=26935 | prose | 87.2 | 452.1 | 0.135 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=6.1 mtp_n=0 quant=UD-Q4_K_XL rss_mib=25668 | code | 88.2 | 589.5 | 0.124 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=6.1 mtp_n=0 quant=UD-Q4_K_XL rss_mib=25668 | prose | 87.6 | 513.9 | 0.119 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-IQ4_XS rss_mib=23049 | code | 98.8 | 498.6 | 0.142 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-IQ4_XS rss_mib=23049 | prose | 84.5 | 449.7 | 0.136 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | code | 90.5 | 460.8 | 0.156 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | long100k | 84.4 | 1169.2 | 82.486 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | long32k | 113.7 | 1581.6 | 19.539 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | prose | 78.4 | 418.1 | 0.151 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | tool | 138.5 | 917.9 | 0.207 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=2 quant=UD-IQ4_XS rss_mib=23044 | code | 110.8 | 501.1 | 0.143 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=2 quant=UD-IQ4_XS rss_mib=23044 | prose | 79.4 | 423.5 | 0.143 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=3.0 mtp_n=2 quant=UD-Q4_K_XL rss_mib=26963 | code | 109.3 | 503.9 | 0.144 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=3.0 mtp_n=2 quant=UD-Q4_K_XL rss_mib=26963 | prose | 81.0 | 440.5 | 0.142 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=4.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=26924 | code | 112.9 | 584.2 | 0.121 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=4.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=26924 | prose | 84.9 | 480.9 | 0.128 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=6.0 mtp_n=0 quant=UD-IQ4_XS rss_mib=22375 | code | 86.9 | 629.4 | 0.114 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=6.0 mtp_n=0 quant=UD-IQ4_XS rss_mib=22375 | prose | 81.9 | 488.4 | 0.127 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=7.0 mtp_n=0 quant=UD-Q4_K_XL rss_mib=26425 | code | 88.6 | 577.0 | 0.125 | ✓ |
| llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=7.0 mtp_n=0 quant=UD-Q4_K_XL rss_mib=26425 | prose | 87.7 | 514.1 | 0.12 | ✓ |
| ollama-gguf 0.40.21 | long | ctx=131072 flash_attention=on host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL (merged) run=ollama-comparison thinking_off=reasoning_effort=none | code | 87.0 | 611.3 | 0.119 | ✓ |
| ollama-gguf 0.40.21 | long | ctx=131072 flash_attention=on host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL (merged) run=ollama-comparison thinking_off=reasoning_effort=none | long100k | 66.3 | 1470.6 | 65.581 | ✓ |
| ollama-gguf 0.40.21 | long | ctx=131072 flash_attention=on host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL (merged) run=ollama-comparison thinking_off=reasoning_effort=none | long32k | 83.2 | 1818.1 | 16.997 | ✓ |
| ollama-gguf 0.40.21 | long | ctx=131072 flash_attention=on host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL (merged) run=ollama-comparison thinking_off=reasoning_effort=none | prose | 86.5 | 527.5 | 0.116 | ✓ |
| ollama-gguf 0.40.21 | long | ctx=131072 flash_attention=on host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL (merged) run=ollama-comparison thinking_off=reasoning_effort=none | tool | — | 476.8 | 0.393 | ✓ |
| ollama-mlx 0.40.21 | long | ctx=131072 host=M5 Max 64GB model=qwen4:35b-a3b-nvfp4 run=ollama-comparison runner=mlx thinking_off=reasoning_effort=none | code | 110.0 | 510.7 | 0.141 | ✓ |
| ollama-mlx 0.40.21 | long | ctx=131072 host=M5 Max 64GB model=qwen4:35b-a3b-nvfp4 run=ollama-comparison runner=mlx thinking_off=reasoning_effort=none | long100k | 108.9 | 1190.9 | 80.987 | ✓ |
| ollama-mlx 0.40.21 | long | ctx=131072 host=M5 Max 64GB model=qwen4:35b-a3b-nvfp4 run=ollama-comparison runner=mlx thinking_off=reasoning_effort=none | long32k | 123.6 | 1493.0 | 20.699 | ✓ |
| ollama-mlx 0.40.21 | long | ctx=131072 host=M5 Max 64GB model=qwen4:35b-a3b-nvfp4 run=ollama-comparison runner=mlx thinking_off=reasoning_effort=none | prose | 80.1 | 449.4 | 0.137 | ✓ |
| ollama-mlx 0.40.21 | long | ctx=131072 host=M5 Max 64GB model=qwen4:35b-a3b-nvfp4 run=ollama-comparison runner=mlx thinking_off=reasoning_effort=none | tool | 126.3 | 773.9 | 0.244 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) run=ollama-comparison vision=on | code | 99.8 | 469.8 | 0.153 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) run=ollama-comparison vision=on | long100k | 94.1 | 2400.4 | 40.179 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) run=ollama-comparison vision=on | long32k | 111.1 | 2721.0 | 11.357 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) run=ollama-comparison vision=on | prose | 99.8 | 230.6 | 0.272 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) run=ollama-comparison vision=on | tool | 149.0 | 823.2 | 0.228 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | code | 110.8 | 531.9 | 0.135 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | long100k | 120.4 | 3218.9 | 29.962 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | long32k | 127.9 | 3365.3 | 9.183 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | prose | 107.9 | 272.9 | 0.227 | ✓ |
| strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | tool | 179.1 | 969.8 | 0.193 | ✓ |

## aiml

### Summary

Each cell: decode tok/s / time to first token; long documents also show how fast the prompt was read.

| workload | llama.cpp f7c9e791e · max · Dec 10 01:10 | llama.cpp f7c9e791e · long · Dec 10 01:03 | llama.cpp f7c9e791e · fast · Dec 10 00:44 | llama.cpp f7c9e791e · long · Dec 10 00:43 |
|---|---|---|---|---|
| code | 123.2 / 0.28 s | 141.2 / 0.23 s | 193.2 / 0.12 s | 164.2 / 0.19 s |
| prose | 91.7 / 0.27 s | 101.5 / 0.22 s | 143.0 / 0.12 s | 112.3 / 0.18 s |
| tool call | 197.8 / 0.21 s | 228.8 / 0.17 s | 301.2 / 0.13 s | ✗ |
| ~32K-token document | 127.1 / 20.6 s (1,500 tok/s read) | 143.3 / 17.5 s (1,768 tok/s read) | 182.5 / 10.7 s (2,894 tok/s read) | ✗ |
| ~100K-token document | 120.1 / 64.9 s (1,486 tok/s read) | 132.4 / 55.2 s (1,747 tok/s read) | — | ✗ |

- llama.cpp f7c9e791e · max · Dec 10 01:10: MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11
- llama.cpp f7c9e791e · long · Dec 10 01:03: LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7
- llama.cpp f7c9e791e · fast · Dec 10 00:44: FAST_CTX=32768 FAST_KV=q8_0 FAST_MOE_CACHE_MIB=0 FAST_MTP_N=2 FAST_N_CPU_MOE=0
- llama.cpp f7c9e791e · long · Dec 10 00:43: LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4

### All results

| engine | preset | config | workload | decode t/s | prefill t/s | TTFT s | ok |
|---|---|---|---|---|---|---|---|
| llama.cpp f7c9e791e | fast | FAST_CTX=32768 FAST_KV=q8_0 FAST_MOE_CACHE_MIB=0 FAST_MTP_N=2 FAST_N_CPU_MOE=0 | code | 193.2 | 590.1 | 0.124 | ✓ |
| llama.cpp f7c9e791e | fast | FAST_CTX=32768 FAST_KV=q8_0 FAST_MOE_CACHE_MIB=0 FAST_MTP_N=2 FAST_N_CPU_MOE=0 | long32k | 182.5 | 2893.6 | 10.68 | ✓ |
| llama.cpp f7c9e791e | fast | FAST_CTX=32768 FAST_KV=q8_0 FAST_MOE_CACHE_MIB=0 FAST_MTP_N=2 FAST_N_CPU_MOE=0 | prose | 143.0 | 519.0 | 0.12 | ✓ |
| llama.cpp f7c9e791e | fast | FAST_CTX=32768 FAST_KV=q8_0 FAST_MOE_CACHE_MIB=0 FAST_MTP_N=2 FAST_N_CPU_MOE=0 | tool | 301.2 | 1462.6 | 0.129 | ✓ |
| llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=0 n_cpu_moe=0 | code | 122.6 | 607.5 | 0.115 | ✓ |
| llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=0 n_cpu_moe=0 | prose | 121.5 | 573.0 | 0.109 | ✓ |
| llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=1 n_cpu_moe=0 | code | 167.8 | 583.4 | 0.123 | ✓ |
| llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=1 n_cpu_moe=0 | prose | 144.9 | 524.5 | 0.12 | ✓ |
| llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=2 n_cpu_moe=0 | code | 192.0 | 580.6 | 0.122 | ✓ |
| llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=2 n_cpu_moe=0 | prose | 140.6 | 531.2 | 0.119 | ✓ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | code | 164.2 | 381.2 | 0.187 | ✓ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | long100k | — | — | — | ✗ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | long32k | — | — | — | ✗ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | prose | 112.3 | 340.0 | 0.182 | ✓ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | tool | — | — | — | ✗ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | code | 141.2 | 314.9 | 0.227 | ✓ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | long100k | 132.4 | 1747.4 | 55.195 | ✓ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | long32k | 143.3 | 1768.1 | 17.477 | ✓ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | prose | 101.5 | 279.0 | 0.224 | ✓ |
| llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | tool | 228.8 | 1071.3 | 0.175 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=0 n_cpu_moe=1 | code | 116.2 | 518.9 | 0.136 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=0 n_cpu_moe=1 | prose | 114.4 | 480.6 | 0.131 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=0 n_cpu_moe=3 | code | 107.4 | 427.7 | 0.165 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=0 n_cpu_moe=3 | prose | 106.7 | 393.8 | 0.16 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=1 n_cpu_moe=4 | code | — | — | — | ✗ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=1 n_cpu_moe=4 | prose | — | — | — | ✗ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=1 n_cpu_moe=7 | code | 125.8 | 323.7 | 0.226 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=1 n_cpu_moe=7 | prose | 109.6 | 272.5 | 0.221 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=2 n_cpu_moe=4 | code | 160.4 | 380.2 | 0.187 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=2 n_cpu_moe=4 | prose | 120.3 | 335.6 | 0.183 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=2 n_cpu_moe=7 | code | 138.5 | 314.2 | 0.225 | ✓ |
| llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=2 n_cpu_moe=7 | prose | 106.3 | 276.6 | 0.224 | ✓ |
| llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | code | 123.2 | 256.2 | 0.283 | ✓ |
| llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | long100k | 120.1 | 1486.0 | 64.902 | ✓ |
| llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | long32k | 127.1 | 1500.4 | 20.596 | ✓ |
| llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | prose | 91.7 | 225.4 | 0.274 | ✓ |
| llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | tool | 197.8 | 907.5 | 0.207 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=0 n_cpu_moe=4 | code | 104.5 | 398.2 | 0.18 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=0 n_cpu_moe=4 | prose | 104.1 | 355.1 | 0.172 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=0 n_cpu_moe=6 | code | 98.0 | 347.8 | 0.208 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=0 n_cpu_moe=6 | prose | 97.0 | 305.8 | 0.203 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=1 n_cpu_moe=11 | code | 112.2 | 260.9 | 0.28 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=1 n_cpu_moe=11 | prose | 96.5 | 227.0 | 0.273 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=1 n_cpu_moe=9 | code | 118.1 | 285.2 | 0.252 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=1 n_cpu_moe=9 | prose | 101.4 | 251.4 | 0.249 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=2 n_cpu_moe=11 | code | 129.5 | 257.5 | 0.28 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=2 n_cpu_moe=11 | prose | 94.4 | 227.0 | 0.273 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=2 n_cpu_moe=9 | code | 138.6 | 282.6 | 0.251 | ✓ |
| llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=2 n_cpu_moe=9 | prose | 100.1 | 249.7 | 0.247 | ✓ |
