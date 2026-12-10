import http.server
import socket
import threading

import common


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def log_message(self, *args):
        pass


def test_is_healthy_false_when_nothing_listens():
    assert common.is_healthy(f"http://127.0.0.1:{_free_port()}") is False


def test_is_healthy_true_with_server():
    port = _free_port()
    srv = http.server.HTTPServer(("127.0.0.1", port), _Health)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert common.is_healthy(f"http://127.0.0.1:{port}") is True
    finally:
        srv.shutdown()


def test_wait_ready_stops_when_process_dead():
    url = f"http://127.0.0.1:{_free_port()}"
    assert common.wait_ready(url, timeout=30, alive=lambda: False) is False


def test_wait_ready_times_out():
    url = f"http://127.0.0.1:{_free_port()}"
    assert common.wait_ready(url, timeout=0.5) is False


def test_read_key_strips_whitespace(tmp_path):
    p = tmp_path / "key"
    p.write_text("abc123\n")
    assert common.read_key(p) == "abc123"


def test_filler_text_scales_with_tokens():
    short = common.filler_text(1_000)
    long = common.filler_text(10_000)
    assert 2_500 <= len(short) <= 6_000
    assert 9 * len(short) <= len(long) <= 11 * len(short)


def test_parse_env_reads_assignments_and_skips_comments():
    text = "# comment\nA=1\nB_C=two words\n\nlower=x\n"
    assert common.parse_env(text) == {"A": "1", "B_C": "two words"}


def test_thinking_off_body_missing_file(tmp_path):
    assert common.thinking_off_body(tmp_path / "nope.env") == {}


def test_thinking_off_body_reads_json(tmp_path):
    p = tmp_path / "client.env"
    p.write_text('THINKING_OFF_JSON={"chat_template_kwargs":{"enable_thinking":false}}\n')
    assert common.thinking_off_body(p) == {"chat_template_kwargs": {"enable_thinking": False}}


def test_client_env_path_uses_short_hostname(tmp_path):
    assert common.client_env_path(tmp_path, "MacBook-Pro.local") == tmp_path / "client.MacBook-Pro.env"


def test_thinking_off_prefers_host_file(tmp_path, monkeypatch):
    (tmp_path / "client.env").write_text('THINKING_OFF_JSON={"a":1}\n')
    (tmp_path / "client.h.env").write_text('THINKING_OFF_JSON={"b":2}\n')
    monkeypatch.setattr(common, "CLIENT_ENV", tmp_path / "client.env")
    monkeypatch.setattr(common, "client_env_path", lambda *a, **k: tmp_path / "client.h.env")
    assert common.thinking_off_body() == {"b": 2}


def test_thinking_off_falls_back_to_shared(tmp_path, monkeypatch):
    (tmp_path / "client.env").write_text('THINKING_OFF_JSON={"a":1}\n')
    monkeypatch.setattr(common, "CLIENT_ENV", tmp_path / "client.env")
    monkeypatch.setattr(common, "client_env_path", lambda *a, **k: tmp_path / "missing.env")
    assert common.thinking_off_body() == {"a": 1}
