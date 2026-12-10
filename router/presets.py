"""Mac presets (config/presets.mac.env) and llama-server argument building."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from common import ROOT, parse_env
from router import strata

if TYPE_CHECKING:
    from router.config import RouterConfig

NAMES = ("fast", "long", "max")


class PresetError(ValueError):
    pass


@dataclass(frozen=True)
class MacPreset:
    name: str
    model: Path
    mmproj: Path
    engram: str
    ctx: int
    kv: str
    mtp_n: int


def _get(env: dict[str, str], key: str) -> str:
    val = env.get(key, "").strip()
    if not val:
        raise PresetError(f"{key} is missing or empty")
    return val


def _int(env: dict[str, str], key: str) -> int:
    raw = _get(env, key)
    try:
        val = int(raw)
    except ValueError:
        raise PresetError(f"{key}={raw!r} is not an integer") from None
    if val < 0:
        raise PresetError(f"{key}={val} must be non-negative")
    return val


def _path(raw: str, root: Path) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else Path(root) / p


def load_preset(path: Path, name: str, root: Path = ROOT) -> MacPreset:
    if name not in NAMES:
        raise PresetError(f"unknown preset {name!r}; expected one of {', '.join(NAMES)}")
    env = parse_env(Path(path).read_text())
    pre = name.upper()
    engram = _get(env, "ENGRAM")
    if engram not in ("gpu", "cpu"):
        raise PresetError(f"ENGRAM={engram!r} must be 'gpu' or 'cpu'")
    return MacPreset(
        name=name,
        model=_path(_get(env, "MODEL"), root),
        mmproj=_path(_get(env, "MMPROJ"), root),
        engram=engram,
        ctx=_int(env, f"{pre}_CTX"),
        kv=_get(env, f"{pre}_KV"),
        mtp_n=_int(env, f"{pre}_MTP_N"),
    )


def build_args(p: MacPreset, port: int, key_file: Path) -> list[str]:
    a = [
        "-m", str(p.model), "--mmproj", str(p.mmproj),
        "-ngl", "99", "-c", str(p.ctx), "-ctk", p.kv, "-ctv", p.kv,
        "-fa", "on", "--jinja",
        "--temp", "1.0", "--top-p", "0.95", "--top-k", "20", "--min-p", "0.0",
        "--host", "127.0.0.1", "--port", str(port),
        "--api-key-file", str(key_file), "--metrics",
    ]
    if p.mtp_n > 0:
        a += ["--spec-type", "draft-mtp", "--spec-draft-n-max", str(p.mtp_n)]
    if p.engram == "cpu":
        a += ["-ot", "per_layer_token_embd=CPU", "-lm", "none"]
    # Keep large tensors (the engram table) resident: llama.cpp's default lazy-mode
    # (auto) reads tensors over 4 GiB from disk on demand.
    a += ["--lazy-mode", "off"]
    return a


def check_files(p: MacPreset, cfg: "RouterConfig", key: bool = True) -> MacPreset:
    """Raise FileNotFoundError naming the first missing file the local server needs."""
    files = [("llama-server", cfg.llama_server), ("model file", p.model),
             ("mmproj file", p.mmproj)]
    if key:
        files.append(("API key file", cfg.key_file))
    for what, path in files:
        if not path.is_file():
            raise FileNotFoundError(f"{what} not found: {path}")
    return p


def download_spec(p: MacPreset, models_dir: Path = ROOT / "models" / "qwen4-35b-a3b"
                  ) -> tuple[str, str]:
    """(quant, mmproj file name) for scripts/download.sh, from the preset's paths.

    The model must be models_dir/<quant>/<file>.gguf and the mmproj models_dir/<file>,
    which is where download.sh puts them."""
    models_dir = Path(models_dir)
    if p.model.parent.parent != models_dir:
        raise PresetError(f"MODEL {p.model} is not in {models_dir}/<quant>/")
    if p.mmproj.parent != models_dir:
        raise PresetError(f"MMPROJ {p.mmproj} is not in {models_dir}/")
    return p.model.parent.name, p.mmproj.name


def local_problem(cfg: "RouterConfig") -> str | None:
    """Why the local server could not start right now (bad preset or missing files),
    or None. Never raises; the API key is reported separately. With Strata as the
    engine, a Strata problem is reported first (llama.cpp would take over), followed by
    a llama.cpp problem if there is one (then the fallback would fail too)."""
    try:
        check_files(load_preset(cfg.presets_file, cfg.local_preset), cfg, key=False)
        llama = None
    except (OSError, ValueError) as e:
        llama = str(e)
    if cfg.local_engine == "strata":
        problem = strata.profile_problem(cfg)
        if problem:
            problem = f"{problem} (falls back to llama.cpp)"
            return f"{problem}; llama.cpp: {llama}" if llama else problem
    return llama


def main(argv: list[str] | None = None) -> int:
    """python -m router.presets download-spec [PRESETS_FILE]: print "<quant> <mmproj>"
    for the preset's model (used by scripts/setup_mac.sh)."""
    import argparse
    import sys

    ap = argparse.ArgumentParser(prog="python -m router.presets")
    ap.add_argument("command", choices=["download-spec"])
    ap.add_argument("presets_file", nargs="?", type=Path,
                    default=ROOT / "config" / "presets.mac.env")
    args = ap.parse_args(argv)
    try:
        # The model and mmproj are shared by all presets; any name loads them.
        quant, mmproj = download_spec(load_preset(args.presets_file, NAMES[0]))
    except (OSError, ValueError) as e:
        print(f"{args.presets_file}: {e}", file=sys.stderr)
        return 1
    print(quant, mmproj)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
