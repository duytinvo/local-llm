import os
import subprocess
import sys
from pathlib import Path

import pytest

import tune_mac
from router.presets import load_preset

ROOT = Path(__file__).resolve().parent.parent


def test_candidates_full_grid():
    c = tune_mac.candidates()
    assert len(c) == 12 and {"quant": "UD-IQ4_XS", "mtp_n": 2, "engram": "cpu"} in c


def test_candidates_quick():
    c = tune_mac.candidates(quick=True)
    assert len(c) == 4 and {x["mtp_n"] for x in c} == {0, 2} and {x["engram"] for x in c} == {"gpu"}


def test_model_path_finds_first_shard(tmp_path):
    (tmp_path / "Q").mkdir()
    (tmp_path / "Q/x-00001-of-00002.gguf").write_text("")
    (tmp_path / "Q/x-00002-of-00002.gguf").write_text("")
    assert tune_mac.model_path("Q", tmp_path).name == "x-00001-of-00002.gguf"


def test_model_path_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        tune_mac.model_path("Q", tmp_path)


def test_preset_updates():
    u = tune_mac.preset_updates({"quant": "UD-Q4_K_XL", "mtp_n": 1, "engram": "gpu"},
                                "models/qwen4-35b-a3b/UD-Q4_K_XL/a-00001-of-00002.gguf")
    assert u == {"MODEL": "models/qwen4-35b-a3b/UD-Q4_K_XL/a-00001-of-00002.gguf",
                 "ENGRAM": "gpu", "FAST_MTP_N": "1", "LONG_MTP_N": "1", "MAX_MTP_N": "1"}


def test_apply_overrides(tmp_path):
    f = tmp_path / "p.env"
    f.write_text("MODEL=a.gguf\nMMPROJ=m.gguf\nENGRAM=gpu\nLONG_CTX=1000\nLONG_KV=q8_0\nLONG_MTP_N=2\n")
    base = load_preset(f, "long", tmp_path)
    p = tune_mac.apply(base, {"quant": "Q", "mtp_n": 0, "engram": "cpu"}, tmp_path / "q.gguf")
    assert (p.mtp_n, p.engram, p.model, p.ctx) == (0, "cpu", tmp_path / "q.gguf", 1000)


def test_rss_mib_self():
    assert tune_mac.rss_mib(os.getpid()) > 0


def test_help_runs_standalone(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    r = subprocess.run([sys.executable, str(ROOT / "scripts/tune_mac.py"), "--help"],
                       cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "--quick" in r.stdout
