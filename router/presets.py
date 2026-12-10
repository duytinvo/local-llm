"""Mac presets (config/presets.mac.env) and llama-server argument building."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from common import ROOT, parse_env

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


def local_problem(cfg: "RouterConfig") -> str | None:
    """Why the local server could not start right now (bad preset or missing files),
    or None. Never raises; the API key is reported separately."""
    try:
        check_files(load_preset(cfg.presets_file, cfg.local_preset), cfg, key=False)
    except (OSError, ValueError) as e:
        return str(e)
    return None
