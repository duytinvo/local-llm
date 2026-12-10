#!/usr/bin/env python3
"""Tune each preset for decode speed and write the winners into config/presets.env.

For each preset and MTP depth in {0,1,2}: binary-search the smallest n-cpu-moe that
loads, benchmark code+prose, optionally try --moe-cache-mib, pick the fastest, verify
it with a near-full-context request, write it back.

Usage: tune.py [fast long max]     (stop the service first: systemctl --user stop llm)
"""
from __future__ import annotations

import argparse
import os
import re
import signal
import statistics
import subprocess
import sys
import time
import urllib.error
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import (BASE_URL, ROOT, filler_text, is_healthy, parse_env, post_json,  # noqa: E402
                    read_key, thinking_off_body, wait_ready)
from bench.harness import bench_endpoint  # noqa: E402
from bench.report import write_report  # noqa: E402

PRESETS_FILE = ROOT / "config" / "presets.env"
LOG_DIR = ROOT / "logs" / "tune"
SERVE = ROOT / "scripts" / "serve.sh"
LLAMA_SERVER = ROOT / "llama.cpp" / "build" / "bin" / "llama-server"
N_LAYERS = 40          # Qwen4-35B-A3B transformer layers
VERIFY_FRACTION = 0.85  # filler_text is approximate; stays safely under the context limit
MTP_DEPTHS = (0, 1, 2)
# Free VRAM a config must leave after a request. CUDA builds a graph per new request
# shape (tool calls, long prompts); a config that loaded with 186 MiB free crashed on
# the tool workload, while 888 MiB ran the full benchmark.
MIN_FREE_MIB = 768


# ---------- pure helpers (unit-tested) ----------

def find_min_fitting(fits: Callable[[int], bool], lo: int, hi: int) -> int | None:
    """Smallest n in [lo, hi] with fits(n); assumes fits is monotone increasing in n."""
    if not fits(hi):
        return None
    while lo < hi:
        mid = (lo + hi) // 2
        if fits(mid):
            hi = mid
        else:
            lo = mid + 1
    return hi


def update_env(text: str, key: str, value: str) -> str:
    pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
    if not pattern.search(text):
        raise KeyError(key)
    return pattern.sub(f"{key}={value}", text)


def score(records: list[dict]) -> float | None:
    vals = [r["decode_tps"] for r in records
            if r["workload"] in ("code", "prose") and r.get("ok") and r.get("decode_tps")]
    return round(statistics.mean(vals), 1) if len(vals) == 2 else None


def pick_best(cands: list[tuple[dict, float | None]]) -> dict | None:
    scored = [(cfg, s) for cfg, s in cands if s is not None]
    return max(scored, key=lambda x: x[1])[0] if scored else None


# ---------- live helpers ----------

def has_flag(flag: str) -> bool:
    out = subprocess.run([str(LLAMA_SERVER), "--help"], capture_output=True, text=True)
    return flag in out.stdout + out.stderr


def engine_version() -> str:
    return subprocess.run(["git", "-C", str(ROOT / "llama.cpp"), "rev-parse", "--short", "HEAD"],
                          capture_output=True, text=True).stdout.strip() or "unknown"


def gpu_free_mib() -> int:
    out = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits", "-i", "0"],
        text=True)
    return int(out.strip())


def cfg_tag(cfg: dict) -> str:
    return f"moe{cfg['n_cpu_moe']}-mtp{cfg['mtp_n']}-cache{cfg['moe_cache_mib']}"


