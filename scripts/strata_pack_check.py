#!/usr/bin/env python3
"""Check that a Strata pack keeps every tensor's quant type from the source GGUF.

A pack (terminal/tools/iq_pack.py) is a directory with index.txt, dense.bin, native_experts.txt and the trunk-view
GGUF it was packed from (terminal/tools/qwen4_split_gguf.py; named in index.txt's first line). The engine reads:
  * index.txt rows of kind 0 natively from the trunk GGUF, in the trunk's type;
  * the other index.txt rows from dense.bin, in the form their kind names (KIND_TYPES);
  * the routed experts from the trunk GGUF, in the types native_experts.txt lists per layer.
The trunk view splits llama.cpp's merged tensors (SPLITS); pack_types maps the parts back to the source names.
Left out of the comparison, and said so: the MTP block (packed separately as the drafter) and the PLE table
(read from the source GGUF itself with --ple-gguf).
Accepted, and listed (spec "Accepted pack differences", user decision 2026-12-10): exactly the ACCEPTED
(name pattern, GGUF type -> pack type) pairs that Strata v0.2.29's packer cannot avoid. Any other difference fails.

Exit codes: 0 types match, 1 types differ, 2 error (unreadable input, gguf-py missing, shard conflict).
"""
import argparse
import re
import sys
from pathlib import Path

GGUF_PY = Path(__file__).resolve().parent.parent / "llama.cpp" / "gguf-py"

NATIVE_KIND = "0"
KIND_TYPES = {"2": "F32", "3": "F16", "4": "BF16", "5": "F16"}   # 3: stored F32, narrowed to F16 by the loader
# merged source tensor -> its parts in the trunk view (qwen4_split_gguf.py merged_splits)
SPLITS = {
    "attn_qkv_gate.weight": ("attn_qkv.weight", "attn_gate.weight"),
    "ssm_beta_alpha.weight": ("ssm_beta.weight", "ssm_alpha.weight"),
    "hc_attn_down_inject.weight": ("hc_attn_down.weight", "hc_attn_inject.weight"),
    "hc_ffn_down_inject.weight": ("hc_ffn_down.weight", "hc_ffn_inject.weight"),
}
EXPERT_ROLES = ("gate", "up", "down")
# (tensor-name pattern, GGUF type, pack type) the spec accepts as matched
ACCEPTED = (
    (re.compile(r"^blk\.\d+\.ffn_gate_inp(_shexp)?\.weight$"), "F32", "BF16"),     # routers: values BF16-exact
    (re.compile(r"^blk\.\d+\.hc_(attn|ffn)_down_inject\.weight$"), "Q8_0", "BF16"),
    (re.compile(r"^blk\.\d+\.hc_(attn|ffn)_up\.weight$"), "Q6_K", "BF16"),     # UD-IQ4_XS
    (re.compile(r"^blk\.\d+\.hc_(attn|ffn)_up\.weight$"), "Q8_0", "BF16"),     # UD-IQ3_XXS
    (re.compile(r"^blk\.\d+\.ssm_beta_alpha\.weight$"), "Q8_0", "BF16"),
    (re.compile(r"^output_hc_(down|up)\.weight$"), "Q8_0", "BF16"),
)
PLE_TABLE = "per_layer_token_embd.weight"
BLK = re.compile(r"^blk\.(\d+)\.(.+)$")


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


def is_accepted(name: str, gguf_type: str, pack_type: str) -> bool:
    return any(pat.match(name) and (gguf_type, pack_type) == (src, dst) for pat, src, dst in ACCEPTED)


def accepted_differences(gguf: dict[str, str], pack: dict[str, str]) -> list[str]:
    """Names whose type differs between GGUF and pack in one of the ACCEPTED ways."""
    return [n for n, t in gguf.items() if n in pack and pack[n] != t and is_accepted(n, t, pack[n])]


def _gguf_api():
    """(GGUFReader, ggml type number -> name) from llama.cpp's gguf-py."""
    if str(GGUF_PY) not in sys.path:
        sys.path.insert(0, str(GGUF_PY))
    from gguf import GGMLQuantizationType, GGUFReader

    return GGUFReader, lambda n: GGMLQuantizationType(n).name


def ggml_type_name(n: int) -> str:
    return _gguf_api()[1](n)


def gguf_types(paths: list[Path]) -> dict[str, str]:
    """Map tensor name -> quant type name across all GGUF shards.

    Raises ValueError when a name appears in two shards with different types.
    """
    reader_cls, type_name = _gguf_api()
    types: dict[str, str] = {}
    where: dict[str, Path] = {}
    conflicts = []
    for path in paths:
        for t in reader_cls(str(path)).tensors:
            ttype = type_name(t.tensor_type)
            if t.name in types and types[t.name] != ttype:
                conflicts.append(f"{t.name}: {types[t.name]} in {where[t.name]} but {ttype} in {path}")
                continue
            types[t.name], where[t.name] = ttype, path
    if conflicts:
        raise ValueError("tensors typed differently in two shards:\n" + "\n".join(conflicts))
    return types


