#!/usr/bin/env python3
"""Strata evaluation (sub-project 1c). Run by scripts/strata_eval.sh, not by hand.

  --phase baseline  llm.service still up: llama.cpp quality baseline on 127.0.0.1:8080 (and the
                    `fast` bench with --rebaseline); warns if llama.cpp/ moved since the baseline.
  --phase strata    llm.service stopped (strata_eval.sh restores it): S1 sweep, runs S1-S4 on
                    127.0.0.1:8081 under a RAM/VRAM/swap monitor, then bench/results/strata-summary.md,
                    the quality comparison and docs/benchmarks.md.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from bench.harness import RESULTS, append_record, bench_endpoint, make_record  # noqa: E402
from bench.report import load_records, write_report  # noqa: E402
from common import (BASE_URL, parse_env, read_key, thinking_off_body,  # noqa: E402
                    wait_ready)

STRATA_PORT = 8081
STRATA_URL = f"http://127.0.0.1:{STRATA_PORT}"
SERVE_STRATA = ROOT / "scripts" / "serve_strata.sh"
SERVE_LLAMA = ROOT / "scripts" / "serve.sh"
STRATA_ENV = ROOT / "config" / "strata.env"
PRESETS_ENV = ROOT / "config" / "presets.env"
STRATA_CLIENT_ENV = ROOT / "config" / "client.strata.env"
QUALITY_DIR = ROOT / "bench" / "results" / "quality"
SUMMARY = ROOT / "bench" / "results" / "strata-summary.md"
LLAMA_QUALITY_LABEL = "llama.cpp-UD-IQ4_XS"

# Run: (quant, context, preset label, workloads). Presets line up with llama.cpp's rows.
_SHORT = ["code", "prose", "tool"]
_LONG = _SHORT + ["long32k", "long100k"]
RUNS = {
    "S1": ("UD-IQ4_XS", 32768, "fast", _SHORT),
    "S2": ("UD-IQ4_XS", 131072, "long", _LONG),
    "S3": ("UD-IQ3_XXS", 32768, "fast", _SHORT),
    "S4": ("UD-IQ3_XXS", 131072, "long", _LONG),
}
FULL_CTX = 131072
CTX_STEP_DOWN = [98304, 65536]  # when 128K does not start
SWEEP = [(spec, p) for spec in (2, 3, 4) for p in (0.25, 0.35)]  # S1 only
DEFAULT_SPEC = (4, 0.35)  # Strata issue #7832; used when there is no sweep result

SWAP_LIMIT_MIB = 2048
SWAP_ERROR = f"swap growth > {SWAP_LIMIT_MIB} MiB"
PROC_SWAP_LIMIT_MIB = 64  # criterion 4: the server tree's own swap (VmSwap) may not exceed this
GPU_IDLE_MIB = 4096   # desktop ~1.2 GB; any loaded model is ~19 GB+
READY_TIMEOUT_S = 960  # serve_strata.sh itself gives up after 900 s
STOP_TERM_WAIT_S = 60
PORT_CLOSE_TIMEOUT_S = 60
GPU_IDLE_TIMEOUT_S = 60

BASELINE_REQUIRED = ["fast/code", "fast/prose", "long/long100k"]
DECODE_GAIN = 1.10  # criterion 1
LONG_TOLERANCE = 0.10  # criterion 3
_EPS = 1e-9


def log(msg: str) -> None:
    print(f"[strata_eval] {msg}", flush=True)


# --- memory guard -----------------------------------------------------------------------------

def swap_exceeded(start_mib: int, now_mib: int, limit_mib: int = SWAP_LIMIT_MIB) -> bool:
    return now_mib - start_mib > limit_mib


def tree_pids(root: int, ppids: dict[int, int]) -> set[int]:
    """root and all its descendants, given pid -> parent pid."""
    children: dict[int, list[int]] = {}
    for pid, ppid in ppids.items():
        children.setdefault(ppid, []).append(pid)
    out, todo = set(), [root]
    while todo:
        pid = todo.pop()
        if pid not in out:
            out.add(pid)
            todo.extend(children.get(pid, []))
    return out


def _proc_ppids() -> dict[int, int]:
    ppids = {}
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                stat = (d / "stat").read_text()
                ppids[int(d.name)] = int(stat[stat.rindex(")") + 2:].split()[1])
            except (OSError, ValueError, IndexError):
                pass
    return ppids


def _tree_status_mib(root: int, field: str) -> int:
    """Sum of a /proc/<pid>/status kB field (VmRSS, VmSwap) over root's process tree, in MiB."""
    total_kb = 0
    for pid in tree_pids(root, _proc_ppids()):
        try:
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith(field + ":"):
                    total_kb += int(line.split()[1])
        except (OSError, ValueError):
            pass
    return total_kb // 1024


