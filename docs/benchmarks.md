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

| workload | ollama 0.40.21 · ollama-2 · Dec 10 19:49 | ollama 0.40.21 · ollama-1 · Dec 10 19:41 | llama.cpp f7c9e791e · max · Dec 10 19:28 | strata 3f72fa282 · max · Dec 10 19:23 | strata 3f72fa282 · max · Dec 10 12:30 | strata 3f72fa282 · long · Dec 10 10:41 | strata 3f72fa282 · long · Dec 10 10:36 | llama.cpp f7c9e791e · max · Dec 10 01:10 | llama.cpp f7c9e791e · long · Dec 10 01:03 | llama.cpp f7c9e791e · fast · Dec 10 00:44 | llama.cpp f7c9e791e · long · Dec 10 00:43 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| code | 100.0 / 0.16 s | 107.8 / 0.12 s | 124.8 / 0.28 s | 266.9 / 0.15 s | 275.5 / 0.15 s | 254.4 / 0.14 s | 261.1 / 0.15 s | 123.2 / 0.28 s | 141.2 / 0.23 s | 193.2 / 0.12 s | 164.2 / 0.19 s |
| prose | 98.7 / 0.16 s | 107.3 / 0.12 s | 89.9 / 0.28 s | 214.5 / 0.18 s | 203.9 / 0.18 s | 203.8 / 0.19 s | 201.2 / 0.18 s | 91.7 / 0.27 s | 101.5 / 0.22 s | 143.0 / 0.12 s | 112.3 / 0.18 s |
| tool call | — / 0.35 s | — / 0.33 s | 195.9 / 0.21 s | 439.1 / 0.21 s | 428.7 / 0.20 s | 367.7 / 0.20 s | 374.5 / 0.20 s | 197.8 / 0.21 s | 228.8 / 0.17 s | 301.2 / 0.13 s | ✗ |
| ~32K-token document | 79.0 / 14.1 s (2,193 tok/s read) | 83.6 / 10.7 s (2,883 tok/s read) | 132.1 / 20.0 s (1,545 tok/s read) | 281.5 / 6.8 s (4,555 tok/s read) | 274.8 / 7.0 s (4,394 tok/s read) | 271.7 / 7.0 s (4,396 tok/s read) | 269.9 / 7.2 s (4,276 tok/s read) | 127.1 / 20.6 s (1,500 tok/s read) | 143.3 / 17.5 s (1,768 tok/s read) | 182.5 / 10.7 s (2,894 tok/s read) | ✗ |
| ~100K-token document | 55.6 / 46.5 s (2,072 tok/s read) | 56.7 / 35.8 s (2,692 tok/s read) | 117.3 / 67.2 s (1,435 tok/s read) | 249.3 / 23.1 s (4,168 tok/s read) | 253.1 / 23.7 s (4,069 tok/s read) | 250.6 / 23.4 s (4,126 tok/s read) | 260.0 / 24.0 s (4,024 tok/s read) | 120.1 / 64.9 s (1,486 tok/s read) | 132.4 / 55.2 s (1,747 tok/s read) | — | ✗ |

