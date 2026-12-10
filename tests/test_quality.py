import asyncio
import json
import sys
import threading

import pytest
from aiohttp import web
from fake_openai_server import make_fake_app

from bench import quality
from bench.quality_prompts import PROMPTS, QualityPrompt


def _p(kind, expect=None, tools=None, tests=None):
    return QualityPrompt("t", kind, [{"role": "user", "content": "q"}], expect, tools, tests)


def _ans(content="", name=None, args=None):
    return {"id": "t", "content": content, "tool_name": name, "tool_args": args}


def test_prompt_set_shape():
    kinds = [p.kind for p in PROMPTS]
    assert len({p.id for p in PROMPTS}) == len(PROMPTS)
    assert kinds.count("exact") >= 14 and kinds.count("tool") >= 8
    assert kinds.count("code") >= 10 and kinds.count("needle") == 2
    assert kinds.count("open") >= 10
    assert all(p.expect for p in PROMPTS if p.kind in ("exact", "tool", "needle"))
    assert all(p.tests for p in PROMPTS if p.kind == "code")
    assert all(p.tools for p in PROMPTS if p.kind == "tool")


def test_score_exact():
    p = _p("exact", "1,024")
    assert quality.score(p, _ans("The answer is 1024.")) is True
    assert quality.score(p, _ans("It is  1 024")) is False
    assert quality.score(_p("exact", "Canberra"), _ans("canberra")) is True
    assert quality.score(p, _ans("")) is False
    assert quality.score(p, _ans(None)) is False