def tree_rss_mib(root: int) -> int:
    return _tree_status_mib(root, "VmRSS")


def tree_swap_mib(root: int) -> int:
    return _tree_status_mib(root, "VmSwap")


def swap_used_mib() -> int:
    info = parse_meminfo(Path("/proc/meminfo").read_text())
    return (info["SwapTotal"] - info["SwapFree"]) // 1024


def parse_meminfo(text: str) -> dict[str, int]:
    out = {}
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        if rest.split():
            out[name] = int(rest.split()[0])
    return out


def vram_used_mib() -> int | None:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits", "-i", "0"],
            capture_output=True, text=True, timeout=10, check=True).stdout
        return int(out.strip().splitlines()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


class MemMonitor:
    """Samples the server's process-tree RSS and swap (VmSwap), GPU used memory and system-wide
    swap growth every `interval` s.

    If swap grows by more than `limit_mib` it calls `on_exceed` once (default: SIGKILL the
    server's process group) and sets `.exceeded`.
    """

    def __init__(self, root_pid: int, interval: float = 2.0, limit_mib: int = SWAP_LIMIT_MIB,
                 on_exceed: Callable[[], None] | None = None,
                 read_swap: Callable[[], int] = swap_used_mib,
                 read_vram: Callable[[], int | None] = vram_used_mib,
                 read_rss: Callable[[int], int] = tree_rss_mib,
                 read_proc_swap: Callable[[int], int] = tree_swap_mib):
        self.root_pid = root_pid
        self.interval = interval
        self.limit_mib = limit_mib
        self.on_exceed = on_exceed or self._kill_group
        self._read_swap, self._read_vram, self._read_rss = read_swap, read_vram, read_rss
        self._read_proc_swap = read_proc_swap
        self._proc_swap: list[int] = []
        self.exceeded = False
        self._rss: list[int] = []
        self._vram: list[int] = []
        self._growth: list[int] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _kill_group(self) -> None:
        try:
            os.killpg(self.root_pid, signal.SIGKILL)
        except OSError:
            pass

    def sample(self) -> None:
        self._rss.append(self._read_rss(self.root_pid))
        self._proc_swap.append(self._read_proc_swap(self.root_pid))
        vram = self._read_vram()
        if vram is not None:
            self._vram.append(vram)
        now = self._read_swap()
        self._growth.append(now - self._swap_start)
        if not self.exceeded and swap_exceeded(self._swap_start, now, self.limit_mib):
            self.exceeded = True
            log(f"{SWAP_ERROR}: killing the server")
            self.on_exceed()

    def _loop(self) -> None:
        while not self._stop.is_set() and not self.exceeded:
            self.sample()
            self._stop.wait(self.interval)

    def __enter__(self) -> "MemMonitor":
        self._swap_start = self._read_swap()
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join(timeout=30)

    def peak(self) -> dict:
        return {"rss_mib": max(self._rss, default=None),
                "vram_mib": max(self._vram, default=None),
                "swap_growth_mib": max(self._growth, default=None),
                "proc_swap_mib": max(self._proc_swap, default=None)}


# --- servers ----------------------------------------------------------------------------------

def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def wait_until(cond: Callable[[], bool], timeout: float, what: str) -> bool:
    deadline = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > deadline:
            log(f"warning: timed out after {timeout:.0f} s waiting for {what}")
            return False
        time.sleep(1)
    return True


def wait_server_gone(port: int) -> None:
    """Before a start and before the Strata phase returns: port closed, GPU back near idle."""
    wait_until(lambda: not port_open(port), PORT_CLOSE_TIMEOUT_S, f"127.0.0.1:{port} to close")
    wait_until(lambda: (vram_used_mib() or 0) <= GPU_IDLE_MIB, GPU_IDLE_TIMEOUT_S,
               f"GPU memory to drop below {GPU_IDLE_MIB} MiB")


class Server:
    """A serve script in its own process group; its PID goes to $STRATA_EVAL_PIDFILE so that
    strata_eval.sh can stop it if this process dies."""

    def __init__(self, argv: list[str], port: int):
        self.argv, self.port = argv, port
        self.proc: subprocess.Popen | None = None
        self.pidfile = os.environ.get("STRATA_EVAL_PIDFILE")

    def start(self) -> None:
        wait_server_gone(self.port)
        log("start: " + " ".join(self.argv[1:] if len(self.argv) > 1 else self.argv))
        self.proc = subprocess.Popen(self.argv, cwd=ROOT, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, start_new_session=True)
        if self.pidfile:
            Path(self.pidfile).write_text(f"{self.proc.pid}\n")

    @property
    def pid(self) -> int:
        assert self.proc is not None, "server not started"
        return self.proc.pid

    def exit_code(self) -> int | None:
        return None if self.proc is None else self.proc.poll()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def stop(self) -> None:
        """TERM to the serve script only (it stops the server cleanly; a group TERM would turn
        that into a hard kill), up to 60 s, then SIGKILL the whole group."""
        if self.proc is None:
            return
        if self.proc.poll() is None:
            try:
                self.proc.send_signal(signal.SIGTERM)
                self.proc.wait(timeout=STOP_TERM_WAIT_S)
            except subprocess.TimeoutExpired:
                log("server did not stop within 60 s: SIGKILL to its process group")
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)  # stragglers, if any
        except OSError:
            pass
        self.proc.wait()
        if self.pidfile:
            Path(self.pidfile).write_text("")
        wait_server_gone(self.port)


