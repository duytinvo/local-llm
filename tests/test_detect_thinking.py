import detect_thinking


def test_picks_first_body_without_reasoning():
    a, b = {"x": 1}, {"y": 2}
    results = [(a, "391", "Let me think..."), (b, "391", "")]
    assert detect_thinking.pick_thinking_off(results) == b


def test_none_when_all_reason_or_empty():
    results = [({"x": 1}, "", ""), ({"y": 1}, "391", "hmm")]
    assert detect_thinking.pick_thinking_off(results) is None