class Server:
    """Context manager: serve.sh <preset> with config overrides; .ready tells if it loaded."""

    def __init__(self, preset: str, cfg: dict, suffix: str = ""):
        self.preset, self.cfg, self.suffix = preset, cfg, suffix

    def __enter__(self):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.log = open(LOG_DIR / f"{self.preset}-{cfg_tag(self.cfg)}{self.suffix}.log", "w")
        env = {**os.environ,
               "N_CPU_MOE_OVERRIDE": str(self.cfg["n_cpu_moe"]),
               "MTP_N_OVERRIDE": str(self.cfg["mtp_n"]),
               "MOE_CACHE_MIB_OVERRIDE": str(self.cfg["moe_cache_mib"])}
        self.proc = subprocess.Popen([str(SERVE), self.preset], env=env, stdout=self.log,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        self.ready = wait_ready(timeout=300, alive=lambda: self.proc.poll() is None)
        return self

    def __exit__(self, *exc):
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
            self.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait()
        except ProcessLookupError:
            pass
        self.log.close()
        for _ in range(30):  # port must be free before the next attempt
            if not is_healthy():
                break
            time.sleep(1)
        return False


def request_ok(approx_tokens: int, max_tokens: int = 16) -> bool:
    body = {"messages": [{"role": "user", "content": filler_text(approx_tokens) + "\nReply OK."}],
            "max_tokens": max_tokens, **thinking_off_body()}
    try:
        return bool(post_json("/v1/chat/completions", body, timeout=1800).get("choices"))
    except (urllib.error.URLError, OSError, ValueError):
        return False


def fits(preset: str, cfg: dict) -> bool:
    """Loads, answers a request, and still leaves MIN_FREE_MIB of VRAM."""
    free = None
    with Server(preset, cfg) as s:
        ok = s.ready and request_ok(2000)
        if ok:
            free = gpu_free_mib()
            ok = free >= MIN_FREE_MIB
    note = "" if free is None else f" (free VRAM {free} MiB)"
    print(f"    fit {cfg_tag(cfg)}: {'yes' if ok else 'no'}{note}", flush=True)
    return ok


def evaluate(preset: str, cfg: dict, version: str) -> tuple[float | None, int]:
    with Server(preset, cfg, "-bench") as s:
        if not s.ready:
            return None, 0
        free = gpu_free_mib()
        print(f"    bench {cfg_tag(cfg)} (free VRAM {free} MiB)", flush=True)
        recs = bench_endpoint(f"{BASE_URL}/v1", read_key(), "llama.cpp", version, preset,
                              cfg, ["code", "prose"], runs=3, extra_body=thinking_off_body())
        after = gpu_free_mib()
    if after < MIN_FREE_MIB:  # buffers grew during the bench (e.g. a moe-cache candidate)
        print(f"    free VRAM after bench {after} MiB < {MIN_FREE_MIB}: rejected", flush=True)
        return None, free
    return score(recs), free


def verify(preset: str, cfg: dict, ctx: int) -> bool:
    free = None
    with Server(preset, cfg, "-verify") as s:
        ok = s.ready and request_ok(int(ctx * VERIFY_FRACTION))
        if ok:  # headroom is smallest after the longest prompt
            free = gpu_free_mib()
            ok = free >= MIN_FREE_MIB
    note = "" if free is None else f" (free VRAM {free} MiB)"
    print(f"    verify {cfg_tag(cfg)} at ~{int(ctx * VERIFY_FRACTION)} tokens: {ok}{note}",
          flush=True)
    return ok


def tune_preset(preset: str, ctx: int, version: str, moe_cache: bool) -> dict | None:
    cands: list[tuple[dict, float | None]] = []
    lo = 0
    for mtp in MTP_DEPTHS:
        memo: dict[int, bool] = {}

        def f(n: int, mtp: int = mtp, memo: dict = memo) -> bool:
            if n not in memo:
                memo[n] = fits(preset, {"n_cpu_moe": n, "mtp_n": mtp, "moe_cache_mib": 0})
            return memo[n]

        n = find_min_fitting(f, lo, N_LAYERS)
        if n is None:
            print(f"  mtp={mtp}: does not fit", flush=True)
            continue
        lo = n  # deeper MTP never needs fewer CPU layers
        cfg = {"n_cpu_moe": n, "mtp_n": mtp, "moe_cache_mib": 0}
        s, free = evaluate(preset, cfg, version)
        print(f"  mtp={mtp} n_cpu_moe={n}: score={s}", flush=True)
        cands.append((cfg, s))
        cache_mib = free - MIN_FREE_MIB - 512  # leave the headroom fits() demanded, and some
        if moe_cache and n > 0 and cache_mib >= 1024:
            cfg2 = {**cfg, "moe_cache_mib": cache_mib}
            s2, _ = evaluate(preset, cfg2, version)
            print(f"  + moe_cache_mib={cfg2['moe_cache_mib']}: score={s2}", flush=True)
            cands.append((cfg2, s2))

    best = pick_best(cands)
    if best is None:
        return None
    for _ in range(3):
        if verify(preset, best, ctx):
            return best
        if best["n_cpu_moe"] >= N_LAYERS:
            break
        best = {**best, "n_cpu_moe": best["n_cpu_moe"] + 1}
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("presets", nargs="*", default=["fast", "long", "max"],
                    help="any of fast, long, max (default: all)")
    args = ap.parse_args(argv)
    unknown = [p for p in args.presets if p not in ("fast", "long", "max")]
    if unknown:  # (not argparse choices: those reject a list default)
        ap.error(f"unknown preset(s): {', '.join(unknown)}")

    if is_healthy():
        print("A server is already on the port. Stop it first: systemctl --user stop llm",
              file=sys.stderr)
        return 2

    text = PRESETS_FILE.read_text()
    env = parse_env(text)
    version = engine_version()
    moe_cache = has_flag("--moe-cache-mib")
    print(f"llama.cpp {version}; --moe-cache-mib {'available' if moe_cache else 'absent'}")

    failed = []
    for preset in args.presets:
        P = preset.upper()
        print(f"== {preset} (ctx {env[f'{P}_CTX']})", flush=True)
        best = tune_preset(preset, int(env[f"{P}_CTX"]), version, moe_cache)
        if best is None:
            print(f"  {preset}: no working configuration", flush=True)
            failed.append(preset)
            continue
        print(f"  {preset}: chose {best}", flush=True)
        text = update_env(text, f"{P}_N_CPU_MOE", str(best["n_cpu_moe"]))
        text = update_env(text, f"{P}_MTP_N", str(best["mtp_n"]))
        text = update_env(text, f"{P}_MOE_CACHE_MIB", str(best["moe_cache_mib"]))
        PRESETS_FILE.write_text(text)  # persist after each preset

    print(write_report())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
