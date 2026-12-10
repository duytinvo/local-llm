import detect_thinking


def test_picks_first_body_without_reasoning():
    a, b = {"x": 1}, {"y": 2}
    results = [(a, "391", "Let me think..."), (b, "391", "")]
    assert detect_thinking.pick_thinking_off(results) == b


def test_none_when_all_reason_or_empty():
    results = [({"x": 1}, "", ""), ({"y": 1}, "391", "hmm")]
    assert detect_thinking.pick_thinking_off(results) is None


def test_writes_to_out_and_uses_base_url(tmp_path, monkeypatch):
    seen = []

    def fake_probe(body, base_url):
        seen.append(base_url)
        return ("391", "") if body == {"reasoning_effort": "off"} else ("391", "hmm")

    monkeypatch.setattr(detect_thinking, "probe", fake_probe)
    out = tmp_path / "client.strata.env"
    assert detect_thinking.main(["--base-url", "http://127.0.0.1:8081", "--out", str(out)]) == 0
    assert set(seen) == {"http://127.0.0.1:8081"}
    assert 'THINKING_OFF_JSON={"reasoning_effort":"off"}' in out.read_text()


def test_default_out_is_host_file(tmp_path, monkeypatch):
    monkeypatch.setattr(detect_thinking, "client_env_path", lambda: tmp_path / "client.h.env")
    monkeypatch.setattr(detect_thinking, "probe", lambda b, u: ("391", ""))
    assert detect_thinking.main([]) == 0
    assert (tmp_path / "client.h.env").exists()
