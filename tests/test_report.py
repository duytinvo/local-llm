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
    assert "## desk" in md
    assert "| llama.cpp abc | fast | mtp_n=2 n_cpu_moe=0 | code | 150.2 | 2500.0 | 0.4 | ✓ |" in md


def test_render_markdown_none_and_failure():
    md = report.render_markdown([{**REC, "decode_tps": None, "ok": False}])
    assert "| — |" in md and "✗" in md


def test_render_markdown_notes_mac_preset():
    md = report.render_markdown([])
    assert "measured on the `long` preset" in md and "router default is `max`" in md


def _run(machine, engine, version, preset, config, ts, values):
    """Records for one run: values maps workload -> (decode, prefill, ttft)."""
    return [dict(machine=machine, engine=engine, engine_version=version, preset=preset,
                 config=config, workload=w, decode_tps=d, prefill_tps=p, ttft_s=t,
                 ok=True, ts=ts)
            for w, (d, p, t) in values.items()]


FULL = {"code": (110.8, 500.0, 0.14), "prose": (107.9, 450.0, 0.23),
        "tool": (179.1, 900.0, 0.19), "long32k": (127.9, 3365.2, 9.2),
        "long100k": (120.4, 3219.4, 30.0)}


def test_render_groups_by_machine_with_a_section_each():
    md = report.render_markdown(
        _run("mac", "strata-metal", "0.1.77", "long", {"kv": "int8"}, "2026-12-10T09:39:22", FULL)
        + _run("box", "llama.cpp", "abc", "long", {"mtp": 2}, "2026-12-10T00:43:20", FULL))
    assert md.index("## box") < md.index("## mac")
    mac = md[md.index("## mac"):]
    assert "## box" not in mac
    assert "| mac |" not in md  # the machine is the section, not a column


def test_summary_puts_workloads_in_rows_and_runs_in_columns():
    md = report.render_markdown(
        _run("mac", "strata-metal", "0.1.77", "long", {"kv": "int8"}, "2026-12-10T09:39:22", FULL)
        + _run("mac", "llama.cpp-metal", "f7c", "long", {"kv": "q8_0"}, "2026-12-09T23:46:20",
               {"code": (90.5, 460.8, 0.156), "prose": (78.4, 418.1, 0.151),
                "tool": (138.5, 917.9, 0.207), "long32k": (113.7, 1581.6, 19.539),
                "long100k": (84.4, 1169.2, 82.486)}))
    assert ("| workload | strata-metal 0.1.77 · long · Dec 10 09:39 | "
            "llama.cpp-metal f7c · long · Dec 9 23:46 |") in md
    assert "| code | 110.8 / 0.14 s | 90.5 / 0.16 s |" in md
    assert "| tool call | 179.1 / 0.19 s | 138.5 / 0.21 s |" in md
    assert ("| ~32K-token document | 127.9 / 9.2 s (3,365 tok/s read) | "
            "113.7 / 19.5 s (1,582 tok/s read) |") in md
    assert "| ~100K-token document | 120.4 / 30.0 s (3,219 tok/s read) |" in md


def test_summary_skips_partial_runs_but_details_keep_them():
    partial = _run("mac", "llama.cpp-metal", "f7c", "long", {"mtp_n": 0}, "2026-12-09T23:00:00",
                   {"code": (88.2, 589.5, 0.124), "prose": (87.6, 513.9, 0.119)})
    md = report.render_markdown(
        _run("mac", "strata-metal", "0.1.77", "long", {"kv": "int8"}, "2026-12-10T09:39:22", FULL)
        + partial)
    summary = md[md.index("### Summary"):md.index("### All results")]
    assert "Dec 9 23:00" not in summary
    assert "| llama.cpp-metal f7c | long | mtp_n=0 | code | 88.2 | 589.5 | 0.124 | ✓ |" in md


def test_summary_marks_missing_and_failed_workloads():
    vals = dict(FULL)
    del vals["long100k"]
    recs = _run("box", "llama.cpp", "abc", "fast", {"ctx": 32768}, "2026-12-10T00:44:25", vals)
    recs[0]["ok"] = False
    md = report.render_markdown(recs)
    assert "| code | ✗ |" in md
    assert "| ~100K-token document | — |" in md


def test_summary_lists_each_column_config():
    md = report.render_markdown(
        _run("mac", "strata-metal", "0.1.77", "long", {"kv": "int8"}, "2026-12-10T09:39:22", FULL))
    assert "- strata-metal 0.1.77 · long · Dec 10 09:39: kv=int8" in md


def test_cell_passing_row_without_decode_shows_dash_not_failure():
    # Ollama sends a tool call as one chunk: no decode span to time, but the run passed.
    r = {"workload": "tool", "ok": True, "decode_tps": None, "ttft_s": 0.393, "prefill_tps": 476.8}
    assert report._cell(r) == "— / 0.39 s"


def test_cell_failed_row_is_still_marked():
    r = {"workload": "tool", "ok": False, "decode_tps": None, "ttft_s": None}
    assert report._cell(r) == "✗"


def test_latest_records_ignores_measured_memory_in_config():
    # Memory peaks are measurements stored in config (strata_eval, engine_compare); a re-run
    # with different peaks replaces the earlier row instead of adding a second one.
    a = {**REC, "config": {"mtp_n": 2, "peak_rss_mib": 100, "peak_vram_mib": 1, "own_swap_mib": 0,
                           "system_swap_growth_mib": 0}, "ts": "t0"}
    b = {**REC, "config": {"mtp_n": 2, "peak_rss_mib": 105, "peak_vram_mib": 2, "own_swap_mib": 1,
                           "system_swap_growth_mib": 3}, "ts": "t1"}
    c = {**REC, "config": {"mtp_n": 2, "rss_mib": 1, "vram_mib": 2, "swap_growth_mib": 0,
                           "proc_swap_mib": 0}, "ts": "t2"}
    d = {**REC, "config": {"mtp_n": 2, "rss_mib": 9, "vram_mib": 8, "swap_growth_mib": 7,
                           "proc_swap_mib": 6}, "ts": "t3"}
    assert report.latest_records([a, b]) == [b]
    assert report.latest_records([c, d]) == [d]
