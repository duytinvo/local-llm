# Benchmarks

Generated from `bench/results/results.jsonl` (latest result per machine/engine/preset/config/workload). Greedy, thinking off, 512 max tokens, median of 3 runs.

Mac full-workload rows were measured on the `long` preset; the router default is `max` (same speed, larger context).

| machine | engine | preset | config | workload | decode t/s | prefill t/s | TTFT s | ok |
|---|---|---|---|---|---|---|---|---|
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