def _trunk_name(index_text: str) -> str:
    m = re.search(r" from (\S+)\s*$", index_text.splitlines()[0]) if index_text else None
    if not m:
        raise ValueError("index.txt's first line does not name the GGUF the pack was made from")
    return m.group(1)


def _index_types(index_text: str, trunk: dict[str, str]) -> dict[str, str]:
    types = {}
    for line in index_text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name, _, kind = line.split()[:3]
        if kind == NATIVE_KIND:
            if name not in trunk:
                raise ValueError(f"{name}: served natively by the pack, but not in its trunk GGUF")
            types[name] = trunk[name]
        elif kind in KIND_TYPES:
            types[name] = KIND_TYPES[kind]
        else:
            raise ValueError(f"{name}: unknown index.txt kind {kind}")
    return types


def _expert_types(experts_text: str) -> dict[str, str]:
    types = {}
    for line in experts_text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        layer, gu, d = line.split()[:3]
        for role, t in zip(EXPERT_ROLES, (gu, gu, d)):
            types[f"blk.{layer}.ffn_{role}_exps.weight"] = ggml_type_name(int(t))
    return types


def _merge_splits(types: dict[str, str]) -> dict[str, str]:
    """Trunk-view parts -> the merged source name; parts of different types give a 'A+B' type that matches nothing."""
    out = dict(types)
    for name in types:
        m = BLK.match(name)
        if not m:
            continue
        for merged, parts in SPLITS.items():
            if m.group(2) != parts[0]:
                continue
            names = [f"blk.{m.group(1)}.{p}" for p in parts]
            if not all(n in out for n in names):
                continue
            kinds = sorted({out.pop(n) for n in names})
            out[f"blk.{m.group(1)}.{merged}"] = "+".join(kinds)
    return out


def pack_types(pack_dir: Path) -> dict[str, str]:
    """Map source tensor name -> the type the engine reads it in from this pack."""
    pack_dir = Path(pack_dir)
    index_text = (pack_dir / "index.txt").read_text(encoding="utf-8")
    trunk = gguf_types([pack_dir / _trunk_name(index_text)])
    types = _index_types(index_text, trunk)
    types.update(_expert_types((pack_dir / "native_experts.txt").read_text(encoding="utf-8")))
    return _merge_splits(types)


def not_packed(gguf: dict[str, str], pack: dict[str, str]) -> list[str]:
    """GGUF tensors the pack leaves out by design: the PLE table, and the MTP block - a layer past the pack's last
    one that holds nextn.* tensors."""
    pack_layers = [int(m.group(1)) for m in map(BLK.match, pack) if m]
    last = max(pack_layers, default=-1)
    mtp_layers = {int(m.group(1)) for m in map(BLK.match, gguf)
                  if m and int(m.group(1)) > last and m.group(2).startswith("nextn.")}
    return [n for n in gguf
            if n == PLE_TABLE or ((m := BLK.match(n)) and int(m.group(1)) in mtp_layers)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("gguf", nargs="+", type=Path, help="GGUF shard(s)")
    ap.add_argument("--pack", type=Path, required=True, help="Strata pack directory")
    args = ap.parse_args(argv)
    try:
        gguf = gguf_types(args.gguf)
        pack = pack_types(args.pack)
    except (OSError, ValueError, ImportError) as e:
        print(f"error: {e}")
        return 2
    if not gguf:
        print("error: the GGUF shards hold no tensors; nothing to compare")
        return 2
    skipped = not_packed(gguf, pack)
    if skipped:
        layers = sorted({m.group(1) for m in map(BLK.match, skipped) if m})
        print(f"not compared ({len(skipped)} tensors, by design): "
              + ", ".join([f"MTP block blk.{layer}.* (packed as the drafter)" for layer in layers]
                          + ([f"{PLE_TABLE} (read from the source GGUF)"] if PLE_TABLE in skipped else [])))
    skipped_set = set(skipped)
    compared = {n: t for n, t in gguf.items() if n not in skipped_set}
    accepted = accepted_differences(compared, pack)
    for n in accepted:
        print(f"accepted: {n} (gguf {compared[n]}, pack {pack[n]})")
    accepted_set = set(accepted)
    problems = compare_types({n: t for n, t in compared.items() if n not in accepted_set}, pack)
    if problems:
        print("\n".join(problems))
        print(f"{len(problems)} of {len(compared)} tensors differ ({len(accepted)} accepted differences)")
        return 1
    print(f"types match ({len(compared)} tensors; {len(accepted)} accepted differences)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
