# Benchmarks

Generated from `bench/results/results.jsonl` (latest result per machine/engine/preset/config/workload). Greedy, thinking off, 512 max tokens, median of 3 runs.

Mac full-workload rows were measured on the `long` preset; the router default is `max` (same speed, larger context).

| machine | engine | preset | config | workload | decode t/s | prefill t/s | TTFT s | ok |
|---|---|---|---|---|---|---|---|---|
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | code | 101.6 | 532.1 | 0.133 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | long100k | 85.7 | 1216.9 | 79.256 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | long32k | 99.9 | 1428.0 | 21.639 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | prose | 87.0 | 475.1 | 0.13 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | ctx=131072 engram=gpu host=M5 Max 64GB kv=q8_0 model=UD-Q4_K_XL mtp_n=1 run=strata-comparison | tool | 149.6 | 1056.0 | 0.178 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=0 quant=UD-IQ4_XS rss_mib=22113 | code | 81.1 | 545.6 | 0.13 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=0 quant=UD-IQ4_XS rss_mib=22113 | prose | 81.0 | 470.2 | 0.128 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=1 quant=UD-IQ4_XS rss_mib=23057 | code | 97.0 | 515.9 | 0.138 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=1 quant=UD-IQ4_XS rss_mib=23057 | prose | 83.3 | 453.8 | 0.139 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=2 quant=UD-IQ4_XS rss_mib=23063 | code | 112.5 | 506.3 | 0.14 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=3.0 mtp_n=2 quant=UD-IQ4_XS rss_mib=23063 | prose | 81.3 | 452.2 | 0.139 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=5.0 mtp_n=2 quant=UD-Q4_K_XL rss_mib=26633 | code | 112.4 | 479.0 | 0.15 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=5.0 mtp_n=2 quant=UD-Q4_K_XL rss_mib=26633 | prose | 80.2 | 417.8 | 0.148 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=5.1 mtp_n=1 quant=UD-Q4_K_XL rss_mib=26935 | code | 106.5 | 577.8 | 0.121 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=5.1 mtp_n=1 quant=UD-Q4_K_XL rss_mib=26935 | prose | 87.2 | 452.1 | 0.135 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=6.1 mtp_n=0 quant=UD-Q4_K_XL rss_mib=25668 | code | 88.2 | 589.5 | 0.124 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=cpu gpu_limit_mb=57344 load_s=6.1 mtp_n=0 quant=UD-Q4_K_XL rss_mib=25668 | prose | 87.6 | 513.9 | 0.119 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-IQ4_XS rss_mib=23049 | code | 98.8 | 498.6 | 0.142 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-IQ4_XS rss_mib=23049 | prose | 84.5 | 449.7 | 0.136 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | code | 90.5 | 460.8 | 0.156 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | long100k | 84.4 | 1169.2 | 82.486 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | long32k | 113.7 | 1581.6 | 19.539 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | prose | 78.4 | 418.1 | 0.151 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=27062 | tool | 138.5 | 917.9 | 0.207 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=2 quant=UD-IQ4_XS rss_mib=23044 | code | 110.8 | 501.1 | 0.143 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=2.0 mtp_n=2 quant=UD-IQ4_XS rss_mib=23044 | prose | 79.4 | 423.5 | 0.143 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=3.0 mtp_n=2 quant=UD-Q4_K_XL rss_mib=26963 | code | 109.3 | 503.9 | 0.144 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=3.0 mtp_n=2 quant=UD-Q4_K_XL rss_mib=26963 | prose | 81.0 | 440.5 | 0.142 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=4.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=26924 | code | 112.9 | 584.2 | 0.121 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=4.0 mtp_n=1 quant=UD-Q4_K_XL rss_mib=26924 | prose | 84.9 | 480.9 | 0.128 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=6.0 mtp_n=0 quant=UD-IQ4_XS rss_mib=22375 | code | 86.9 | 629.4 | 0.114 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=6.0 mtp_n=0 quant=UD-IQ4_XS rss_mib=22375 | prose | 81.9 | 488.4 | 0.127 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=7.0 mtp_n=0 quant=UD-Q4_K_XL rss_mib=26425 | code | 88.6 | 577.0 | 0.125 | ✓ |
| MacBook-Pro.local | llama.cpp-metal f7c9e791e | long | engram=gpu gpu_limit_mb=57344 load_s=7.0 mtp_n=0 quant=UD-Q4_K_XL rss_mib=26425 | prose | 87.7 | 514.1 | 0.12 | ✓ |
| MacBook-Pro.local | strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | code | 110.8 | 531.9 | 0.135 | ✓ |
| MacBook-Pro.local | strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | long100k | 120.4 | 3218.9 | 29.962 | ✓ |
| MacBook-Pro.local | strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | long32k | 127.9 | 3365.3 | 9.183 | ✓ |
| MacBook-Pro.local | strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | prose | 107.9 | 272.9 | 0.227 | ✓ |
| MacBook-Pro.local | strata-metal 0.1.77 | long | ctx=131072 effort=off host=M5 Max 64GB kv=int8 model=UD-Q4_K_XL mtp=on (--spec 2) vision=off | tool | 179.1 | 969.8 | 0.193 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | FAST_CTX=32768 FAST_KV=q8_0 FAST_MOE_CACHE_MIB=0 FAST_MTP_N=2 FAST_N_CPU_MOE=0 | code | 193.2 | 590.1 | 0.124 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | FAST_CTX=32768 FAST_KV=q8_0 FAST_MOE_CACHE_MIB=0 FAST_MTP_N=2 FAST_N_CPU_MOE=0 | long32k | 182.5 | 2893.6 | 10.68 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | FAST_CTX=32768 FAST_KV=q8_0 FAST_MOE_CACHE_MIB=0 FAST_MTP_N=2 FAST_N_CPU_MOE=0 | prose | 143.0 | 519.0 | 0.12 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | FAST_CTX=32768 FAST_KV=q8_0 FAST_MOE_CACHE_MIB=0 FAST_MTP_N=2 FAST_N_CPU_MOE=0 | tool | 301.2 | 1462.6 | 0.129 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=0 n_cpu_moe=0 | code | 122.6 | 607.5 | 0.115 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=0 n_cpu_moe=0 | prose | 121.5 | 573.0 | 0.109 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=1 n_cpu_moe=0 | code | 167.8 | 583.4 | 0.123 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=1 n_cpu_moe=0 | prose | 144.9 | 524.5 | 0.12 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=2 n_cpu_moe=0 | code | 192.0 | 580.6 | 0.122 | ✓ |
| aiml | llama.cpp f7c9e791e | fast | moe_cache_mib=0 mtp_n=2 n_cpu_moe=0 | prose | 140.6 | 531.2 | 0.119 | ✓ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | code | 164.2 | 381.2 | 0.187 | ✓ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | long100k | — | — | — | ✗ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | long32k | — | — | — | ✗ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | prose | 112.3 | 340.0 | 0.182 | ✓ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=4 | tool | — | — | — | ✗ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | code | 141.2 | 314.9 | 0.227 | ✓ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | long100k | 132.4 | 1747.4 | 55.195 | ✓ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | long32k | 143.3 | 1768.1 | 17.477 | ✓ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | prose | 101.5 | 279.0 | 0.224 | ✓ |
| aiml | llama.cpp f7c9e791e | long | LONG_CTX=131072 LONG_KV=q8_0 LONG_MOE_CACHE_MIB=0 LONG_MTP_N=2 LONG_N_CPU_MOE=7 | tool | 228.8 | 1071.3 | 0.175 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=0 n_cpu_moe=1 | code | 116.2 | 518.9 | 0.136 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=0 n_cpu_moe=1 | prose | 114.4 | 480.6 | 0.131 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=0 n_cpu_moe=3 | code | 107.4 | 427.7 | 0.165 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=0 n_cpu_moe=3 | prose | 106.7 | 393.8 | 0.16 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=1 n_cpu_moe=4 | code | — | — | — | ✗ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=1 n_cpu_moe=4 | prose | — | — | — | ✗ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=1 n_cpu_moe=7 | code | 125.8 | 323.7 | 0.226 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=1 n_cpu_moe=7 | prose | 109.6 | 272.5 | 0.221 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=2 n_cpu_moe=4 | code | 160.4 | 380.2 | 0.187 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=2 n_cpu_moe=4 | prose | 120.3 | 335.6 | 0.183 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=2 n_cpu_moe=7 | code | 138.5 | 314.2 | 0.225 | ✓ |
| aiml | llama.cpp f7c9e791e | long | moe_cache_mib=0 mtp_n=2 n_cpu_moe=7 | prose | 106.3 | 276.6 | 0.224 | ✓ |
| aiml | llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | code | 123.2 | 256.2 | 0.283 | ✓ |
| aiml | llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | long100k | 120.1 | 1486.0 | 64.902 | ✓ |
| aiml | llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | long32k | 127.1 | 1500.4 | 20.596 | ✓ |
| aiml | llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | prose | 91.7 | 225.4 | 0.274 | ✓ |
| aiml | llama.cpp f7c9e791e | max | MAX_CTX=196608 MAX_KV=q8_0 MAX_MOE_CACHE_MIB=0 MAX_MTP_N=2 MAX_N_CPU_MOE=11 | tool | 197.8 | 907.5 | 0.207 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=0 n_cpu_moe=4 | code | 104.5 | 398.2 | 0.18 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=0 n_cpu_moe=4 | prose | 104.1 | 355.1 | 0.172 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=0 n_cpu_moe=6 | code | 98.0 | 347.8 | 0.208 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=0 n_cpu_moe=6 | prose | 97.0 | 305.8 | 0.203 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=1 n_cpu_moe=11 | code | 112.2 | 260.9 | 0.28 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=1 n_cpu_moe=11 | prose | 96.5 | 227.0 | 0.273 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=1 n_cpu_moe=9 | code | 118.1 | 285.2 | 0.252 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=1 n_cpu_moe=9 | prose | 101.4 | 251.4 | 0.249 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=2 n_cpu_moe=11 | code | 129.5 | 257.5 | 0.28 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=2 n_cpu_moe=11 | prose | 94.4 | 227.0 | 0.273 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=2 n_cpu_moe=9 | code | 138.6 | 282.6 | 0.251 | ✓ |
| aiml | llama.cpp f7c9e791e | max | moe_cache_mib=0 mtp_n=2 n_cpu_moe=9 | prose | 100.1 | 249.7 | 0.247 | ✓ |
