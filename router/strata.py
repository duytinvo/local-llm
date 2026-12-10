"""Strata profile: a key-free copy of Strata's own launch config, and the check that it can start."""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

from common import read_key
from router.local_server import LocalServerError

if TYPE_CHECKING:
    from router.config import RouterConfig

DEFAULT_STATE_DIR = Path.home() / ".local/state/strata/launch"
MMPROJ_REPO = "unsloth/Qwen4-35B-A3B-GGUF"
MMPROJ_BF16 = ("mmproj-BF16.gguf", 902_822_144,
               "db3ccef727493272bd338ca87a3e186caaf5fe442118de1c561f7e07ac15a70e")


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
    try:
        prof = json.loads(Path(cfg.strata_profile).read_text())
    except (OSError, ValueError):
        prof = None
    if not isinstance(prof, dict):
        return f"Strata profile is unreadable: {cfg.strata_profile}"
    if not prof.get("strata_version"):
        return (f"Strata profile has no strata_version: {cfg.strata_profile} "
                "(run scripts/setup_mac.sh)")
    have = installed_version(cfg.strata_bin)
    if have is not None and prof["strata_version"] != have:  # unknown install: no comparison
        return (f"Strata profile is for {prof['strata_version']}, "
                f"installed is {have} (run scripts/setup_mac.sh)")
    missing = _missing_path(prof)
    return f"Strata profile path does not exist: {missing}" if missing else None


def write_run_profile(profile: Path, ctx: int, dest: Path) -> Path:
    """Copy the profile to dest (0600) with every --max-context value in its lists set to ctx
    and no key-like field. ProfileError if no list holds --max-context."""
    try:
        cfg = json.loads(Path(profile).read_text())
    except (OSError, ValueError) as e:
        raise ProfileError(f"cannot read Strata profile {profile}: {e}") from None
    if not isinstance(cfg, dict):
        raise ProfileError(f"Strata profile {profile} is not a JSON object")
    cfg = {k: v for k, v in cfg.items() if "key" not in k.lower()}  # defence in depth
    replaced = 0
    for v in cfg.values():
        if isinstance(v, list):
            for i in range(len(v) - 1):
                if v[i] == "--max-context":
                    v[i + 1] = str(ctx)
                    replaced += 1
    if not replaced:
        raise ProfileError(f"Strata profile {profile} has no --max-context to set "
                           "(run scripts/setup_mac.sh)")
    _write_private(dest, json.dumps(cfg, indent=2) + "\n")
    return Path(dest)


def build_cmd(strata_bin: Path, run_profile: Path, port: int) -> list[str]:
    """The Strata command line: no key (that goes in the environment), localhost only."""
    return [str(strata_bin), "serve", "--profile", str(run_profile),
            "--host", "127.0.0.1", "--port", str(port)]


def strata_env(key_file: Path) -> dict[str, str]:
    """Strata's environment, read at each start. A missing key is not an engine failure."""
    try:
        key = read_key(key_file)
    except FileNotFoundError:
        raise LocalServerError(f"API key file not found: {key_file}") from None
    except OSError as e:
        raise LocalServerError(f"cannot read API key file {key_file}: {e.strerror or e}") from None
    if not key:
        raise LocalServerError(f"API key file is empty: {key_file}")
    return {"STRATA_API_KEY": key}


def is_loaded(base_url: str) -> bool:
    """True only when /health returns 200 and its JSON says "loaded": true."""
    try:
        with urllib.request.urlopen(f"{base_url}/health", timeout=2) as r:
            return r.status == 200 and json.loads(r.read()).get("loaded") is True
    except Exception:  # any failure (refused, truncated, bad status, bad JSON): not ready
        return False


def _mmproj_problem(path: Path) -> str | None:
    """Why `path` is not the expected mmproj (checks size, then SHA-256 in chunks), or None."""
    import hashlib

    _, size, sha = MMPROJ_BF16
    if not path.is_file():
        return f"{path} is missing"
    if path.stat().st_size != size:
        return f"{path} has {path.stat().st_size} bytes, expected {size}"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != sha:
        return f"{path} has the wrong SHA-256 (delete it and retry)"
    return None


def fetch_mmproj(model_dir: Path) -> int:
    name = MMPROJ_BF16[0]
    target = Path(model_dir) / name
    if target.exists():
        problem = _mmproj_problem(target)
        if problem:
            print(f"{problem}; delete it to re-download: rm '{target}'", file=sys.stderr)
            return 1
        print(f"{target} is already present")
        return 0
    os.environ["HF_HUB_DISABLE_XET"] = "1"  # Xet stalled on this network
    from huggingface_hub import hf_hub_download

    Path(model_dir).mkdir(parents=True, exist_ok=True)
    hf_hub_download(repo_id=MMPROJ_REPO, filename=name, local_dir=str(model_dir))
    problem = _mmproj_problem(target)
    if problem:
        target.unlink(missing_ok=True)  # so the next run downloads again
        print(f"{problem}; removed it, run again to retry", file=sys.stderr)
        return 1
    print(f"fetched {target}")
    return 0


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
    f = sub.add_parser("fetch-mmproj")
    f.add_argument("model_dir", type=Path)
    args = ap.parse_args(argv)

    if args.cmd == "fetch-mmproj":
        return fetch_mmproj(args.model_dir)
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
