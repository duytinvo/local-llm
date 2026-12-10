#!/usr/bin/env python3
"""End-to-end checks against the local server.

Usage: smoke_test.py [--long] [--base-url URL] [--extra-body JSON]  (--long needs the `long` preset)
"""
from __future__ import annotations

import argparse
import base64
import json
import secrets
import struct
import sys
import zlib
from typing import Callable

from common import BASE_URL, ROOT, filler_text, read_key, thinking_off_body

MAX_TOKENS = 1024
Check = Callable[[], "tuple[bool, str]"]


def make_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = (b"\x00" + bytes(rgb) * width) * height
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def make_haystack(needle: str, approx_tokens: int) -> str:
    half = filler_text(approx_tokens // 2)
    return f"{half}\nIMPORTANT: The secret passphrase is {needle}.\n{half}"


def run_checks(checks: list[tuple[str, Check]]) -> list[tuple[str, bool, str]]:
    results = []
    for name, fn in checks:
        try:
            ok, detail = fn()
        except Exception as e:  # report every failure, keep going
            ok, detail = False, f"{type(e).__name__}: {e}"
        results.append((name, ok, detail))
    return results


def format_table(results: list[tuple[str, bool, str]]) -> str:
    return "\n".join(
        f"{'PASS' if ok else 'FAIL'}  {name:<8} {' '.join(detail.split())[:100]}"
        for name, ok, detail in results
    )


class Checks:
    def __init__(self, client, model: str, extra_body: dict):
        self.c, self.model, self.extra = client, model, extra_body

    def _ask(self, content, **kw):
        r = self.c.chat.completions.create(
            model=self.model, messages=[{"role": "user", "content": content}],
            max_tokens=MAX_TOKENS, extra_body=self.extra or None, **kw,
        )
        return r.choices[0].message

    def basic(self):
        text = self._ask("Reply with exactly one word: hello").content or ""
        return "hello" in text.lower(), text

    def stream(self):
        s = self.c.chat.completions.create(
            model=self.model, max_tokens=MAX_TOKENS, stream=True, extra_body=self.extra or None,
            messages=[{"role": "user", "content": "Count from 1 to 10, separated by spaces."}],
        )
        chunks = [ev.choices[0].delta.content for ev in s
                  if ev.choices and ev.choices[0].delta.content]
        text = "".join(chunks)
        return len(chunks) > 1 and "10" in text, f"{len(chunks)} chunks: {text}"

    def tools(self):
        from bench.workloads import WEATHER_TOOL

        msg = self._ask("What's the weather in Paris right now?", tools=[WEATHER_TOOL])
        calls = msg.tool_calls or []
        if not calls:
            return False, f"no tool call; content={msg.content!r}"
        fn = calls[0].function
        ok = fn.name == "get_weather" and "paris" in str(json.loads(fn.arguments).get("city", "")).lower()
        return ok, f"{fn.name}({fn.arguments})"

    def vision(self):
        b64 = base64.b64encode(make_png(256, 256, (255, 0, 0))).decode()
        content = [
            {"type": "text", "text": "What color is this image? Answer with one word."},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        ]
        text = self._ask(content).content or ""
        return "red" in text.lower(), text

    def long(self):
        needle = f"KEY-{secrets.token_hex(4)}"
        prompt = (make_haystack(needle, 100_000)
                  + "\n\nWhat is the secret passphrase? Reply with the passphrase only.")
        text = self._ask(prompt, timeout=1800).content or ""
        return needle in text, f"want {needle}, got {text}"


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(ROOT))  # bench.workloads, from any working directory
    ap = argparse.ArgumentParser()
    ap.add_argument("--long", action="store_true", help="add ~100K-token needle test")
    ap.add_argument("--base-url", default=f"{BASE_URL}/v1")
    ap.add_argument("--extra-body", default=None,
                    help="JSON merged into each request (default: thinking-off body)")
    args = ap.parse_args(argv)
    extra = json.loads(args.extra_body) if args.extra_body else thinking_off_body()

    from openai import OpenAI

    client = OpenAI(base_url=args.base_url, api_key=read_key(), timeout=600)
    model = client.models.list().data[0].id
    ch = Checks(client, model, extra)
    checks: list[tuple[str, Check]] = [
        ("basic", ch.basic), ("stream", ch.stream), ("tools", ch.tools), ("vision", ch.vision),
    ]
    if args.long:
        checks.append(("long", ch.long))
    results = run_checks(checks)
    print(format_table(results))
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
