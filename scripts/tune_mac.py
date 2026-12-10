#!/usr/bin/env python3
"""Tune the Mac presets: quant x MTP depth x engram placement, then check each preset's context.

Phase 1: for every candidate, load it on the `long` preset, benchmark code+prose, score decode speed.
Phase 2: load the winner at fast/long/max, record load time and memory, and verify a request of
         ~85% of the context fits. Winner keys are written to config/presets.mac.env.
Phase 3: run the full workload set on the default preset and regenerate the benchmark report.

Usage: tune_mac.py [--quick]   (stop the router first; nothing else may use LOCAL_PORT)

--quick  only MTP depths {0, 2} with engram on the GPU (4 candidates) and skip the final
         full-workload run.
"""
from __future__ import annotations

import argparse
import dataclasses
import itertools
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import (ROOT, filler_text, is_healthy, read_key,  # noqa: E402
                    thinking_off_body, wait_ready)
from tune import engine_version, pick_best, score, update_env  # noqa: E402
from gpu_limit import current_limit_mb, target_mb  # noqa: E402
from bench.harness import bench_endpoint  # noqa: E402
from bench.report import write_report  # noqa: E402
from router.config import load_config  # noqa: E402
from router.presets import MacPreset, build_args, load_preset  # noqa: E402

QUANTS = ("UD-Q4_K_XL", "UD-IQ4_XS")
MTP_DEPTHS = (0, 1, 2)
ENGRAMS = ("gpu", "cpu")
MODELS_DIR = ROOT / "models" / "qwen4-35b-a3b"
LOG_DIR = ROOT / "logs" / "tune-mac"
VERIFY_FRACTION = 0.85
FINAL_WORKLOADS = ["code", "prose", "tool", "long32k", "long100k"]


# ---------- pure helpers (unit-tested) ----------

def model_path(quant: str, models_dir: Path = MODELS_DIR) -> Path:
    found = sorted((Path(models_dir) / quant).glob("*-00001-of-*.gguf"))
    if not found:
        raise FileNotFoundError(f"no *-00001-of-*.gguf under {Path(models_dir) / quant}")
    return found[0]


def candidates(quick: bool = False) -> list[dict]:
    depths = (0, 2) if quick else MTP_DEPTHS
    engrams = ("gpu",) if quick else ENGRAMS
    return [{"quant": q, "mtp_n": m, "engram": e}
            for q, m, e in itertools.product(QUANTS, depths, engrams)]


def apply(base: MacPreset, cand: dict, model: Path | None = None) -> MacPreset:
    return dataclasses.replace(base, mtp_n=cand["mtp_n"], engram=cand["engram"],
                               model=model if model is not None else model_path(cand["quant"]))


def preset_updates(cand: dict, quant_model_rel: str) -> dict[str, str]:
    n = str(cand["mtp_n"])
    return {"MODEL": quant_model_rel, "ENGRAM": cand["engram"],
            "FAST_MTP_N": n, "LONG_MTP_N": n, "MAX_MTP_N": n}


def rss_mib(pid: int) -> int:
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True)
    try:
        return int(out.stdout.strip()) // 1024
    except ValueError:
        return 0


# ---------- live helpers ----------

class Server:
    """llama-server for one preset; .ready, .load_s and .rss_mib are set on entry."""

    def __init__(self, cfg, preset: MacPreset, tag: str):
        self.cfg, self.preset, self.tag = cfg, preset, tag
        self.base_url = f"http://127.0.0.1:{cfg.local_port}"
        self.ready, self.load_s, self.rss_mib, self.proc = False, 0.0, 0, None

    def __enter__(self):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.log = open(LOG_DIR / f"{self.tag}.log", "w")
        args = build_args(self.preset, self.cfg.local_port, self.cfg.key_file)
        t0 = time.monotonic()
        try:
            self.proc = subprocess.Popen([str(self.cfg.llama_server), *args], stdout=self.log,
                                         stderr=subprocess.STDOUT, start_new_session=True)
        except BaseException:
            self.log.close()
            raise
        try:
            self.ready = wait_ready(self.base_url, timeout=600,
                                    alive=lambda: self.proc.poll() is None)
            self.load_s = round(time.monotonic() - t0, 1)
            if self.ready:
                self.rss_mib = rss_mib(self.proc.pid)
        except BaseException:
            self.__exit__(None, None, None)  # __exit__ is not called when __enter__ raises
            raise
        return self

    def __exit__(self, *exc):
        if self.proc is not None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.proc.wait()
            except ProcessLookupError:
                pass
        self.log.close()
        for _ in range(30):  # port must be free before the next candidate
            if not is_healthy(self.base_url):
                break
            time.sleep(1)
        return False