TOOL = [{"type": "function", "function": {"name": "get_weather", "parameters": {
    "type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}]


def test_score_tool_args():
    p = _p("tool", "get_weather", tools=TOOL)
    assert quality.score(p, _ans(name="get_weather", args='{"city": "Paris"}')) is True
    assert quality.score(p, _ans(name="get_weather", args="{}")) is False
    assert quality.score(p, _ans(name="get_weather", args="not json")) is False
    assert quality.score(p, _ans(name="other", args='{"city": "Paris"}')) is False
    assert quality.score(p, _ans("sunny")) is False


def test_score_code_runs_tests():
    p = _p("code", tests="assert add(2, 3) == 5")
    good = "text\n```python\ndef add(a, b):\n    return a + b\n```\nmore"
    bad = "```python\ndef add(a, b):\n    return a - b\n```"
    assert quality.score(p, _ans(good)) is True
    assert quality.score(p, _ans(bad)) is False
    assert quality.score(p, _ans("no code here")) is False


def test_score_code_timeout_is_false(monkeypatch):
    monkeypatch.setattr(quality, "CODE_TIMEOUT_S", 1)
    p = _p("code", tests="pass")
    assert quality.score(p, _ans("```python\nwhile True:\n    pass\n```")) is False


def test_open_scores_none():
    assert quality.score(_p("open"), _ans("anything")) is None


def test_compare_writes_side_by_side(tmp_path):
    open_id = next(p.id for p in PROMPTS if p.kind == "open")
    exact = next(p for p in PROMPTS if p.kind == "exact")
    files = {}
    for label, text in (("base", "ANSWER-ALPHA"), ("lowbit", "ANSWER-BETA")):
        f = tmp_path / f"{label}.jsonl"
        rows = [{"id": open_id, "content": text, "tool_name": None, "tool_args": None},
                {"id": exact.id, "content": exact.expect if label == "base" else "nope",
                 "tool_name": None, "tool_args": None}]
        f.write_text("\n".join(json.dumps(r) for r in rows))
        files[label] = f
    out = tmp_path / "compare.md"
    scores = quality.compare(files, out)
    assert scores["base"] > scores["lowbit"] >= 0
    md = out.read_text()
    assert open_id in md and "ANSWER-ALPHA" in md and "ANSWER-BETA" in md
    assert "base" in md and "lowbit" in md and f"{scores['base']:.1f}" in md


def test_compare_fences_answers(tmp_path):
    open_id = next(p.id for p in PROMPTS if p.kind == "open")
    text = "# Heading\n```py\nx = 1\n```\n~~~~\ninner"
    f = tmp_path / "a.jsonl"
    f.write_text(json.dumps({"id": open_id, "content": text, "tool_name": None, "tool_args": None}))
    out = tmp_path / "compare.md"
    quality.compare({"a": f}, out)
    md = out.read_text()
    assert f"~~~~~\n{text}\n~~~~~\n" in md


def test_run_prompts_against_fake_server(tmp_path):
    loop = asyncio.new_event_loop()
    started = threading.Event()
    box: dict = {}

    async def serve():
        runner = web.AppRunner(make_fake_app())
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        box["port"] = site._server.sockets[0].getsockname()[1]
        box["runner"] = runner
        started.set()

    def thread_main():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(serve())
        loop.run_forever()

    t = threading.Thread(target=thread_main, daemon=True)
    t.start()
    assert started.wait(10)
    try:
        out = tmp_path / "x.jsonl"
        quality.run_prompts(f"http://127.0.0.1:{box['port']}/v1", "k", {}, out)
    finally:
        asyncio.run_coroutine_threadsafe(box["runner"].cleanup(), loop).result(10)
        loop.call_soon_threadsafe(loop.stop)
        t.join(10)
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert [r["id"] for r in rows] == [p.id for p in PROMPTS]
    assert rows[0]["content"] == "hello"
    assert set(rows[0]) == {"id", "content", "tool_name", "tool_args"}


def test_exact_is_boundary_aware():
    p = _p("exact", "13")
    assert quality.score(p, _ans("130")) is False
    assert quality.score(p, _ans("It is 13.")) is True
    assert quality.score(p, _ans("1.13")) is False
    assert quality.score(_p("exact", "au"), _ans("because")) is False


def test_exact_expect_not_echoed_in_prompt():
    for p in PROMPTS:
        if p.kind == "exact":
            assert quality.score(p, _ans(p.messages[0]["content"])) is False, p.id


def test_needle_score_and_time_format():
    p = next(p for p in PROMPTS if p.kind == "needle" and ":" in p.expect)
    assert quality.score(p, _ans(f"It begins at {p.expect}.")) is True
    assert quality.score(p, _ans("It begins at noon")) is False
    assert not p.expect.startswith("0")


def test_code_fence_variants():
    p = _p("code", tests="assert f() == 1")
    for fence in ("```py", "```Python", "```"):
        assert quality.score(p, _ans(f"{fence}\ndef f():\n    return 1\n```")) is True


def test_code_input_fails_fast():
    import time
    p = _p("code", tests="pass")
    t = time.time()
    assert quality.score(p, _ans("```python\ninput()\n```")) is False
    assert time.time() - t < 5


def test_code_huge_allocation_fails():
    # Touch every page: macOS hands out untouched memory lazily, so a bare
    # bytearray(8 GiB) costs nothing there. Linux's RLIMIT_AS fails the allocation
    # itself; elsewhere the memory watchdog kills the run once it crosses the limit.
    p = _p("code", tests="pass")
    code = "x = bytearray(8 * 1024**3)\nfor i in range(0, len(x), 4096):\n    x[i] = 1"
    assert quality.score(p, _ans(f"```python\n{code}\n```")) is False


def test_limit_resources_tolerates_unsupported_memory_limit(monkeypatch):
    # macOS refuses to lower RLIMIT_AS (ValueError); the CPU limit must still be set.
    calls = []

    def fake_setrlimit(which, limits):
        if which == quality.resource.RLIMIT_AS:
            raise ValueError("current limit exceeds maximum limit")
        calls.append(which)

    monkeypatch.setattr(quality.resource, "setrlimit", fake_setrlimit)
    quality._limit_resources()
    assert calls == [quality.resource.RLIMIT_CPU]


def test_group_rss_bytes_sees_touched_memory():
    import subprocess
    import sys
    import time
    code = ("x = bytearray(200 * 1024**2)\nfor i in range(0, len(x), 4096): x[i] = 1\n"
            "print('ready', flush=True)\nimport time; time.sleep(30)")
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE,
                            start_new_session=True, text=True)
    try:
        assert proc.stdout.readline().strip() == "ready"
        assert quality._group_rss_bytes(proc.pid) >= 150 * 1024**2
    finally:
        proc.kill()
        proc.wait()
    assert quality._group_rss_bytes(proc.pid) == 0  # the group is gone


def test_watchdog_kill_after_child_exited_does_not_raise(monkeypatch):
    # The child can exit between the memory sample and the kill; on macOS killpg on a
    # zombie-only group raises PermissionError, which must not abort the comparison.
    import time
    def slow_and_over(pgid):
        time.sleep(0.3)  # the child (exits after 0.1 s) is a zombie by now
        return quality.CODE_MEM_BYTES + 1

    monkeypatch.setattr(quality, "_group_rss_bytes", slow_and_over)
    p = _p("code", tests="pass")
    assert quality.score(p, _ans("```python\nimport time\ntime.sleep(0.1)\n```")) is False


@pytest.mark.skipif(sys.platform != "linux", reason="RLIMIT_AS is only enforceable on Linux")
def test_linux_sandbox_applies_address_space_limit():
    # On Linux the kernel cap must still apply: an untouched 8 GiB allocation fails.
    p = _p("code", tests="pass")
    assert quality.score(p, _ans("```python\nx = bytearray(8 * 1024**3)\n```")) is False
