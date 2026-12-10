import pytest

import tune


def test_find_min_fitting_threshold_with_few_probes():
    calls = []

    def fits(n):
        calls.append(n)
        return n >= 23

    assert tune.find_min_fitting(fits, 0, 40) == 23
    assert len(calls) <= 8


def test_find_min_fitting_none_when_hi_fails():
    assert tune.find_min_fitting(lambda n: False, 0, 40) is None


def test_find_min_fitting_lo_when_everything_fits():
    assert tune.find_min_fitting(lambda n: True, 0, 40) == 0
    assert tune.find_min_fitting(lambda n: True, 5, 40) == 5


def test_update_env_replaces_only_target_line():
    text = "A=1\nFAST_N_CPU_MOE=40\nLONG_N_CPU_MOE=40\n"
    assert tune.update_env(text, "FAST_N_CPU_MOE", "0") == "A=1\nFAST_N_CPU_MOE=0\nLONG_N_CPU_MOE=40\n"


def test_update_env_missing_key_raises():
    with pytest.raises(KeyError):
        tune.update_env("A=1\n", "FAST_N_CPU_MOE", "3")


def test_score_is_mean_of_code_and_prose():
    recs = [{"workload": "code", "ok": True, "decode_tps": 150.0},
            {"workload": "prose", "ok": True, "decode_tps": 110.0}]
    assert tune.score(recs) == 130.0


def test_score_none_when_a_workload_failed():
    recs = [{"workload": "code", "ok": False, "decode_tps": 150.0},
            {"workload": "prose", "ok": True, "decode_tps": 110.0}]
    assert tune.score(recs) is None


def test_pick_best():
    a, b, c = {"mtp_n": 0}, {"mtp_n": 2}, {"mtp_n": 1}
    assert tune.pick_best([(a, 100.0), (b, 130.0), (c, None)]) == b
    assert tune.pick_best([(a, None)]) is None


class _FakeServer:
    def __init__(self, preset, cfg, suffix=""):
        pass

    def __enter__(self):
        self.ready = True
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize("free, expected", [(tune.MIN_FREE_MIB, True),
                                            (tune.MIN_FREE_MIB - 1, False)])
def test_fits_requires_vram_headroom(monkeypatch, free, expected):
    # A config that loads but leaves almost no VRAM crashed later when CUDA built a
    # graph for a new request shape (tool call), so "fits" demands headroom.
    monkeypatch.setattr(tune, "Server", _FakeServer)
    monkeypatch.setattr(tune, "request_ok", lambda *a, **k: True)
    monkeypatch.setattr(tune, "gpu_free_mib", lambda: free)
    cfg = {"n_cpu_moe": 4, "mtp_n": 2, "moe_cache_mib": 0}
    assert tune.fits("long", cfg) is expected


def test_fits_false_when_request_fails(monkeypatch):
    monkeypatch.setattr(tune, "Server", _FakeServer)
    monkeypatch.setattr(tune, "request_ok", lambda *a, **k: False)
    monkeypatch.setattr(tune, "gpu_free_mib", lambda: 10_000)
    assert tune.fits("long", {"n_cpu_moe": 0, "mtp_n": 0, "moe_cache_mib": 0}) is False


@pytest.mark.parametrize("free, expected", [(tune.MIN_FREE_MIB, True),
                                            (tune.MIN_FREE_MIB - 1, False)])
def test_verify_requires_vram_headroom_after_long_request(monkeypatch, free, expected):
    # Headroom is smallest after the longest prompt, so verify checks it there too.
    monkeypatch.setattr(tune, "Server", _FakeServer)
    monkeypatch.setattr(tune, "request_ok", lambda *a, **k: True)
    monkeypatch.setattr(tune, "gpu_free_mib", lambda: free)
    cfg = {"n_cpu_moe": 4, "mtp_n": 2, "moe_cache_mib": 0}
    assert tune.verify("long", cfg, 131072) is expected


def test_evaluate_scores_none_when_bench_leaves_too_little_vram(monkeypatch):
    # e.g. a --moe-cache-mib candidate sized from free VRAM right after load
    frees = iter([3000, tune.MIN_FREE_MIB - 1])  # after load, after the bench
    monkeypatch.setattr(tune, "Server", _FakeServer)
    monkeypatch.setattr(tune, "gpu_free_mib", lambda: next(frees))
    monkeypatch.setattr(tune, "read_key", lambda: "k")
    monkeypatch.setattr(tune, "bench_endpoint", lambda *a, **k: [
        {"workload": "code", "decode_tps": 100.0, "ok": True},
        {"workload": "prose", "decode_tps": 100.0, "ok": True}])
    s, free = tune.evaluate("long", {"n_cpu_moe": 4, "mtp_n": 2, "moe_cache_mib": 1000}, "v")
    assert s is None and free == 3000


def test_verify_bump_stops_at_n_layers(monkeypatch):
    seen = []
    monkeypatch.setattr(tune, "find_min_fitting", lambda f, lo, hi: tune.N_LAYERS - 1)
    monkeypatch.setattr(tune, "evaluate", lambda p, c, v: (100.0, 0))
    monkeypatch.setattr(tune, "verify", lambda p, c, ctx: seen.append(c["n_cpu_moe"]) or False)
    monkeypatch.setattr(tune, "MTP_DEPTHS", (0,))
    assert tune.tune_preset("max", 196608, "v", moe_cache=False) is None
    assert max(seen) <= tune.N_LAYERS


def test_unknown_preset_rejected():
    with pytest.raises(SystemExit):
        tune.main(["huge"])
