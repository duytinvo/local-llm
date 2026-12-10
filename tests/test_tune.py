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
