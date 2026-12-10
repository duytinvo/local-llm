import re
from pathlib import Path

import pytest

from router.config import load_config
from router.presets import PresetError, build_args, download_spec, load_preset
from router import presets as presets_mod

P = ("MODEL=models/q/m-00001-of-00002.gguf\nMMPROJ=models/q/mmproj-F16.gguf\nENGRAM=cpu\n"
     "FAST_CTX=32768\nFAST_KV=q8_0\nFAST_MTP_N=0\n"
     "LONG_CTX=131072\nLONG_KV=q8_0\nLONG_MTP_N=2\n"
     "MAX_CTX=196608\nMAX_KV=q8_0\nMAX_MTP_N=1\n")


def test_load_preset_long(tmp_path):
    f = tmp_path / "p.env"; f.write_text(P)
    p = load_preset(f, "long", root=tmp_path)
    assert (p.ctx, p.kv, p.mtp_n, p.engram) == (131072, "q8_0", 2, "cpu")
    assert p.model == tmp_path / "models/q/m-00001-of-00002.gguf"


def test_build_args_mtp_and_engram_cpu(tmp_path):
    f = tmp_path / "p.env"; f.write_text(P)
    a = build_args(load_preset(f, "long", root=tmp_path), 8081, Path("/k"))
    assert a[a.index("-c") + 1] == "131072" and a[a.index("--port") + 1] == "8081"
    assert a[a.index("--host") + 1] == "127.0.0.1"
    assert a[a.index("--spec-type") + 1] == "draft-mtp" and a[a.index("--spec-draft-n-max") + 1] == "2"
    assert a[a.index("-ot") + 1] == "per_layer_token_embd=CPU" and a[a.index("-lm") + 1] == "none"
    assert "--no-mmap" not in a
    for flag in ("-ngl", "-fa", "--jinja", "--metrics", "--api-key-file", "--mmproj"):
        assert flag in a


def test_build_args_fast_gpu_no_mtp(tmp_path):
    f = tmp_path / "p.env"; f.write_text(P.replace("ENGRAM=cpu", "ENGRAM=gpu"))
    a = build_args(load_preset(f, "fast", root=tmp_path), 8081, Path("/k"))
    assert "--spec-type" not in a and "-ot" not in a and "-lm" not in a and "--no-mmap" not in a


@pytest.mark.parametrize("engram", ["gpu", "cpu"])
def test_build_args_keeps_large_tensors_resident(tmp_path, engram):
    f = tmp_path / "p.env"; f.write_text(P.replace("ENGRAM=cpu", f"ENGRAM={engram}"))
    a = build_args(load_preset(f, "max", root=tmp_path), 8081, Path("/k"))
    assert a[a.index("--lazy-mode") + 1] == "off"


def test_download_spec(tmp_path):
    f = tmp_path / "p.env"
    f.write_text(P.replace("models/q/m-", "models/q/UD-Q4_K_XL/m-"))
    p = load_preset(f, "fast", root=tmp_path)
    assert download_spec(p, tmp_path / "models/q") == ("UD-Q4_K_XL", "mmproj-F16.gguf")
    with pytest.raises(PresetError, match="MODEL"):
        download_spec(p, tmp_path / "elsewhere")


def test_download_spec_cli_matches_committed_preset(capsys):
    assert presets_mod.main(["download-spec"]) == 0
    quant, mmproj = capsys.readouterr().out.split()
    c = load_config(local_file=Path("/nonexistent"), environ={})
    p = load_preset(c.presets_file, c.local_preset)
    assert p.model.parent.name == quant and p.mmproj.name == mmproj


def test_download_spec_cli_bad_file(tmp_path, capsys):
    assert presets_mod.main(["download-spec", str(tmp_path / "missing.env")]) == 1
    assert "missing.env" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["LONG_CTX=-1", "ENGRAM=ram", "LONG_KV="])
def test_load_preset_rejects(tmp_path, bad):
    key = bad.split("=")[0]
    f = tmp_path / "p.env"; f.write_text(re.sub(rf"^{key}=.*$", bad, P, flags=re.M))
    with pytest.raises(PresetError, match=key):
        load_preset(f, "long", root=tmp_path)


def test_unknown_preset_name(tmp_path):
    f = tmp_path / "p.env"; f.write_text(P)
    with pytest.raises(PresetError, match="huge"):
        load_preset(f, "huge", root=tmp_path)


def test_config_precedence_and_url_normalisation(tmp_path):
    (tmp_path / "r.env").write_text("IDLE_TIMEOUT_S=600\nLOCAL_PRESET=long\n")
    (tmp_path / "r.local.env").write_text("REMOTE_URL=https://box.tail.ts.net/v1/\nLOCAL_PRESET=max\n")
    c = load_config(tmp_path / "r.env", tmp_path / "r.local.env", {"IDLE_TIMEOUT_S": "30"})
    assert c.remote_url == "https://box.tail.ts.net"
    assert (c.local_preset, c.idle_timeout_s, c.router_port, c.local_port) == ("max", 30.0, 8080, 8081)


def test_config_missing_files_gives_defaults(tmp_path):
    c = load_config(tmp_path / "none", tmp_path / "none2", {})
    assert c.remote_url == "" and c.health_interval_s == 5 and c.local_ready_timeout_s == 180
    assert c.local_preset == "max"  # same as config/router.env
    assert c.health_up_confirm == 3 and c.local_drain_timeout_s == 600


def test_committed_router_env_matches_code_defaults(tmp_path):
    committed = load_config(local_file=tmp_path / "none", environ={})
    defaults = load_config(tmp_path / "none", tmp_path / "none2", {})
    assert committed == defaults


def test_committed_files_load(tmp_path):
    c = load_config(local_file=tmp_path / "none", environ={})
    assert c.remote_url == "" and c.local_preset == "max"
    p = load_preset(c.presets_file, c.local_preset)
    assert p.ctx == 196608


def test_engine_defaults(tmp_path):
    cfg = load_config(env_file=tmp_path / "none", local_file=tmp_path / "none2", environ={})
    assert cfg.local_engine == "strata"
    assert cfg.strata_bin == Path.home() / ".local/bin/strata"
    assert cfg.strata_profile.name == "strata.mac.json"
    assert cfg.strata_ready_timeout_s == 300.0


def test_engine_from_env_and_unknown_rejected(tmp_path):
    env = {"LOCAL_ENGINE": "llama.cpp", "STRATA_BIN": "/x/strata",
           "STRATA_PROFILE": "/x/p.json", "STRATA_READY_TIMEOUT_S": "60"}
    cfg = load_config(env_file=tmp_path / "n", local_file=tmp_path / "n2", environ=env)
    assert (cfg.local_engine, cfg.strata_bin, cfg.strata_profile, cfg.strata_ready_timeout_s) == \
        ("llama.cpp", Path("/x/strata"), Path("/x/p.json"), 60.0)
    with pytest.raises(ValueError, match="LOCAL_ENGINE"):
        load_config(env_file=tmp_path / "n", local_file=tmp_path / "n2", environ={"LOCAL_ENGINE": "vllm"})
