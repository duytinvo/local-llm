from bench import report

REC = dict(
    machine="desk", engine="llama.cpp", engine_version="abc", preset="fast",
    config={"mtp_n": 2, "n_cpu_moe": 0}, workload="code",
    decode_tps=150.2, prefill_tps=2500.0, ttft_s=0.4, ok=True, ts="t1",
)


def test_latest_records_keeps_last_per_key():
    older = {**REC, "decode_tps": 1.0, "ts": "t0"}
    assert report.latest_records([older, REC]) == [REC]


def test_latest_records_keeps_distinct_configs():
    other = {**REC, "config": {"mtp_n": 0, "n_cpu_moe": 0}}
    assert len(report.latest_records([REC, other])) == 2


def test_render_markdown_row():
    md = report.render_markdown([REC])
    assert "| desk | llama.cpp abc | fast | mtp_n=2 n_cpu_moe=0 | code | 150.2 | 2500.0 | 0.4 | ✓ |" in md


def test_render_markdown_none_and_failure():
    md = report.render_markdown([{**REC, "decode_tps": None, "ok": False}])
    assert "| — |" in md and "✗" in md


def test_render_markdown_notes_mac_preset():
    md = report.render_markdown([])
    assert "measured on the `long` preset" in md and "router default is `max`" in md