# --- selection and criteria -------------------------------------------------------------------

def strata_config(quant: str, ctx: int, spec: int, spec_min_p: float) -> dict:
    return {"quant": quant, "ctx": ctx, "spec": spec, "spec_min_p": spec_min_p,
            "kv": "int8", "vision": "cpu"}


def pick_winner(rows: list[dict]) -> dict | None:
    """Config with the best mean of code and prose decode among configs whose tool row is ok."""
    by_cfg: dict[str, dict[str, dict]] = {}
    for r in rows:
        by_cfg.setdefault(json.dumps(r["config"], sort_keys=True), {})[r["workload"]] = r
    best, best_score = None, None
    for cfg, wl in by_cfg.items():
        if not (wl.get("tool") or {}).get("ok"):
            continue
        decodes = [(wl.get(w) or {}).get("decode_tps") for w in ("code", "prose")]
        values = [d for d in decodes if d is not None]
        if len(values) < len(decodes):
            continue
        score = statistics.mean(values)
        if best_score is None or score > best_score:
            best, best_score = json.loads(cfg), score
    return best


def preset_config(presets: dict[str, str], preset: str) -> dict[str, str]:
    """The tuned values serve.sh uses for `preset`, as recorded in llama.cpp's bench rows."""
    prefix = preset.upper() + "_"
    return {k: v for k, v in presets.items() if k.startswith(prefix)}


def llama_baseline(rows: list[dict], presets: dict[str, str], machine: str) -> dict[str, dict]:
    """Latest llama.cpp row per "<preset>/<workload>" for fast/long with the tuned config."""
    out: dict[str, dict] = {}
    for preset in ("fast", "long"):
        cfg = preset_config(presets, preset)
        for r in rows:
            if (r.get("engine") == "llama.cpp" and r.get("machine") == machine
                    and r.get("preset") == preset and r.get("config") == cfg):
                key = f"{preset}/{r['workload']}"
                if key not in out or r.get("ts", "") >= out[key].get("ts", ""):
                    out[key] = r
    return out


def _ratio(s: dict | None, l: dict | None, key: str) -> float | None:
    sv, lv = (s or {}).get(key), (l or {}).get(key)
    if sv is None or not lv:
        return None
    return sv / lv


def _fmt_ratio(r: float | None) -> str:
    return "n/a" if r is None else f"{r:.2f}×"


