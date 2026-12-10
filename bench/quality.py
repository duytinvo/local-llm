#!/usr/bin/env python3
"""Answer-quality comparison across engines/quants.

  python -m bench.quality run --label base --base-url http://127.0.0.1:8080/v1
  python -m bench.quality compare base strata-xs strata-xxs
"""
from __future__ import annotations

import argparse
import json
import os
import re
import resource
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from bench.quality_prompts import PROMPTS, QualityPrompt

QUALITY_DIR = Path(__file__).parent / "results" / "quality"
CODE_TIMEOUT_S = 10
MAX_TOKENS = 1024
CODE_MEM_BYTES = 2 * 1024**3
_CODE_BLOCK = re.compile(r"```(?:python|py)?[ \t]*\n(.*?)```", re.DOTALL | re.IGNORECASE)


def run_prompts(base_url: str, api_key: str, extra_body: dict, out: Path) -> None:
    """Greedy-decode every prompt; write one JSON line per prompt to `out`."""
    from openai import OpenAI

    client = OpenAI(base_url=base_url, api_key=api_key, timeout=1800)
    model = client.models.list().data[0].id
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w") as f:
        for p in PROMPTS:
            kwargs = {"tools": p.tools} if p.tools else {}
            if extra_body:
                kwargs["extra_body"] = extra_body
            msg = client.chat.completions.create(
                model=model, messages=p.messages, temperature=0, max_tokens=MAX_TOKENS,
                **kwargs).choices[0].message
            call = msg.tool_calls[0].function if msg.tool_calls else None
            f.write(json.dumps({"id": p.id, "content": msg.content or "",
                                "tool_name": call.name if call else None,
                                "tool_args": call.arguments if call else None}) + "\n")
            f.flush()
            print(f"  {p.id}", flush=True)


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").lower().replace(",", "")).strip()


def _limit_resources() -> None:
    # macOS refuses to lower RLIMIT_AS (ValueError); _score_code's sampled memory check
    # is the only (approximate) cap there.
    try:
        resource.setrlimit(resource.RLIMIT_AS, (CODE_MEM_BYTES, CODE_MEM_BYTES))
    except (ValueError, OSError):
        pass
    resource.setrlimit(resource.RLIMIT_CPU, (CODE_TIMEOUT_S, CODE_TIMEOUT_S))


def _group_rss_bytes(pgid: int) -> int:
    """Resident memory of every process in group pgid (0 when the group is gone)."""
    out = subprocess.run(["ps", "-A", "-o", "pgid=,rss="], capture_output=True,
                         text=True).stdout
    total_kib = 0
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == str(pgid):
            total_kib += int(parts[1])
    return total_kib * 1024


def _score_code(p: QualityPrompt, content: str) -> bool:
    m = _CODE_BLOCK.search(content)
    if not m:
        return False
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "main.py").write_text(f"{m.group(1)}\n{p.tests}\n")
        proc = subprocess.Popen(
            [sys.executable, "-I", "main.py"], cwd=tmp, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
            env={"PATH": os.environ.get("PATH", "")}, preexec_fn=_limit_resources)
        # Wait out the run; fail it on timeout or once the group's resident memory passes
        # CODE_MEM_BYTES. Where RLIMIT_AS is unsupported (macOS) this sampled check is the
        # only memory cap, and it is approximate: about every 0.05 s, so short bursts can
        # reach roughly 3-4 GiB, and untouched reservations don't count. Linux enforces a
        # hard virtual-memory cap, so don't mix Mac and Linux quality scores.
        deadline = time.monotonic() + CODE_TIMEOUT_S
        killed = False
        try:
            while proc.poll() is None:
                if (time.monotonic() >= deadline
                        or _group_rss_bytes(proc.pid) > CODE_MEM_BYTES):
                    killed = True  # the finally kills the group (the child may exit first)
                    break
                time.sleep(0.05)
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)  # reap stray children
            except OSError:
                pass
        proc.wait()
    return not killed and proc.returncode == 0


