import asyncio
import threading

import pytest
from aiohttp import web
from fake_openai_server import make_fake_app

import strata_live_checks as slc


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(slc, "read_key", lambda: "sekret")
    loop = asyncio.new_event_loop()
    started = threading.Event()
    box: dict = {}
    app = make_fake_app()
    app["cfg"].update(tools=True, api_key="sekret")

    async def serve():
        runner = web.AppRunner(app)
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
    box["cfg"] = app["cfg"]
    box["url"] = f"http://127.0.0.1:{box['port']}/v1"
    yield box
    asyncio.run_coroutine_threadsafe(box["runner"].cleanup(), loop).result(10)
    loop.call_soon_threadsafe(loop.stop)
    t.join(10)


def _run(fake, capsys, *extra):
    code = slc.main(["--base-url", fake["url"], *extra])
    return code, capsys.readouterr().out.splitlines()


@pytest.mark.parametrize("name", ["multi_turn_tools", "parallel_tools", "stream_tools",
                                  "thinking_off", "long_sampled", "auth_required"])
def test_check_passes(fake, capsys, name):
    code, lines = _run(fake, capsys)
    assert f"{name}: ok" in lines
    assert code == 0
    assert not any(l.startswith("over_128k") for l in lines)


def test_over_128k_runs_only_with_long_ctx(fake, capsys):
    fake["cfg"]["prompt_tokens"] = 150_000
    code, lines = _run(fake, capsys, "--long-ctx", "200000")
    assert "over_128k: ok prompt_tokens=150000 (need > 131072); answer: 'hello'" in lines
    assert code == 0
    _, lines = _run(fake, capsys, "--long-ctx", "131072")
    assert not any(l.startswith("over_128k") for l in lines)


def test_auth_required_fails_when_open(fake, capsys):
    fake["cfg"]["api_key"] = None
    code, lines = _run(fake, capsys)
    assert any(l.startswith("auth_required: FAIL") for l in lines)
    assert code != 0


def test_exit_code_nonzero_on_any_fail(fake, capsys):
    fake["cfg"]["parallel"] = False
    code, lines = _run(fake, capsys)
    assert any(l.startswith("parallel_tools: FAIL") for l in lines)
    assert "multi_turn_tools: ok" in lines
    assert code == 1


def test_thinking_off_fails_with_reasoning(fake, capsys):
    fake["cfg"]["reasoning"] = True
    _, lines = _run(fake, capsys)
    assert any(l.startswith("thinking_off: FAIL") for l in lines)


def test_exception_becomes_fail_line(capsys, monkeypatch):
    monkeypatch.setattr(slc, "read_key", lambda: "k")
    code = slc.main(["--base-url", "http://127.0.0.1:1/v1"])
    out = capsys.readouterr().out.splitlines()
    assert code == 1 and all("FAIL" in l for l in out if l.startswith(("multi", "parallel")))


def test_extra_body_is_merged_and_key_not_printed(fake, capsys):
    code, lines = _run(fake, capsys, "--extra-body", '{"chat_template_kwargs": {"enable_thinking": false}}')
    assert code == 0
    assert "sekret" not in "\n".join(lines)


def test_default_base_url_from_tailscale(monkeypatch):
    class R:
        stdout = '{"Self": {"DNSName": "box.tail.ts.net."}}'
    monkeypatch.setattr(slc.subprocess, "run", lambda *a, **k: R())
    assert slc.default_base_url() == "https://box.tail.ts.net/v1"


@pytest.mark.parametrize("tokens,shown", [(131072, "prompt_tokens=131072"),
                                          (None, "prompt_tokens=missing")])
def test_over_128k_fails_unless_prompt_past_128k(fake, capsys, tokens, shown):
    fake["cfg"]["prompt_tokens"] = tokens
    code, lines = _run(fake, capsys, "--long-ctx", "200000")
    line = next(l for l in lines if l.startswith("over_128k"))
    assert line.startswith("over_128k: FAIL") and shown in line and code == 1


def test_no_key_sends_no_authorization_and_reports_needs_proxy(fake, capsys, monkeypatch):
    def no_key():
        raise AssertionError("read_key called with --no-key")
    monkeypatch.setattr(slc, "read_key", no_key)
    fake["cfg"]["api_key"] = None  # Ollama: open
    code, lines = _run(fake, capsys, "--no-key")
    assert "auth_required: needs proxy" in lines
    for name in ("multi_turn_tools", "parallel_tools", "stream_tools", "thinking_off",
                 "long_sampled"):
        assert f"{name}: ok" in lines
    assert code == 0  # "needs proxy" is not a failure


# --- deterministic sampling and parallel_tools retries (stub client, no server) ---------------

class StubClient:
    """Records each request's kwargs; parallel_tools answers with `counts` tool calls in turn."""
    model = "m"

    def __init__(self, counts=(2,)):
        self.calls: list[dict] = []
        self.counts = list(counts)

    def _reply(self, kw):
        tools = kw.get("tools") or []
        if tools and tools[0]["function"]["name"] == "get_weather":
            n = self.counts.pop(0)
            calls = [{"id": f"c{i}", "type": "function",
                      "function": {"name": "get_weather", "arguments": '{"city": "X"}'}}
                     for i in range(n)]
            return {"choices": [{"message": {"content": "", "tool_calls": calls},
                                 "finish_reason": "tool_calls"}]}
        return {"choices": [{"message": {"content": "14:05 hello"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 150_000}}

    def chat(self, messages, timeout=None, **kw):
        self.calls.append(kw)
        return self._reply(kw)

    def stream(self, messages, timeout=None, **kw):
        self.calls.append(kw)
        yield {"choices": [{"delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": '{"city": "Paris"}'}}]}}]}


@pytest.mark.parametrize("fn", [slc.multi_turn_tools, slc.parallel_tools, slc.stream_tools,
                                slc.thinking_off, slc.over_128k])
def test_checks_send_temperature_zero(fn):
    c = StubClient()
    fn(c)
    assert c.calls and all(kw.get("temperature") == 0 for kw in c.calls), c.calls


def test_long_sampled_keeps_sampling():
    c = StubClient()
    slc.long_sampled(c)
    assert [kw.get("temperature") for kw in c.calls] == [0.7]


def test_auth_required_body_has_temperature_zero(monkeypatch):
    seen = {}

    class C:
        def _request(self, path, body, auth, timeout):
            seen.update(body)
            raise slc.urllib.error.HTTPError(path, 401, "no", {}, None)
    assert slc.auth_required(C())[0] is True
    assert seen["temperature"] == 0


def test_parallel_tools_passes_if_any_of_three_tries_has_two_calls():
    c = StubClient(counts=[1, 1, 2])
    ok, detail = slc.parallel_tools(c)
    assert ok is True and len(c.calls) == 3
    assert "1, 1, 2" in detail


def test_parallel_tools_stops_at_first_success():
    c = StubClient(counts=[2, 1, 1])
    ok, detail = slc.parallel_tools(c)
    assert ok is True and len(c.calls) == 1 and "2" in detail


def test_parallel_tools_fails_after_three_tries():
    c = StubClient(counts=[1, 0, 1])
    ok, detail = slc.parallel_tools(c)
    assert ok is False and len(c.calls) == 3
    assert "1, 0, 1" in detail