def evaluate_criteria(llama: dict[str, dict], strata: dict[str, dict], features: dict[str, bool],
                      notes: dict[str, str] | None = None) -> list[tuple[str, bool, str]]:
    """The spec's five recommendation criteria; (criterion, pass, detail) each.

    features: "tools", "stream" (smoke test), "vision", "no_swap". notes: optional detail text
    for those features.
    """
    notes = notes or {}
    out = []

    parts, ok1 = [], True
    for w in ("code", "prose"):
        s, l = strata.get(f"fast/{w}"), llama.get(f"fast/{w}")
        r = _ratio(s, l, "decode_tps")
        ok1 &= r is not None and r >= DECODE_GAIN - _EPS
        parts.append(f"{w} {(s or {}).get('decode_tps')} vs {(l or {}).get('decode_tps')} "
                     f"({_fmt_ratio(r)})")
    out.append((f"Decode at 32K ≥ {DECODE_GAIN:.2f}× llama.cpp fast (code, prose)", ok1,
                "; ".join(parts)))

    tool_ok = bool((strata.get("fast/tool") or {}).get("ok"))
    smoke_tools, stream = bool(features.get("tools")), bool(features.get("stream"))
    out.append(("Tool calling and streaming", tool_ok and smoke_tools and stream,
                f"tool workload {'ok' if tool_ok else 'FAIL'}; smoke tools "
                f"{'ok' if smoke_tools else 'FAIL'}; stream {'ok' if stream else 'FAIL'}"))

    parts, ok3 = [], True
    for w in ("long32k", "long100k"):
        s, l = strata.get(f"long/{w}"), llama.get(f"long/{w}")
        rd, rt = _ratio(s, l, "decode_tps"), _ratio(s, l, "ttft_s")
        ok3 &= (rd is not None and rd >= 1 - LONG_TOLERANCE - _EPS
                and rt is not None and rt <= 1 + LONG_TOLERANCE + _EPS)
        parts.append(f"{w} decode {_fmt_ratio(rd)}, TTFT {_fmt_ratio(rt)}")
    ctxs = [r.get("config", {}).get("ctx") for k, r in strata.items() if k.startswith("long/")]
    ctx = max((c for c in ctxs if c), default=None)
    if ctx and ctx < FULL_CTX:
        ok3 = False
        parts.insert(0, f"128K did not fit; largest ctx {ctx}")
    out.append((f"Long context within {LONG_TOLERANCE:.0%} of llama.cpp long (decode, TTFT)",
                ok3, "; ".join(parts) + ("" if ok3 else " (trade-off to state in the report)")))

    out.append(("Runs in 62 GB without swapping", bool(features.get("no_swap")),
                notes.get("no_swap", "")))
    out.append(("Vision works (CPU)", bool(features.get("vision")), notes.get("vision", "")))
    return out


def parse_smoke(output: str) -> dict[str, bool]:
    """smoke_test.py's table ("PASS  name  detail") -> {name: passed}."""
    out = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] in ("PASS", "FAIL"):
            out[parts[1]] = parts[0] == "PASS"
    return out


def same_version(a: str | None, b: str | None) -> bool:
    """Short git SHAs of different lengths name the same commit when one prefixes the other."""
    return bool(a and b and (a.startswith(b) or b.startswith(a)))