- ollama 0.40.21 · ollama-2 · Dec 10 19:49: compare=ollama-2 ctx=131072 own_swap_mib=0 parallel=2 peak_rss_mib=18176 peak_vram_mib=23192 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"reasoning_effort": "none"}
- ollama 0.40.21 · ollama-1 · Dec 10 19:41: compare=ollama-1 ctx=196608 own_swap_mib=12 parallel=1 peak_rss_mib=21797 peak_vram_mib=23167 quant=UD-IQ4_XS system_swap_growth_mib=314 thinking_off={"reasoning_effort": "none"}
- llama.cpp f7c9e791e · max · Dec 10 19:28: compare=llama.cpp-max ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=25856 peak_vram_mib=23280 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}}
- strata 3f72fa282 · max · Dec 10 19:23: compare=strata ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=37992 peak_vram_mib=23597 quant=UD-IQ4_XS spec=3 spec_min_p=0.35 system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}}
- strata 3f72fa282 · max · Dec 10 12:30: ctx=196608 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37070 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=23596
- strata 3f72fa282 · long · Dec 10 10:41: ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ3_XXS rss_mib=33785 spec=3 spec_min_p=0.35 swap_growth_mib=14 vision=cpu vram_mib=20787
- strata 3f72fa282 · long · Dec 10 10:36: ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37066 spec=3 spec_min_p=0.35 swap_growth_mib=263 vision=cpu vram_mib=23597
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
| llama.cpp f7c9e791e | max | compare=llama.cpp-max ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=25856 peak_vram_mib=23280 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | code | 124.8 | 253.6 | 0.284 | ✓ |
| llama.cpp f7c9e791e | max | compare=llama.cpp-max ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=25856 peak_vram_mib=23280 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | long100k | 117.3 | 1434.6 | 67.23 | ✓ |
| llama.cpp f7c9e791e | max | compare=llama.cpp-max ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=25856 peak_vram_mib=23280 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | long32k | 132.1 | 1544.7 | 20.005 | ✓ |
| llama.cpp f7c9e791e | max | compare=llama.cpp-max ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=25856 peak_vram_mib=23280 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | prose | 89.9 | 223.6 | 0.277 | ✓ |
| llama.cpp f7c9e791e | max | compare=llama.cpp-max ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=25856 peak_vram_mib=23280 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | tool | 195.9 | 917.5 | 0.207 | ✓ |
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
| ollama 0.40.21 | ollama-1 | compare=ollama-1 ctx=196608 own_swap_mib=12 parallel=1 peak_rss_mib=21797 peak_vram_mib=23167 quant=UD-IQ4_XS system_swap_growth_mib=314 thinking_off={"reasoning_effort": "none"} | code | 107.8 | 578.2 | 0.124 | ✓ |
| ollama 0.40.21 | ollama-1 | compare=ollama-1 ctx=196608 own_swap_mib=12 parallel=1 peak_rss_mib=21797 peak_vram_mib=23167 quant=UD-IQ4_XS system_swap_growth_mib=314 thinking_off={"reasoning_effort": "none"} | long100k | 56.7 | 2691.7 | 35.831 | ✓ |
| ollama 0.40.21 | ollama-1 | compare=ollama-1 ctx=196608 own_swap_mib=12 parallel=1 peak_rss_mib=21797 peak_vram_mib=23167 quant=UD-IQ4_XS system_swap_growth_mib=314 thinking_off={"reasoning_effort": "none"} | long32k | 83.6 | 2883.4 | 10.718 | ✓ |
| ollama 0.40.21 | ollama-1 | compare=ollama-1 ctx=196608 own_swap_mib=12 parallel=1 peak_rss_mib=21797 peak_vram_mib=23167 quant=UD-IQ4_XS system_swap_growth_mib=314 thinking_off={"reasoning_effort": "none"} | prose | 107.3 | 510.0 | 0.122 | ✓ |
| ollama 0.40.21 | ollama-1 | compare=ollama-1 ctx=196608 own_swap_mib=12 parallel=1 peak_rss_mib=21797 peak_vram_mib=23167 quant=UD-IQ4_XS system_swap_growth_mib=314 thinking_off={"reasoning_effort": "none"} | tool | — | 564.2 | 0.333 | ✓ |
| ollama 0.40.21 | ollama-2 | compare=ollama-2 ctx=131072 own_swap_mib=0 parallel=2 peak_rss_mib=18176 peak_vram_mib=23192 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"reasoning_effort": "none"} | code | 100.0 | 438.1 | 0.164 | ✓ |
| ollama 0.40.21 | ollama-2 | compare=ollama-2 ctx=131072 own_swap_mib=0 parallel=2 peak_rss_mib=18176 peak_vram_mib=23192 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"reasoning_effort": "none"} | long100k | 55.6 | 2072.2 | 46.542 | ✓ |
| ollama 0.40.21 | ollama-2 | compare=ollama-2 ctx=131072 own_swap_mib=0 parallel=2 peak_rss_mib=18176 peak_vram_mib=23192 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"reasoning_effort": "none"} | long32k | 79.0 | 2192.8 | 14.094 | ✓ |
| ollama 0.40.21 | ollama-2 | compare=ollama-2 ctx=131072 own_swap_mib=0 parallel=2 peak_rss_mib=18176 peak_vram_mib=23192 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"reasoning_effort": "none"} | prose | 98.7 | 394.5 | 0.156 | ✓ |
| ollama 0.40.21 | ollama-2 | compare=ollama-2 ctx=131072 own_swap_mib=0 parallel=2 peak_rss_mib=18176 peak_vram_mib=23192 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"reasoning_effort": "none"} | tool | — | 532.0 | 0.355 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ3_XXS rss_mib=30703 spec=3 spec_min_p=0.35 swap_growth_mib=290 vision=cpu vram_mib=19543 | code | 279.1 | 486.9 | 0.146 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ3_XXS rss_mib=30703 spec=3 spec_min_p=0.35 swap_growth_mib=290 vision=cpu vram_mib=19543 | prose | 198.6 | 339.9 | 0.179 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ3_XXS rss_mib=30703 spec=3 spec_min_p=0.35 swap_growth_mib=290 vision=cpu vram_mib=19543 | tool | 378.4 | 1008.1 | 0.188 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33718 spec=2 spec_min_p=0.35 swap_growth_mib=28 vision=cpu vram_mib=22790 | code | 238.8 | 508.5 | 0.142 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33718 spec=2 spec_min_p=0.35 swap_growth_mib=28 vision=cpu vram_mib=22790 | prose | 202.9 | 329.2 | 0.19 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33718 spec=2 spec_min_p=0.35 swap_growth_mib=28 vision=cpu vram_mib=22790 | tool | 333.2 | 900.1 | 0.21 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33720 spec=4 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=22826 | code | 282.2 | 507.1 | 0.144 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33720 spec=4 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=22826 | prose | 180.3 | 336.2 | 0.184 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33720 spec=4 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=22826 | tool | 438.7 | 917.2 | 0.205 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33724 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=22856 | code | 266.5 | 506.5 | 0.144 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33724 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=22856 | prose | 204.9 | 341.1 | 0.185 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33724 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=22856 | tool | 377.7 | 940.6 | 0.202 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33758 spec=3 spec_min_p=0.25 swap_growth_mib=22 vision=cpu vram_mib=22858 | code | 269.8 | 461.3 | 0.156 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33758 spec=3 spec_min_p=0.25 swap_growth_mib=22 vision=cpu vram_mib=22858 | prose | 196.6 | 335.4 | 0.184 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33758 spec=3 spec_min_p=0.25 swap_growth_mib=22 vision=cpu vram_mib=22858 | tool | 335.3 | 929.2 | 0.2 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33759 spec=2 spec_min_p=0.25 swap_growth_mib=0 vision=cpu vram_mib=22792 | code | 241.6 | 445.7 | 0.159 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33759 spec=2 spec_min_p=0.25 swap_growth_mib=0 vision=cpu vram_mib=22792 | prose | 193.8 | 335.3 | 0.188 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33759 spec=2 spec_min_p=0.25 swap_growth_mib=0 vision=cpu vram_mib=22792 | tool | 341.4 | 887.3 | 0.211 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33764 spec=4 spec_min_p=0.25 swap_growth_mib=0 vision=cpu vram_mib=22826 | code | 281.1 | 503.1 | 0.143 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33764 spec=4 spec_min_p=0.25 swap_growth_mib=0 vision=cpu vram_mib=22826 | prose | 178.0 | 342.3 | 0.184 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33764 spec=4 spec_min_p=0.25 swap_growth_mib=0 vision=cpu vram_mib=22826 | tool | 405.3 | 926.2 | 0.204 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33888 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=22858 | code | 267.0 | 456.8 | 0.157 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33888 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=22858 | prose | 202.9 | 331.7 | 0.187 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=33888 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=22858 | tool | 397.8 | 986.9 | 0.192 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 quant=UD-IQ4_XS rss_mib=33896 spec=4 spec_min_p=0.35 swap_growth_mib=180 vision=cpu vram_mib=22449 | code | 316.2 | 461.0 | 0.156 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 quant=UD-IQ4_XS rss_mib=33896 spec=4 spec_min_p=0.35 swap_growth_mib=180 vision=cpu vram_mib=22449 | prose | 205.4 | 366.3 | 0.169 | ✓ |
| strata 3f72fa282 | fast | ctx=32768 kv=int8 quant=UD-IQ4_XS rss_mib=33896 spec=4 spec_min_p=0.35 swap_growth_mib=180 vision=cpu vram_mib=22449 | tool | 490.3 | 949.7 | 0.198 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ3_XXS rss_mib=33785 spec=3 spec_min_p=0.35 swap_growth_mib=14 vision=cpu vram_mib=20787 | code | 254.4 | 491.9 | 0.142 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ3_XXS rss_mib=33785 spec=3 spec_min_p=0.35 swap_growth_mib=14 vision=cpu vram_mib=20787 | long100k | 250.6 | 4125.7 | 23.377 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ3_XXS rss_mib=33785 spec=3 spec_min_p=0.35 swap_growth_mib=14 vision=cpu vram_mib=20787 | long32k | 271.7 | 4395.5 | 7.031 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ3_XXS rss_mib=33785 spec=3 spec_min_p=0.35 swap_growth_mib=14 vision=cpu vram_mib=20787 | prose | 203.8 | 321.4 | 0.19 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ3_XXS rss_mib=33785 spec=3 spec_min_p=0.35 swap_growth_mib=14 vision=cpu vram_mib=20787 | tool | 367.7 | 970.3 | 0.195 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37066 spec=3 spec_min_p=0.35 swap_growth_mib=263 vision=cpu vram_mib=23597 | code | 261.1 | 487.1 | 0.148 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37066 spec=3 spec_min_p=0.35 swap_growth_mib=263 vision=cpu vram_mib=23597 | long100k | 260.0 | 4023.7 | 23.969 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37066 spec=3 spec_min_p=0.35 swap_growth_mib=263 vision=cpu vram_mib=23597 | long32k | 269.9 | 4275.7 | 7.228 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37066 spec=3 spec_min_p=0.35 swap_growth_mib=263 vision=cpu vram_mib=23597 | prose | 201.2 | 335.8 | 0.182 | ✓ |
| strata 3f72fa282 | long | ctx=131072 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37066 spec=3 spec_min_p=0.35 swap_growth_mib=263 vision=cpu vram_mib=23597 | tool | 374.5 | 950.3 | 0.199 | ✓ |
| strata 3f72fa282 | max | compare=strata ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=37992 peak_vram_mib=23597 quant=UD-IQ4_XS spec=3 spec_min_p=0.35 system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | code | 266.9 | 493.6 | 0.147 | ✓ |
| strata 3f72fa282 | max | compare=strata ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=37992 peak_vram_mib=23597 quant=UD-IQ4_XS spec=3 spec_min_p=0.35 system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | long100k | 249.3 | 4167.8 | 23.141 | ✓ |
| strata 3f72fa282 | max | compare=strata ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=37992 peak_vram_mib=23597 quant=UD-IQ4_XS spec=3 spec_min_p=0.35 system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | long32k | 281.5 | 4555.0 | 6.784 | ✓ |
| strata 3f72fa282 | max | compare=strata ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=37992 peak_vram_mib=23597 quant=UD-IQ4_XS spec=3 spec_min_p=0.35 system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | prose | 214.5 | 333.0 | 0.184 | ✓ |
| strata 3f72fa282 | max | compare=strata ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=37992 peak_vram_mib=23597 quant=UD-IQ4_XS spec=3 spec_min_p=0.35 system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | tool | 439.1 | 907.9 | 0.208 | ✓ |
| strata 3f72fa282 | max | ctx=196608 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37070 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=23596 | code | 275.5 | 486.2 | 0.147 | ✓ |
| strata 3f72fa282 | max | ctx=196608 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37070 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=23596 | long100k | 253.1 | 4069.4 | 23.699 | ✓ |
| strata 3f72fa282 | max | ctx=196608 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37070 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=23596 | long32k | 274.8 | 4394.1 | 7.033 | ✓ |
| strata 3f72fa282 | max | ctx=196608 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37070 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=23596 | prose | 203.9 | 328.7 | 0.185 | ✓ |
| strata 3f72fa282 | max | ctx=196608 kv=int8 proc_swap_mib=0 quant=UD-IQ4_XS rss_mib=37070 spec=3 spec_min_p=0.35 swap_growth_mib=0 vision=cpu vram_mib=23596 | tool | 428.7 | 934.0 | 0.202 | ✓ |

