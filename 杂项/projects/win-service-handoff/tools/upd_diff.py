#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""upd_diff.py —— 比较两个/多个 LUMIX UPD 固件容器

用途（S5M2X 固件长期研究 Phase 0）：
- 头部逐字节差分；
- 组件表差分（size/offset/type/SHA-256/IV）；
- 相同明文 SHA 的组件，比较密文是否相同；
- 输出 markdown + json。

用法：
  python upd_diff.py A.bin B.bin
  python upd_diff.py A.bin B.bin C.bin --out out/fw_diff
"""
import argparse
import hashlib
import json
import pathlib
import struct

HDR_LEN = 0x200
TOC_START = 0x2EC
TOC_REC = 92
IMAGE_BASE = 0x7C00
TOC_END = 0x1800
MAX_ENTRIES = 64


def parse(path):
    b = pathlib.Path(path).read_bytes()
    if b[:4] != b"UPD\0":
        raise ValueError(f"{path}: not UPD")
    entries = []
    for i in range(MAX_ENTRIES):
        o = TOC_START + i * TOC_REC
        name = b[o:o + 16].split(b"\0")[0]
        if not name or any(c < 0x20 or c > 0x7E for c in name):
            break
        size, off, typ = struct.unpack_from("<III", b, o + 0x10)
        sha = b[o + 0x1C:o + 0x3C]
        iv = b[o + 0x3C:o + 0x4C]
        start = IMAGE_BASE + off
        end = min(start + size, len(b))
        data = b[start:end] if end > start else b""
        entries.append(dict(index=i, name=name.decode("latin1"), size=size,
                            offset=off, type=typ, sha256=sha.hex(), iv=iv.hex(),
                            data_sha256=hashlib.sha256(data).hexdigest(),
                            data_len=len(data), data=data))
    return dict(path=str(path), size=len(b), model=b[0x0C:0x14].split(b"\0")[0].decode("latin1"),
                version=b[0x1C:0x20].hex(), signature=b[0x200:0x2A0].hex(),
                header=b[:HDR_LEN].hex(), entries=entries, raw=b)


def meaningful_header_diffs(a, b):
    out = []
    for i in range(min(len(a["raw"]), len(b["raw"]), HDR_LEN)):
        if a["raw"][i] != b["raw"][i]:
            out.append((i, a["raw"][i], b["raw"][i]))
    # group consecutive
    groups = []
    for off, x, y in out:
        if groups and off == groups[-1][1] + 1:
            groups[-1] = (groups[-1][0], off, groups[-1][2] + [(off, x, y)])
        else:
            groups.append((off, off, [(off, x, y)]))
    return [dict(start=g[0], end=g[1], changes=[dict(off=o, a=f"{x:02x}", b=f"{y:02x}")
                                              for o, x, y in g[2]]) for g in groups]


def compare(a, b):
    ea, eb = a["entries"], b["entries"]
    n = max(len(ea), len(eb))
    rows = []
    changed = []
    same_sha = []
    same_sha_diff_iv = []
    same_sha_same_iv = []
    for i in range(n):
        x = ea[i] if i < len(ea) else None
        y = eb[i] if i < len(eb) else None
        row = dict(index=i, a=x, b=y)
        if x and y:
            row["same_sha"] = x["sha256"] == y["sha256"]
            row["same_iv"] = x["iv"] == y["iv"]
            row["same_cipher"] = x["data"] == y["data"]
            row["same_size"] = x["size"] == y["size"]
            if not row["same_sha"]:
                changed.append(dict(name=x["name"], size_a=x["size"], size_b=y["size"],
                                    sha_a=x["sha256"], sha_b=y["sha256"]))
            else:
                same_sha.append(x["name"])
                if row["same_iv"]:
                    same_sha_same_iv.append(x["name"])
                else:
                    same_sha_diff_iv.append(x["name"])
        rows.append(row)
    return dict(header_diffs=meaningful_header_diffs(a, b), rows=rows,
                changed=changed, same_sha=same_sha,
                same_sha_diff_iv=same_sha_diff_iv, same_sha_same_iv=same_sha_same_iv)


def render(a, b, c):
    lines = [f"# 固件差分：{pathlib.Path(a['path']).name} vs {pathlib.Path(b['path']).name}", ""]
    lines += [f"- A: `{a['path']}` size={a['size']} model={a['model']} version=0x{a['version']}",
              f"- B: `{b['path']}` size={b['size']} model={b['model']} version=0x{b['version']}",
              f"- 组件数: A={len(a['entries'])} B={len(b['entries'])}", ""]
    lines += ["## 头部差异", "", "| 范围 | 字节 |", "|---|---|"]
    for g in c["header_diffs"]:
        vals = ", ".join(f"0x{x['off']:X}:{x['a']}→{x['b']}" for x in g["changes"][:8])
        if len(g["changes"]) > 8:
            vals += f" …({len(g['changes'])})"
        lines.append(f"| 0x{g['start']:X}–0x{g['end']:X} | {vals} |")
    lines += ["", "## 组件表", "",
              "| # | 名称 | size A/B | SHA 相同 | IV 相同 | 密文相同 |",
              "|---:|---|---|:---:|:---:|:---:|"]
    for row in c["rows"]:
        x, y = row["a"], row["b"]
        name = (x or y)["name"]
        sa = f"{x['size']}" if x else "-"
        sb = f"{y['size']}" if y else "-"
        lines.append(f"| {row['index']} | {name} | {sa}/{sb} | "
                     f"{'✓' if row.get('same_sha') else '✗'} | "
                     f"{'✓' if row.get('same_iv') else '✗'} | "
                     f"{'✓' if row.get('same_cipher') else '✗'} |")
    lines += ["", "## 汇总", "",
              f"- 相同明文 SHA：{len(c['same_sha'])}",
              f"- 不同明文 SHA：{len(c['changed'])}",
              f"- 相同明文但 IV 不同：{len(c['same_sha_diff_iv'])}",
              f"- 相同明文且 IV 相同：{len(c['same_sha_same_iv'])}", ""]
    if c["changed"]:
        lines += ["### 明文不同的组件", ""]
        for x in c["changed"]:
            lines.append(f"- `{x['name']}` size {x['size_a']}/{x['size_b']}")
        lines.append("")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("firmware", nargs="+")
    ap.add_argument("--out", default="out/fw_diff")
    args = ap.parse_args()
    if len(args.firmware) != 2:
        raise SystemExit("目前支持两个固件对比")
    a, b = parse(args.firmware[0]), parse(args.firmware[1])
    c = compare(a, b)
    out = pathlib.Path(args.out); out.mkdir(parents=True, exist_ok=True)
    stem = f"{pathlib.Path(a['path']).stem}__vs__{pathlib.Path(b['path']).stem}"
    md = render(a, b, c)
    (out / f"{stem}.md").write_text(md, encoding="utf-8")
    # strip raw bytes before json
    def clean(x):
        return {k: v for k, v in x.items() if k not in ("raw", "entries")}
    (out / f"{stem}.json").write_text(json.dumps(dict(a=clean(a), b=clean(b), comparison={
        "changed": c["changed"], "same_sha": c["same_sha"],
        "same_sha_diff_iv": c["same_sha_diff_iv"],
        "same_sha_same_iv": c["same_sha_same_iv"],
        "header_diffs": c["header_diffs"]}, indent=2), ensure_ascii=False), encoding="utf-8")
    print(md[:4000])
    print(f"\nwritten {out}/{stem}.md")


if __name__ == "__main__":
    main()
