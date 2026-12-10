"""Strata profile: a key-free copy of Strata's own launch config, and the check that it can start."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from router.config import RouterConfig

DEFAULT_STATE_DIR = Path.home() / ".local/state/strata/launch"


class ProfileError(ValueError):
    pass


def installed_version(strata_bin: Path) -> str | None:
    p = Path(strata_bin).resolve()
    parts = p.parts
    if len(parts) >= 4 and parts[-1] == "strata" and parts[-2] == "bin" and parts[-4] == "terminal":
        return parts[-3]
    return None


def _launch_files(state_dir: Path) -> list[Path]:
    return [p for p in Path(state_dir).glob("*.json") if not p.name.endswith(".choices.json")]


def _load(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def find_launch_config(state_dir: Path, model_dir: Path) -> Path:
    want = Path(model_dir).resolve()
    hits = []
    for p in _launch_files(state_dir):
        own = _load(p).get("own_gguf_dir")
        if isinstance(own, str) and own and Path(own).resolve() == want:
            hits.append(p)
    if not hits:
        raise ProfileError(f"no Strata launch config in {state_dir} for model dir {want}")
    return max(hits, key=lambda p: p.stat().st_mtime)


def _missing_path(cfg: dict) -> str | None:
    paths = [a for a in cfg.get("args", []) if isinstance(a, str) and a.startswith("/")]
    paths += [cfg[k] for k in ("tokenizer", "cwd") if isinstance(cfg.get(k), str) and cfg[k]]
    for p in paths:
        if not Path(p).exists():
            return p
    return None


def _write_private(path: Path, text: str, mode: int = 0o600) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w") as f:
            fd = -1
            f.write(text)
    finally:
        if fd != -1:
            os.close(fd)


def _replace_private(path: Path, text: str, mode: int) -> None:
    """Write text to a temp file beside path (created with mode), then rename over it."""
    tmp = path.with_name(f".{path.name}.tmp{os.getpid()}")
    try:
        _write_private(tmp, text, mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def generate_profile(src: Path, dest: Path, version: str) -> dict:
    try:
        cfg = json.loads(Path(src).read_text())
    except (OSError, ValueError) as e:
        raise ProfileError(f"cannot read launch config {src}: {e}") from None
    if not isinstance(cfg, dict):
        raise ProfileError(f"launch config {src} is not a JSON object")
    cfg = {k: v for k, v in cfg.items() if "key" not in k.lower() and k != "port"}
    cfg["host"] = "127.0.0.1"
    cfg["strata_version"] = version
    missing = _missing_path(cfg)
    if missing:
        raise ProfileError(f"path in launch config does not exist: {missing}")
    _write_private(dest, json.dumps(cfg, indent=2) + "\n")
    return cfg


def scrub_launch_keys(state_dir: Path) -> list[Path]:
    changed = []
    for p in sorted(_launch_files(state_dir)):
        cfg = _load(p)
        if not cfg.get("api_key"):
            continue
        del cfg["api_key"]
        _replace_private(p, json.dumps(cfg, indent=2) + "\n", p.stat().st_mode & 0o777)
        changed.append(p)
    return changed


def profile_problem(cfg: RouterConfig) -> str | None:
    if not Path(cfg.strata_bin).exists():
        return f"strata not found: {cfg.strata_bin}"
    if not Path(cfg.strata_profile).is_file():
        return f"Strata profile not found: {cfg.strata_profile} (run scripts/setup_mac.sh)"
    prof = _load(cfg.strata_profile)
    have = installed_version(cfg.strata_bin)
    if have is not None and prof.get("strata_version") != have:
        return (f"Strata profile is for {prof.get('strata_version')}, "
                f"installed is {have} (run scripts/setup_mac.sh)")
    missing = _missing_path(prof)
    return f"Strata profile path does not exist: {missing}" if missing else None


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m router.strata")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    g.add_argument("--model-dir", type=Path, required=True)
    g.add_argument("--out", type=Path)
    s = sub.add_parser("scrub-keys")
    s.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    sub.add_parser("check")
    args = ap.parse_args(argv)

    from router.config import load_config
    if args.cmd == "check":
        problem = profile_problem(load_config())
        if problem:
            print(problem)
            return 1
        return 0
    if args.cmd == "scrub-keys":
        for p in scrub_launch_keys(args.state_dir):
            print(p)
        return 0
    cfg = load_config()
    try:
        version = installed_version(cfg.strata_bin)
        if version is None:
            raise ProfileError(f"cannot read the Strata version from {cfg.strata_bin}")
        src = find_launch_config(args.state_dir, args.model_dir)
        generate_profile(src, args.out or cfg.strata_profile, version)
    except ProfileError as e:
        print(e, file=sys.stderr)
        return 1
    print(version)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