### Parallel scenarios

two_agents: two `code` requests start together. chat_behind_doc: a `long100k` request starts, a short `prose` request follows. Per request: TTFT / total time.

| engine | preset | config | scenario | wall s | requests | ok |
|---|---|---|---|---|---|---|
| llama.cpp f7c9e791e | max | compare=llama.cpp-max ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=25856 peak_vram_mib=23280 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | chat_behind_doc | 76.863 | long100k 69.107 / 75.76 s; prose 4.912 / 74.863 s | ✓ |
| llama.cpp f7c9e791e | max | compare=llama.cpp-max ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=25856 peak_vram_mib=23280 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | two_agents | 7.166 | code 1.005 / 7.166 s; code 1.079 / 7.116 s | ✓ |
| ollama 0.40.21 | ollama-1 | compare=ollama-1 ctx=196608 own_swap_mib=12 parallel=1 peak_rss_mib=21797 peak_vram_mib=23167 quant=UD-IQ4_XS system_swap_growth_mib=314 thinking_off={"reasoning_effort": "none"} | chat_behind_doc | 49.827 | long100k 35.448 / 44.441 s; prose 42.917 / 47.827 s | ✓ |
| ollama 0.40.21 | ollama-1 | compare=ollama-1 ctx=196608 own_swap_mib=12 parallel=1 peak_rss_mib=21797 peak_vram_mib=23167 quant=UD-IQ4_XS system_swap_growth_mib=314 thinking_off={"reasoning_effort": "none"} | two_agents | 10.49 | code 0.521 / 5.429 s; code 5.565 / 10.49 s | ✓ |
| ollama 0.40.21 | ollama-2 | compare=ollama-2 ctx=131072 own_swap_mib=0 parallel=2 peak_rss_mib=18176 peak_vram_mib=23192 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"reasoning_effort": "none"} | chat_behind_doc | 58.444 | long100k 46.0 / 58.444 s; prose 43.943 / 56.421 s | ✓ |
| ollama 0.40.21 | ollama-2 | compare=ollama-2 ctx=131072 own_swap_mib=0 parallel=2 peak_rss_mib=18176 peak_vram_mib=23192 quant=UD-IQ4_XS system_swap_growth_mib=0 thinking_off={"reasoning_effort": "none"} | two_agents | 7.851 | code 1.32 / 7.85 s; code 1.321 / 7.85 s | ✓ |
| strata 3f72fa282 | max | compare=strata ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=37992 peak_vram_mib=23597 quant=UD-IQ4_XS spec=3 spec_min_p=0.35 system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | chat_behind_doc | 28.489 | long100k 23.326 / 25.382 s; prose 23.786 / 26.489 s | ✓ |
| strata 3f72fa282 | max | compare=strata ctx=196608 own_swap_mib=0 parallel=1 peak_rss_mib=37992 peak_vram_mib=23597 quant=UD-IQ4_XS spec=3 spec_min_p=0.35 system_swap_growth_mib=0 thinking_off={"chat_template_kwargs": {"enable_thinking": false}} | two_agents | 4.745 | code 2.726 / 4.744 s; code 0.59 / 2.565 s | ✓ |