def _score_tool(p: QualityPrompt, ans: dict) -> bool:
    if ans.get("tool_name") != p.expect:
        return False
    try:
        args = json.loads(ans.get("tool_args") or "")
    except ValueError:
        return False
    if not isinstance(args, dict):
        return False
    required = next((t["function"].get("parameters", {}).get("required", [])
                     for t in p.tools or [] if t["function"]["name"] == p.expect), [])
    return all(k in args for k in required)


def score(p: QualityPrompt, ans: dict) -> bool | None:
    """True/False for scored prompts, None for `open` prompts."""
    if p.kind == "open":
        return None
    if p.kind == "tool":
        return _score_tool(p, ans)
    content = ans.get("content") or ""
    if p.kind == "code":
        return _score_code(p, content)
    pattern = rf"(?<![\w.]){re.escape(_norm(p.expect))}(?!\w)"
    return re.search(pattern, _norm(content)) is not None


def _load(path: Path) -> dict[str, dict]:
    rows = (json.loads(line) for line in path.read_text().splitlines() if line.strip())
    return {r["id"]: r for r in rows}


def compare(files: dict[str, Path], out_md: Path) -> dict[str, float]:
    """Score each label's answers; write a score table and the open answers side by side."""
    answers = {label: _load(path) for label, path in files.items()}
    scored = [p for p in PROMPTS if p.kind != "open"]
    results = {label: {p.id: bool(score(p, a[p.id])) if p.id in a else False for p in scored}
               for label, a in answers.items()}
    pct = {label: 100.0 * sum(r.values()) / len(scored) for label, r in results.items()}

    labels = list(files)
    kinds = sorted({p.kind for p in scored})
    lines = ["# Quality comparison", "", "| label | score % | " + " | ".join(kinds) + " |",
             "|---|---|" + "---|" * len(kinds)]
    for label in labels:
        cells = []
        for k in kinds:
            ids = [p.id for p in scored if p.kind == k]
            cells.append(f"{sum(results[label][i] for i in ids)}/{len(ids)}")
        lines.append(f"| {label} | {pct[label]:.1f} | " + " | ".join(cells) + " |")
    lines += ["", "## Failed scored prompts", ""]
    for label in labels:
        failed = [i for i, ok in results[label].items() if not ok]
        lines.append(f"- {label}: {', '.join(failed) if failed else 'none'}")
    lines += ["", "## Open prompts", ""]
    for p in PROMPTS:
        if p.kind != "open":
            continue
        lines += [f"### {p.id}", "", f"> {p.messages[-1]['content']}", ""]
        for label in labels:
            text = answers[label].get(p.id, {}).get("content", "(missing)")
            body = text.strip()
            fence = "~~~~"
            while fence in body:
                fence += "~"
            lines += [f"**{label}**", "", fence, body, fence, "", "---", ""]
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n")
    return pct


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, "scripts")
    from common import BASE_URL, KEY_PATH, read_key, thinking_off_body

    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True)
    r.add_argument("--base-url", default=f"{BASE_URL}/v1")
    r.add_argument("--api-key-file", default=str(KEY_PATH))
    r.add_argument("--extra-body", default=None,
                   help="JSON merged into each request (default: thinking-off body)")
    c = sub.add_parser("compare")
    c.add_argument("labels", nargs="+")
    args = ap.parse_args(argv)

    if args.cmd == "run":
        extra = json.loads(args.extra_body) if args.extra_body else thinking_off_body()
        run_prompts(args.base_url, read_key(Path(args.api_key_file)), extra,
                    QUALITY_DIR / f"{args.label}.jsonl")
        return 0
    pct = compare({lb: QUALITY_DIR / f"{lb}.jsonl" for lb in args.labels},
                  QUALITY_DIR / "compare.md")
    for label, v in pct.items():
        print(f"{label}: {v:.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
