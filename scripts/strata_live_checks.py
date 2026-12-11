#!/usr/bin/env python3
"""Live client-behaviour checks against the 3090 service over the tailnet.

Usage: strata_live_checks.py [--base-url URL] [--extra-body JSON] [--long-ctx N] [--no-key]

Prints one line per check, "name: ok" or "name: FAIL <detail>", and exits 0 only if every
check that ran passed. The key (common.read_key) goes only in the Authorization header.
--long-ctx N (> 131072) adds the over_128k check.
--no-key: an engine without API-key auth (Ollama). No Authorization header is sent and the key
is never read; auth_required is not run but reported as "auth_required: needs proxy" (a
key-checking proxy would be needed in front), which does not count as a failure.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Callable

from common import ROOT, read_key, thinking_off_body

TIMEOUT = 600
LONG_TIMEOUT = 1800
GET_TIME = {"type": "function", "function": {
    "name": "get_time", "description": "Get the current local time in a city.",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}},
                   "required": ["city"]}}}
GREEDY = 0  # temperature for every check but long_sampled: the checks test behaviour, not luck
PARALLEL_TRIES = 3  # parallel_tools passes if any try makes >= 2 tool calls
GET_WEATHER = {"type": "function", "function": {
    "name": "get_weather", "description": "Get the current weather for a city.",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}},
                   "required": ["city"]}}}


def default_base_url() -> str:
    out = subprocess.run(["tailscale", "status", "--json"], capture_output=True,
                         text=True, check=True).stdout
    return f"https://{json.loads(out)['Self']['DNSName'].rstrip('.')}/v1"


class Client:
    def __init__(self, base_url: str, extra: dict, use_key: bool = True):
        self.base, self.extra, self.use_key = base_url.rstrip("/"), extra, use_key
        self._model: str | None = None

    def _request(self, path: str, body: dict | None, auth: bool, timeout: float):
        headers = {"Content-Type": "application/json"}
        if auth and self.use_key:
            headers["Authorization"] = f"Bearer {read_key()}"
        data = json.dumps(body).encode() if body is not None else None
        return urllib.request.urlopen(
            urllib.request.Request(f"{self.base}{path}", data=data, headers=headers),
            timeout=timeout)

    @property
    def model(self) -> str:
        if self._model is None:
            with self._request("/models", None, True, 60) as r:
                self._model = json.load(r)["data"][0]["id"]
        return self._model

    def _body(self, messages: list, **kw) -> dict:
        return {"model": self.model, "messages": messages, **self.extra, **kw}

    def chat(self, messages: list, timeout: float = TIMEOUT, **kw) -> dict:
        with self._request("/chat/completions", self._body(messages, **kw), True, timeout) as r:
            return json.load(r)

    def stream(self, messages: list, timeout: float = TIMEOUT, **kw):
        body = self._body(messages, stream=True, **kw)
        with self._request("/chat/completions", body, True, timeout) as r:
            for raw in r:
                line = raw.decode().strip()
                if line.startswith("data:") and line[5:].strip() != "[DONE]":
                    yield json.loads(line[5:])


def _msg(resp: dict) -> dict:
    return resp["choices"][0]["message"]


def multi_turn_tools(c: Client) -> tuple[bool, str]:
    msgs: list = [{"role": "user", "content": "What time is it in Paris? Use the tool."}]
    m = _msg(c.chat(msgs, tools=[GET_TIME], temperature=GREEDY, max_tokens=1024))
    calls = m.get("tool_calls") or []
    if not calls:
        return False, f"turn 1 made no tool call; content={m.get('content')!r}"
    msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
    msgs.append({"role": "tool", "tool_call_id": calls[0]["id"], "content": "14:05"})
    final = _msg(c.chat(msgs, tools=[GET_TIME], temperature=GREEDY,
                        max_tokens=1024)).get("content") or ""
    return "14:05" in final, f"final answer: {final[:80]!r}"


def parallel_tools(c: Client) -> tuple[bool, str]:
    """Passes if any of PARALLEL_TRIES requests makes >= 2 tool calls (stops at the first)."""
    counts: list[int] = []
    for _ in range(PARALLEL_TRIES):
        m = _msg(c.chat(
            [{"role": "user", "content": "What's the weather in Paris and in Tokyo? "
                                         "Call the tool for both cities at once."}],
            tools=[GET_WEATHER], parallel_tool_calls=True, temperature=GREEDY, max_tokens=1024))
        counts.append(len(m.get("tool_calls") or []))
        if counts[-1] >= 2:
            break
    return counts[-1] >= 2, (f"tool calls per try: {', '.join(map(str, counts))} "
                             f"(need >= 2 in one of {PARALLEL_TRIES})")


def stream_tools(c: Client) -> tuple[bool, str]:
    parts: dict[int, str] = {}
    for ev in c.stream([{"role": "user", "content": "What's the weather in Paris? Use the tool."}],
                       tools=[GET_WEATHER], temperature=GREEDY, max_tokens=1024):
        for ch in ev.get("choices") or []:
            for tc in (ch.get("delta") or {}).get("tool_calls") or []:
                frag = (tc.get("function") or {}).get("arguments") or ""
                parts[tc.get("index", 0)] = parts.get(tc.get("index", 0), "") + frag
    if not parts:
        return False, "no streamed tool call"
    args = parts[min(parts)]
    try:
        ok = "city" in json.loads(args)
    except ValueError:
        return False, f"arguments are not JSON: {args[:80]!r}"
    return ok, f"arguments {args[:80]}"


def thinking_off(c: Client) -> tuple[bool, str]:
    m = _msg(c.chat([{"role": "user", "content": "Reply with exactly one word: hello"}],
                    temperature=GREEDY, max_tokens=1024))
    reasoning = m.get("reasoning_content") or m.get("reasoning") or ""
    content = m.get("content") or ""
    if reasoning.strip():
        return False, f"reasoning field present: {reasoning[:60]!r}"
    if content.lstrip().startswith("<think>"):
        return False, "content starts with <think>"
    return True, content[:40]


def long_sampled(c: Client) -> tuple[bool, str]:
    r = c.chat([{"role": "user", "content": "Write a long, detailed essay about the history "
                                            "of rivers and the cities built on them."}],
               temperature=0.7, max_tokens=2048)
    finish = r["choices"][0].get("finish_reason")
    content = _msg(r).get("content") or ""
    return finish in {"stop", "length"} and bool(content.strip()), \
        f"finish_reason={finish}, {len(content)} chars"


def auth_required(c: Client) -> tuple[bool, str]:
    body = {"model": "x", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 1,
            "temperature": GREEDY}
    try:
        with c._request("/chat/completions", body, False, 60) as r:
            return False, f"unauthenticated request got HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return e.code in (401, 403), f"HTTP {e.code}"


NEEDS_PROXY = "needs proxy"  # --no-key: auth_required needs a key-checking proxy in front
SHOW_OK_DETAIL = {"over_128k"}  # checks whose detail (here: the prompt token count) is printed on ok


def over_128k(c: Client) -> tuple[bool, str]:
    from bench.workloads import make_document

    prompt = make_document(150_000) + "\n\nName one town mentioned in the document above."
    resp = c.chat([{"role": "user", "content": prompt}], timeout=LONG_TIMEOUT,
                  temperature=GREEDY, max_tokens=256)
    content = _msg(resp).get("content") or ""
    n = (resp.get("usage") or {}).get("prompt_tokens")
    over = isinstance(n, int) and n > 131072  # the point of the check: a prompt past 128K
    return (bool(content.strip()) and over,
            f"prompt_tokens={n if n is not None else 'missing'} (need > 131072); "
            f"answer: {content[:60]!r}")


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(ROOT))  # bench.workloads, from any working directory
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=None, help="default: the tailnet URL")
    ap.add_argument("--extra-body", default=None,
                    help="JSON merged into each request (default: thinking-off body)")
    ap.add_argument("--long-ctx", type=int, default=0,
                    help="served context; > 131072 adds the over_128k check")
    ap.add_argument("--no-key", action="store_true",
                    help="no Authorization header; auth_required reported as needs proxy")
    args = ap.parse_args(argv)
    extra = json.loads(args.extra_body) if args.extra_body else thinking_off_body()
    try:
        base = args.base_url or default_base_url()
    except Exception as e:
        print(f"base_url: FAIL {type(e).__name__}: {e}")
        return 1
    c = Client(base, extra, use_key=not args.no_key)
    checks: list[tuple[str, Callable[[Client], tuple[bool, str]]]] = [
        ("multi_turn_tools", multi_turn_tools), ("parallel_tools", parallel_tools),
        ("stream_tools", stream_tools), ("thinking_off", thinking_off),
        ("long_sampled", long_sampled), ("auth_required", auth_required),
    ]
    if args.long_ctx > 131072:
        checks.append(("over_128k", over_128k))
    failed = False
    for name, fn in checks:
        if args.no_key and name == "auth_required":
            print(f"{name}: {NEEDS_PROXY}", flush=True)
            continue
        try:
            ok, detail = fn(c)
        except Exception as e:  # report every failure, keep going
            ok, detail = False, f"{type(e).__name__}: {e}"
        failed |= not ok
        detail = ' '.join(detail.split())[:200]
        print((f"{name}: ok" + (f" {detail}" if name in SHOW_OK_DETAIL else "")) if ok
              else f"{name}: FAIL {detail}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