def llama_head() -> str | None:
    try:
        return subprocess.run(["git", "-C", str(ROOT / "llama.cpp"), "rev-parse", "--short",
                               "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def llama_version_note(rows: list[dict], rebaseline: bool) -> str | None:
    """A warning when llama.cpp/ HEAD differs from the newest llama.cpp rows (unless rebaselined)."""
    if rebaseline:
        return None
    mine = [r for r in rows if r.get("engine") == "llama.cpp"
            and r.get("machine") == socket.gethostname()]
    if not mine:
        return "no llama.cpp baseline rows for this machine in results.jsonl"
    newest = max(mine, key=lambda r: r.get("ts", ""))["engine_version"]
    head = llama_head()
    if same_version(head, newest):
        return None
    return (f"llama.cpp/ HEAD is {head} but the newest llama.cpp rows are {newest}; the baseline "
            "may not match the build being served. Re-run with --rebaseline to re-measure it.")


# --- the evaluation ---------------------------------------------------------------------------

class Eval:
    def __init__(self, args):
        self.args = args
        self.key = read_key()
        env = parse_env(STRATA_ENV.read_text())
        self.strata_ref = env.get("STRATA_REF", "?")
        self.version = env.get("STRATA_COMMIT", "unknown")[:9]
        self.thinking: str | None = None  # "off" / "on" once detected
        self.extra_body: dict = {}

    # One server session: start, checks, bench, quality, stop. Rows are written at the end,
    # with the session's memory peaks in their config.
    def session(self, quant: str, ctx: int, spec: int, spec_min_p: float, preset: str,
                workloads: list[str], smoke: bool, smoke_long: bool = False,
                quality: bool = False) -> dict:
        cfg = strata_config(quant, ctx, spec, spec_min_p)
        res = {"config": cfg, "started": False, "error": None, "notes": [], "records": [],
               "smoke": {}, "peaks": {}}
        srv = Server([str(SERVE_STRATA), quant, "--ctx", str(ctx), "--spec", str(spec),
                      "--spec-min-p", str(spec_min_p)], STRATA_PORT)
        srv.start()
        mon = MemMonitor(srv.pid)
        fd, tmp = tempfile.mkstemp(prefix="strata-eval-", suffix=".jsonl")
        os.close(fd)
        tmp_results = Path(tmp)
        try:
            with mon:
                if not wait_ready(STRATA_URL, READY_TIMEOUT_S,
                                  alive=lambda: srv.alive() and not mon.exceeded):
                    res["error"] = (SWAP_ERROR if mon.exceeded else
                                    f"did not start at ctx {ctx} (exit {srv.exit_code()})")
                    return res
                res["started"] = True
                log(f"ready: {quant} ctx={ctx} spec={spec} spec_min_p={spec_min_p}")
                if self.thinking is None:
                    self._detect_thinking()
                steps = []
                if smoke:
                    steps.append(("smoke", lambda: self._smoke(res, smoke_long)))
                steps.append(("bench", lambda: res["records"].extend(bench_endpoint(
                    f"{STRATA_URL}/v1", self.key, "strata", self.version, preset, cfg,
                    workloads, extra_body=self.extra_body, results_path=tmp_results))))
                if quality:
                    steps.append(("quality", lambda: self._quality(quant)))
                for name, step in steps:
                    if mon.exceeded or not srv.alive():
                        break
                    try:
                        step()
                    except Exception as e:  # record it and carry on with the next step
                        res["notes"].append(f"{name}: {type(e).__name__}: {e}")
                        log(f"{name} failed: {type(e).__name__}: {e}")
                if mon.exceeded:
                    res["error"] = SWAP_ERROR
                elif not srv.alive():
                    res["error"] = f"server exited during the run (exit {srv.exit_code()})"
        finally:
            srv.stop()
            tmp_results.unlink(missing_ok=True)
            res["peaks"] = mon.peak()
            config = {**cfg, **res["peaks"]}
            if self.thinking == "on":
                config["thinking"] = "on"
            for rec in res["records"]:
                rec["config"] = config
                append_record(rec)
            if res["error"]:
                append_record(make_record("strata", self.version, preset, config, "run",
                                          {"ok": False, "error": res["error"], "ttft_s": None,
                                           "prefill_tps": None, "decode_tps": None}))
                log(f"run failed: {res['error']}")
        return res

    def safe_session(self, quant: str, ctx: int, spec: int, spec_min_p: float, *args,
                     **kwargs) -> dict:
        """session(), but an exception outside its per-step handling (server start, ready wait,
        thinking detection) becomes this session's error instead of ending the phase."""
        try:
            return self.session(quant, ctx, spec, spec_min_p, *args, **kwargs)
        except Exception as e:
            log(f"session failed: {type(e).__name__}: {e}")
            return {"config": strata_config(quant, ctx, spec, spec_min_p), "started": False,
                    "error": f"{type(e).__name__}: {e}", "notes": [], "records": [],
                    "smoke": {}, "peaks": {}}

    def _detect_thinking(self) -> None:
        rc = subprocess.run([sys.executable, str(ROOT / "scripts" / "detect_thinking.py"),
                             "--base-url", STRATA_URL, "--out", str(STRATA_CLIENT_ENV)],
                            cwd=ROOT).returncode
        if rc == 0:
            self.thinking, self.extra_body = "off", thinking_off_body(STRATA_CLIENT_ENV)
        else:
            self.thinking, self.extra_body = "on", {}
            log("WARNING: no request field disabled thinking on Strata; measuring with thinking on")

    def _smoke(self, res: dict, long: bool) -> None:
        argv = [sys.executable, str(ROOT / "scripts" / "smoke_test.py"),
                "--base-url", f"{STRATA_URL}/v1",
                "--extra-body", json.dumps(self.extra_body)] + (["--long"] if long else [])
        out = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True,
                             timeout=3600).stdout
        print(out, flush=True)
        res["smoke"] = parse_smoke(out)

    def _quality(self, quant: str) -> None:
        from bench.quality import run_prompts
        run_prompts(f"{STRATA_URL}/v1", self.key, self.extra_body,
                    QUALITY_DIR / f"strata-{quant}.jsonl")

    def run(self, name: str, spec: int, spec_min_p: float) -> dict:
        quant, ctx, preset, workloads = RUNS[name]
        ctxs = [ctx] + (CTX_STEP_DOWN if ctx == FULL_CTX else [])
        attempts = []
        for c in ctxs:
            log(f"=== {name}: {quant} ctx={c} ({preset})")
            res = self.safe_session(quant, c, spec, spec_min_p, preset, workloads, smoke=True,
                                    smoke_long=preset == "long", quality=preset == "fast")
            attempts.append(res)
            if res["started"]:
                break
        return {"run": name, "quant": quant, "preset": preset, "ctx_requested": ctx,
                "attempts": attempts, "final": attempts[-1]}

    def rebaseline_long(self, presets: dict[str, str]) -> None:
        """llama.cpp `long` needs its own serve.sh (llm.service serves `fast`); 8080 is free now."""
        srv = Server([str(SERVE_LLAMA), "long"], 8080)
        srv.start()
        try:
            if wait_ready(BASE_URL, READY_TIMEOUT_S, alive=srv.alive):
                bench_endpoint(f"{BASE_URL}/v1", self.key, "llama.cpp", llama_head() or "unknown",
                               "long", preset_config(presets, "long"), RUNS["S2"][3],
                               extra_body=thinking_off_body())
            else:
                log("WARNING: llama.cpp long did not start; the long baseline was not re-measured")
        finally:
            srv.stop()

    def main(self) -> int:
        names = self.args.only
        presets = parse_env(PRESETS_ENV.read_text())
        if self.args.rebaseline:
            try:
                self.rebaseline_long(presets)
            except Exception as e:
                log(f"WARNING: llama.cpp long rebaseline failed: {type(e).__name__}: {e}")

        sweep = []
        if "S1" in names and not self.args.skip_sweep:
            quant, ctx, preset, workloads = RUNS["S1"]
            for spec, p in SWEEP:
                log(f"=== sweep: spec={spec} spec_min_p={p}")
                sweep.append(self.safe_session(quant, ctx, spec, p, preset, workloads,
                                               smoke=False))
            winner = pick_winner([r for s in sweep for r in s["records"]])
            winner_src = "this sweep"
        else:
            history = [r for r in load_records() if r.get("engine") == "strata"
                       and r.get("engine_version") == self.version and r.get("preset") == "fast"
                       and r["config"].get("quant") == "UD-IQ4_XS"
                       and r["config"].get("ctx") == 32768
                       and r["config"].get("thinking") != "on"]
            winner = pick_winner(history)
            winner_src = "best of earlier S1 rows (UD-IQ4_XS, 32K, thinking off) in results.jsonl"
        if winner is None:
            spec, p, winner_src = *DEFAULT_SPEC, "default from #7832: no sweep or earlier S1 config passed"
        else:
            spec, p = winner["spec"], winner["spec_min_p"]
        log(f"MTP settings: spec={spec} spec_min_p={p} ({winner_src})")

        runs = {n: self.run(n, spec, p) for n in names}

        pct = self._compare_quality()
        rows = load_records()
        md = render_summary(
            strata_ref=self.strata_ref, version=self.version, thinking=self.thinking,
            version_note=llama_version_note(rows, self.args.rebaseline),
            sweep=sweep, winner=(spec, p, winner_src), runs=runs,
            llama=llama_baseline(rows, presets, socket.gethostname()), quality=pct)
        SUMMARY.parent.mkdir(parents=True, exist_ok=True)
        SUMMARY.write_text(md)
        write_report()
        print(md, flush=True)
        log(f"wrote {SUMMARY}")
        return 0 if all(r["final"]["error"] is None for r in runs.values()) else 1

    def _compare_quality(self) -> dict[str, float]:
        from bench.quality import compare
        labels = [LLAMA_QUALITY_LABEL, "strata-UD-IQ4_XS", "strata-UD-IQ3_XXS"]
        files = {lb: QUALITY_DIR / f"{lb}.jsonl" for lb in labels
                 if (QUALITY_DIR / f"{lb}.jsonl").exists()}
        if not files:
            return {}
        try:
            return compare(files, QUALITY_DIR / "compare.md")
        except Exception as e:
            log(f"quality compare failed: {type(e).__name__}: {e}")
            return {}


# --- summary ----------------------------------------------------------------------------------

def _v(x) -> str:
    return "—" if x is None else str(x)


def quant_view(runs: dict[str, dict], quant: str) -> tuple[dict, dict, dict]:
    """(strata rows keyed "<preset>/<workload>", features, notes) for one quant's runs."""
    strata, smoke, proc_swap, aborted = {}, {}, [], False
    for r in runs.values():
        if r["quant"] != quant:
            continue
        final = r["final"]
        for rec in final["records"]:
            strata[f"{rec['preset']}/{rec['workload']}"] = rec
        for name, ok in final["smoke"].items():
            smoke[name] = smoke.get(name, True) and ok
        for a in r["attempts"]:
            aborted |= a["error"] == SWAP_ERROR
            if a["peaks"].get("proc_swap_mib") is not None:
                proc_swap.append(a["peaks"]["proc_swap_mib"])
    max_swap = max(proc_swap, default=None)
    features = {"tools": smoke.get("tools", False), "stream": smoke.get("stream", False),
                "vision": smoke.get("vision", False),
                "no_swap": (not aborted and max_swap is not None
                            and max_swap <= PROC_SWAP_LIMIT_MIB)}
    notes = {"no_swap": (f"peak Strata process-tree swap (VmSwap) {_v(max_swap)} MiB "
                         f"(limit {PROC_SWAP_LIMIT_MIB} MiB)"
                         f"{'; a run was aborted for system swap growth' if aborted else ''}"),
             "vision": "smoke vision " + ("ok" if features["vision"] else "FAIL or not run")}
    return strata, features, notes


def render_summary(strata_ref: str, version: str, thinking: str | None, version_note: str | None,
                   sweep: list[dict], winner: tuple, runs: dict[str, dict],
                   llama: dict[str, dict], quality: dict[str, float]) -> str:
    L = ["# Strata evaluation summary", "",
         f"Generated by `scripts/strata_eval.py` on {dt.datetime.now().isoformat(timespec='seconds')}"
         f" ({socket.gethostname()}). Strata {strata_ref} ({version}). Numbers come from "
         "`bench/results/results.jsonl`; greedy, 512 max tokens, median of 3.", ""]
    if thinking != "off":
        L += ["> **Warning: thinking was NOT disabled on Strata** (no request field worked, or "
              "detection never ran). Strata rows carry `thinking=on`; their decode numbers are "
              "not like-for-like with llama.cpp's.", ""]
    if version_note:
        L += [f"> **Warning: llama.cpp baseline.** {version_note}", ""]
    missing = [k for k in BASELINE_REQUIRED if k not in llama]
    if missing:
        L += [f"> **Warning: llama.cpp baseline rows missing** for {', '.join(missing)} (no "
              "results.jsonl rows matching config/presets.env); the criteria that need them "
              "fail.", ""]

    L += ["## MTP sweep (S1: UD-IQ4_XS, 32K)", ""]
    if sweep:
        L += ["| spec | spec_min_p | code t/s | prose t/s | tool ok | error |",
              "|---|---|---|---|---|---|"]
        for s in sweep:
            wl = {r["workload"]: r for r in s["records"]}
            L.append(f"| {s['config']['spec']} | {s['config']['spec_min_p']} | "
                     f"{_v((wl.get('code') or {}).get('decode_tps'))} | "
                     f"{_v((wl.get('prose') or {}).get('decode_tps'))} | "
                     f"{_v((wl.get('tool') or {}).get('ok'))} | {_v(s['error'])} |")
        L.append("")
    else:
        L += ["Not run in this invocation.", ""]
    L += [f"Used for the runs: spec={winner[0]}, spec_min_p={winner[1]} ({winner[2]}).", ""]

    L += ["## Runs", "",
          "| run | quant | preset | ctx requested | ctx used | smoke | peak RSS MiB | "
          "peak VRAM MiB | Strata swap MiB | system swap growth MiB | error / notes |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs.values():
        f = r["final"]
        smoke = " ".join(f"{k}:{'ok' if v else 'FAIL'}" for k, v in f["smoke"].items()) or "—"
        tried = [a for a in r["attempts"] if not a["started"]]
        notes = [f"ctx {a['config']['ctx']}: {a['error']}" for a in tried] + f["notes"]
        if f["error"] and f["started"]:
            notes.append(f["error"])
        p = f["peaks"]
        L.append(f"| {r['run']} | {r['quant']} | {r['preset']} | {r['ctx_requested']} | "
                 f"{f['config']['ctx'] if f['started'] else 'did not start'} | {smoke} | "
                 f"{_v(p.get('rss_mib'))} | {_v(p.get('vram_mib'))} | "
                 f"{_v(p.get('proc_swap_mib'))} | {_v(p.get('swap_growth_mib'))} | "
                 f"{'; '.join(notes) or '—'} |")
    L.append("")

    for quant, title in (("UD-IQ4_XS", "UD-IQ4_XS (matched quant): recommendation criteria"),
                         ("UD-IQ3_XXS", "UD-IQ3_XXS (lower bit, separate decision): criteria")):
        if not any(r["quant"] == quant for r in runs.values()):
            continue
        strata, features, notes = quant_view(runs, quant)
        L += [f"## {title}", "", "| # | criterion | pass | detail |", "|---|---|---|---|"]
        for i, (name, ok, detail) in enumerate(evaluate_criteria(llama, strata, features, notes), 1):
            L.append(f"| {i} | {name} | {'PASS' if ok else 'FAIL'} | {detail or '—'} |")
        label = f"strata-{quant}"
        if label in quality:
            base = quality.get(LLAMA_QUALITY_LABEL)
            L += ["", f"Quality score: {quality[label]:.1f}% (llama.cpp UD-IQ4_XS: "
                      f"{'—' if base is None else f'{base:.1f}%'})."]
        L.append("")

    L += ["## Quality (scored prompts)", ""]
    if quality:
        L += ["| label | score % |", "|---|---|"]
        L += [f"| {lb} | {v:.1f} |" for lb, v in quality.items()]
        L += ["", "Side by side, with the open prompts: `bench/results/quality/compare.md`."]
    else:
        L.append("No quality answers yet.")
    L.append("")
    return "\n".join(L)


# --- entry point ------------------------------------------------------------------------------

def baseline_phase(args) -> int:
    from bench.quality import run_prompts
    rows = load_records()
    note = llama_version_note(rows, args.rebaseline)
    if note:
        log(f"WARNING: {note}")
    key = read_key()
    extra = thinking_off_body()  # llama.cpp's field, config/client.<host>.env
    if args.rebaseline:
        presets = parse_env(PRESETS_ENV.read_text())
        log("re-measuring llama.cpp fast on the live service (long follows with llm stopped)")
        bench_endpoint(f"{BASE_URL}/v1", key, "llama.cpp", llama_head() or "unknown", "fast",
                       preset_config(presets, "fast"), RUNS["S1"][3], extra_body=extra)
    log(f"llama.cpp quality baseline ({LLAMA_QUALITY_LABEL}) on {BASE_URL}")
    run_prompts(f"{BASE_URL}/v1", key, extra, QUALITY_DIR / f"{LLAMA_QUALITY_LABEL}.jsonl")
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Strata evaluation (run by scripts/strata_eval.sh)")
    ap.add_argument("--phase", choices=["baseline", "strata"], required=True)
    ap.add_argument("--rebaseline", action="store_true",
                    help="re-measure llama.cpp fast/long before Strata")
    ap.add_argument("--only", default=",".join(RUNS),
                    help="comma-separated runs (default: S1,S2,S3,S4)")
    ap.add_argument("--skip-sweep", action="store_true",
                    help="no S1 MTP sweep: use earlier sweep rows, else spec 4 / 0.35")
    args = ap.parse_args(argv)
    names = [n.strip().upper() for n in args.only.split(",") if n.strip()]
    bad = [n for n in names if n not in RUNS]
    if bad or not names:
        ap.error(f"--only: unknown run(s) {bad or args.only!r}; choose from {', '.join(RUNS)}")
    args.only = sorted(set(names), key=list(RUNS).index)
    return args


def _on_term(signum, frame):
    # Once: further signals are ignored so the cleanup (stopping Strata) can finish.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    # strata_eval.sh runs us in the background (so its traps fire at once): SIGINT arrives
    # ignored and it stops us with SIGTERM. Both unwind through the cleanup.
    signal.signal(signal.SIGINT, _on_term)
    signal.signal(signal.SIGTERM, _on_term)
    try:
        if args.phase == "baseline":
            return baseline_phase(args)
        return Eval(args).main()
    except KeyboardInterrupt:
        log("interrupted; Strata stopped")
        return 130


if __name__ == "__main__":
    sys.exit(main())
