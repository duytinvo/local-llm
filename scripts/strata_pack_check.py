#!/usr/bin/env python3
"""Check that a Strata pack keeps every tensor's quant type from the source GGUF."""
import argparse
import sys
from pathlib import Path

GGUF_PY = Path(__file__).resolve().parent.parent / "llama.cpp" / "gguf-py"


def compare_types(gguf: dict[str, str], pack: dict[str, str]) -> list[str]:
    """Problems for GGUF tensors missing from, or typed differently in, the pack.

    Tensors only in the pack (MTP/draft extras) are ignored.
    """
    problems = []
    for name, gtype in gguf.items():
        if name not in pack:
            problems.append(f"{name}: missing from pack (gguf {gtype})")
        elif pack[name] != gtype:
            problems.append(f"{name}: type differs (gguf {gtype}, pack {pack[name]})")
    return problems


def gguf_types(paths: list[Path]) -> dict[str, str]:
    """Map tensor name -> quant type name across all GGUF shards."""
    sys.path.insert(0, str(GGUF_PY))
    from gguf import GGMLQuantizationType, GGUFReader

    types: dict[str, str] = {}
    for path in paths:
        reader = GGUFReader(str(path))
        for t in reader.tensors:
            types[t.name] = GGMLQuantizationType(t.tensor_type).name
    return types


def pack_types(pack_dir: Path) -> dict[str, str]:
    raise NotImplementedError("filled in Task 5")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("gguf", nargs="+", type=Path, help="GGUF shard(s)")
    ap.add_argument("--pack", type=Path, required=True, help="Strata pack directory")
    args = ap.parse_args(argv)
    gguf = gguf_types(args.gguf)
    problems = compare_types(gguf, pack_types(args.pack))
    if problems:
        print("\n".join(problems))
        return 1
    print(f"types match ({len(gguf)} tensors)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
