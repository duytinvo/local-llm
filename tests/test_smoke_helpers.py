import struct
import zlib

import smoke_test


def test_make_png_is_valid_rgb():
    png = smoke_test.make_png(4, 3, (255, 0, 0))
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    w, h, depth, ctype = struct.unpack(">IIBB", png[16:26])
    assert (w, h, depth, ctype) == (4, 3, 8, 2)
    idat_len = struct.unpack(">I", png[33:37])[0]
    raw = zlib.decompress(png[41 : 41 + idat_len])
    assert raw == (b"\x00" + b"\xff\x00\x00" * 4) * 3


def test_make_haystack_contains_needle_once_in_middle():
    hay = smoke_test.make_haystack("KEY-1234", 3_000)
    assert hay.count("KEY-1234") == 1
    assert 0.3 < hay.index("KEY-1234") / len(hay) < 0.7


def test_run_checks_catches_exceptions():
    def boom():
        raise RuntimeError("kaput")

    results = smoke_test.run_checks([("ok", lambda: (True, "fine")), ("bad", boom)])
    assert results[0] == ("ok", True, "fine")
    assert results[1][0] == "bad" and results[1][1] is False
    assert "kaput" in results[1][2]


def test_format_table_marks_pass_fail_and_flattens_detail():
    lines = smoke_test.format_table([("basic", True, "hi\nthere"), ("tool", False, "no")]).splitlines()
    assert lines[0].startswith("PASS") and "basic" in lines[0] and "hi there" in lines[0]
    assert lines[1].startswith("FAIL") and "tool" in lines[1]


class _FakeOpenAI:
    def __init__(self, **kw):
        model = type("M", (), {"id": "m"})()
        self.models = type("Models", (), {"list": lambda s: type("L", (), {"data": [model]})()})()


def _captured_extra(monkeypatch, argv):
    import openai
    seen = {}

    class Stop(Exception):
        pass

    def fake_checks(client, model, extra):
        seen["extra"] = extra
        raise Stop
    monkeypatch.setattr(openai, "OpenAI", _FakeOpenAI)
    monkeypatch.setattr(smoke_test, "read_key", lambda: "k")
    monkeypatch.setattr(smoke_test, "thinking_off_body", lambda: {"host": "default"})
    monkeypatch.setattr(smoke_test, "Checks", fake_checks)
    try:
        smoke_test.main(argv)
    except Stop:
        pass
    return seen["extra"]


def test_default_extra_body_is_thinking_off_body(monkeypatch):
    assert _captured_extra(monkeypatch, []) == {"host": "default"}


def test_extra_body_option_overrides(monkeypatch):
    body = '{"chat_template_kwargs":{"enable_thinking":false}}'
    assert _captured_extra(monkeypatch, ["--extra-body", body]) == {
        "chat_template_kwargs": {"enable_thinking": False}}
    assert _captured_extra(monkeypatch, ["--extra-body", "{}"]) == {}  # thinking left on