def request_fits(base_url: str, ctx: int, key_file: Path) -> bool:
    body = {"messages": [{"role": "user", "content": filler_text(int(ctx * VERIFY_FRACTION)) + "\nReply OK."}],
            "max_tokens": 16, **thinking_off_body()}
    try:
        req = urllib.request.Request(
            f"{base_url}/v1/chat/completions", data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {read_key(key_file)}"})
        with urllib.request.urlopen(req, timeout=1800) as r:
            return bool(json.load(r).get("choices"))
    except Exception:
        return False


def cand_tag(c: dict) -> str:
    return f"{c['quant']}-mtp{c['mtp_n']}-{c['engram']}"


def tune_candidate(cfg, base: MacPreset, cand: dict, version: str) -> dict:
    """Benchmark one candidate on the long preset; score None if it fails to load."""
    row = {**cand, "score": None, "load_s": 0.0, "rss_mib": 0}
    try:
        preset = apply(base, cand)
    except FileNotFoundError as e:
        print(f"  {cand_tag(cand)}: skipped ({e})", flush=True)
        return row
    with Server(cfg, preset, cand_tag(cand)) as s:
        row["load_s"] = s.load_s
        if not s.ready:
            print(f"  {cand_tag(cand)}: failed to load", flush=True)
            return row
        row["rss_mib"] = s.rss_mib
        try:
            recs = bench_endpoint(f"{s.base_url}/v1", read_key(cfg.key_file), "llama.cpp-metal",
                                  version, "long",
                                  {**cand, "gpu_limit_mb": current_limit_mb(),
                                   "load_s": s.load_s, "rss_mib": s.rss_mib},
                                  ["code", "prose"], runs=3, extra_body=thinking_off_body())
            row["score"] = score(recs)
        except Exception as e:
            print(f"  {cand_tag(cand)}: bench failed ({type(e).__name__}: {e})", flush=True)
    print(f"  {cand_tag(cand)}: score={row['score']} load={row['load_s']}s rss={row['rss_mib']}MiB",
          flush=True)
    return row


def verify_presets(cfg, winner: dict, version: str) -> list[dict]:
    rows = []
    for name in ("fast", "long", "max"):
        row = {"preset": name, "ctx": "?", "fits": "no", "load_s": 0.0, "rss_mib": 0}
        try:
            p = apply(load_preset(cfg.presets_file, name), winner)
            row["ctx"] = p.ctx
            with Server(cfg, p, f"verify-{name}") as s:
                fits = s.ready and request_fits(s.base_url, p.ctx, cfg.key_file)
                row.update(fits="yes" if fits else "no", load_s=s.load_s, rss_mib=s.rss_mib)
        except Exception as e:
            row["fits"] = f"does not fit (error: {type(e).__name__}: {e})"
        rows.append(row)
    return rows


def print_table(rows: list[dict], cols: list[str]) -> None:
    widths = [max(len(c), *(len(str(r[c])) for r in rows)) if rows else len(c) for c in cols]
    print("  ".join(c.ljust(w) for c, w in zip(cols, widths)))
    for r in rows:
        print("  ".join(str(r[c]).ljust(w) for c, w in zip(cols, widths)))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Tune Mac presets: quant x MTP depth x engram placement.",
        epilog="--quick: only MTP depths {0,2}, engram gpu (4 candidates); skips the final "
               "full-workload run.")
    ap.add_argument("--quick", action="store_true",
                    help="MTP depths {0,2} and engram gpu only; skip the final full-workload run")
    args = ap.parse_args(argv)

    cfg = load_config()
    base_url = f"http://127.0.0.1:{cfg.local_port}"
    if not thinking_off_body():
        print("thinking_off_body() is empty: run scripts/detect_thinking.py first.", file=sys.stderr)
        return 2
    if is_healthy(base_url):
        print(f"Something is already serving on {base_url}. Stop the router first.", file=sys.stderr)
        return 2
    if current_limit_mb() < target_mb():
        print(f"warning: GPU wired limit {current_limit_mb()} MB is below target {target_mb()} MB; "
              "large contexts may not fit (see scripts/gpu_limit.py).", file=sys.stderr)

    version = engine_version()
    base = load_preset(cfg.presets_file, "long")
    print(f"llama.cpp {version}", flush=True)

    rows = [tune_candidate(cfg, base, c, version) for c in candidates(args.quick)]
    best = pick_best([({k: r[k] for k in ("quant", "mtp_n", "engram")}, r["score"]) for r in rows])
    ranked = sorted(rows, key=lambda r: (r["score"] is None, -(r["score"] or 0)))
    print("\nCandidates")
    print_table(ranked, ["quant", "mtp_n", "engram", "score", "load_s", "rss_mib"])
    if best is None:
        print("No candidate produced a score.", file=sys.stderr)
        return 1
    print(f"\nWinner: {best}", flush=True)

    rel = os.path.relpath(model_path(best["quant"]), ROOT)
    text = Path(cfg.presets_file).read_text()
    for k, v in preset_updates(best, rel).items():
        text = update_env(text, k, v)
    Path(cfg.presets_file).write_text(text)
    print(f"Wrote winner to {cfg.presets_file}", flush=True)

    table = verify_presets(cfg, best, version)
    print("\nPresets")
    print_table(table, ["preset", "ctx", "fits", "load_s", "rss_mib"])

    if args.quick:
        return 0
    final = load_preset(cfg.presets_file, cfg.local_preset)
    with Server(cfg, final, f"final-{cfg.local_preset}") as s:
        if not s.ready:
            print("Final run: server failed to load.", file=sys.stderr)
            return 1
        bench_endpoint(f"{s.base_url}/v1", read_key(cfg.key_file), "llama.cpp-metal", version,
                       cfg.local_preset, {**best, "gpu_limit_mb": current_limit_mb(),
                                          "load_s": s.load_s, "rss_mib": s.rss_mib},
                       FINAL_WORKLOADS, runs=3, extra_body=thinking_off_body())
    print(write_report())
    return 0


if __name__ == "__main__":
    sys.exit(main())
