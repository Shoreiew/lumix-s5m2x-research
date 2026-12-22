#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lumix_upd.py — 松下 LUMIX UPD 固件容器 解包/重打包/校验工具
适用: S5M2X V2.7 (MC8223X) 及同代 UPD v1.x 容器

用法:
    python lumix_upd.py info    <fw.bin>
    python lumix_upd.py extract <fw.bin> -o comps/
    python lumix_upd.py verify  <fw.bin>
    python lumix_upd.py pack    <fw.bin> -s comps/ -o rebuilt.bin   # 从原件+部件重建，应与原件逐字节相同

容器结构:
    0x0000  外层 UPD 头 (0x200)
    0x0200  "panasonic" 厂商/签名块
    0x02A0  内层 UPD 头 (与 0x0 相同)
    0x02EC  组件目录: N × 92 字节  [name 16][size u32][off u32][type u32][sha256 32][pad 32]
    0x1800  镜像区 (组件按 off 排列，加密)
"""
import sys, os, struct, hashlib, argparse

HDR_LEN      = 0x200
TOC_START    = 0x2EC
TOC_REC      = 92
IMAGE_BASE   = 0x7C00
TOC_END      = 0x1800   # 目录表结束处，之后是 25600 字节的加密前置块
TOC_END      = 0x1800   # 目录表结束处，之后是 25600 字节的加密前置块
TYPE_NAME    = {0: "unknown", 1: "raw", 2: "data/plain", 3: "encrypted"}


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


class UPD:
    def __init__(self, data):
        self.d = data
        self.magic = data[0:4]
        if self.magic != b"UPD\x00":
            raise ValueError("不是 UPD 容器 (magic=%r)" % self.magic)
        self.hdr_len   = u32(data, 4)
        self.hdr_len2  = u32(data, 8)
        self.model     = data[0x0C:0x14].split(b"\x00")[0].decode("latin1")
        self.entries   = self._parse_toc()
        self.data_len  = len(data) - IMAGE_BASE      # 镜像区实际可用字节
        self.img_span  = max((e["off"] + e["size"] for e in self.entries), default=0)

    def _parse_toc(self):
        out, i = [], TOC_START
        while i + 60 <= TOC_END:
            raw = self.d[i:i + 16]
            name = raw.split(b"\x00")[0]
            if not name or any(c < 0x20 or c > 0x7E for c in name):
                break
            size, off, typ = struct.unpack_from("<III", self.d, i + 16)
            sha = self.d[i + 28:i + 60]
            if size > len(self.d) * 2 or off > len(self.d) * 2:
                break
            out.append({"name": name.decode(), "size": size, "off": off,
                        "type": typ, "sha256": sha, "rec_off": i})
            i += TOC_REC
        return out

    def component_bytes(self, e):
        """返回镜像区中该组件实际存在的字节（可能因尾部裁剪而不足 size）"""
        start = IMAGE_BASE + e["off"]
        end   = min(IMAGE_BASE + e["off"] + e["size"], len(self.d))
        return self.d[start:end] if end > start else b""

    def check(self, e):
        b = self.component_bytes(e)
        if e["size"] == 0:
            return "empty", b""
        if len(b) < e["size"]:
            return "truncated(%d/%d)" % (len(b), e["size"]), b
        if hashlib.sha256(b).digest() == e["sha256"]:
            return "plain-ok", b
        return "encrypted", b


def cmd_info(a):
    u = UPD(open(a.fw, "rb").read())
    print("文件           : %s (%d 字节)" % (a.fw, len(u.d)))
    print("magic          : %r" % u.magic)
    print("头长度字段     : 0x%X / 0x%X" % (u.hdr_len, u.hdr_len2))
    print("机型码         : %s" % u.model)
    print("组件数         : %d" % len(u.entries))
    print("镜像区可用     : 0x%X (%d)" % (u.data_len, u.data_len))
    print("目录描述总跨度 : 0x%X (%d)  差 %d" % (u.img_span, u.img_span, u.img_span - u.data_len))
    print("\n%-14s %10s %10s %-12s %s" % ("name", "size", "offset", "type", "status"))
    for e in sorted(u.entries, key=lambda x: x["off"]):
        st, b = u.check(e)
        print("%-14s %#10x %#10x %-12s %s" % (e["name"], e["size"], e["off"],
                                              TYPE_NAME.get(e["type"], e["type"]), st))


def cmd_extract(a):
    u = UPD(open(a.fw, "rb").read())
    os.makedirs(a.out, exist_ok=True)
    manifest = []
    for i, e in enumerate(u.entries):
        b = u.component_bytes(e)
        fn = "%02d_%s.bin" % (i, e["name"])
        with open(os.path.join(a.out, fn), "wb") as f:
            f.write(b)
        st, _ = u.check(e)
        manifest.append("%s\t0x%x\t0x%x\t%d\t%s\t%s" %
                        (fn, e["off"], e["size"], e["type"],
                         hashlib.sha256(b).hexdigest(), st))
    with open(os.path.join(a.out, "manifest.tsv"), "w", encoding="utf-8") as f:
        f.write("file\toffset\tsize\ttype\tsha256(extracted)\tstatus\n")
        f.write("\n".join(manifest) + "\n")
    print("已导出 %d 个组件到 %s" % (len(u.entries), a.out))


def cmd_verify(a):
    u = UPD(open(a.fw, "rb").read())
    ok = enc = trunc = empty = bad = pad = 0
    # 偏移连续性检查
    prev_end = None
    for e in sorted(u.entries, key=lambda x: x["off"]):
        st, _ = u.check(e)
        if st == "plain-ok": ok += 1
        elif st == "encrypted": enc += 1
        elif st.startswith("truncated"): trunc += 1
        elif st == "empty": empty += 1
        else: bad += 1
        if prev_end is not None and e["off"] != prev_end and e["size"]:
            gap = e["off"] - prev_end
            if gap > 0 and e["off"] % 0x20000 == 0:
                pad += 1                      # 128KB 块对齐填充，正常
            else:
                print("  ! 偏移异常: %s off=0x%X 期望 0x%X" % (e["name"], e["off"], prev_end))
        if e["size"]:
            prev_end = e["off"] + e["size"]
    print("明文校验通过 : %d" % ok)
    print("加密(无法校验): %d" % enc)
    print("全部零/占位  : %d" % empty)
    print("尾部被裁剪   : %d" % trunc)
    print("块对齐填充   : %d 处（正常）" % pad)
    print("异常         : %d" % bad)
    return 0 if bad == 0 else 1


def cmd_pack(a):
    u = UPD(open(a.fw, "rb").read())
    data_len = u.data_len                       # 保持与原文件相同的镜像区长度
    img = bytearray(u.d[IMAGE_BASE:IMAGE_BASE + data_len])   # 以原镜像为底，逐组件覆盖
    changed = []
    for i, e in enumerate(u.entries):
        if e["size"] == 0:
            continue
        fn = os.path.join(a.src, "%02d_%s.bin" % (i, e["name"]))
        if not os.path.exists(fn):
            continue
        blob = open(fn, "rb").read()
        orig = u.component_bytes(e)
        if blob == orig:
            continue
        end = min(e["off"] + len(blob), data_len)
        img[e["off"]:end] = blob[:end - e["off"]]
        changed.append(e)
    out = bytearray(u.d[:IMAGE_BASE]) + img
    # 尾部 0xFF 填充（原文件末尾固定 0x20000 字节）
    out += b"\xff" * (len(u.d) - len(out))
    out = out[:len(u.d)]
    if a.rehash and changed:
        for e in changed:
            blob = open(os.path.join(a.src, "%02d_%s.bin" % (u.entries.index(e), e["name"])), "rb").read()
            if len(blob) != e["size"]:
                print("  ! %s 大小不符 (%d != %d)，跳过 rehash" % (e["name"], len(blob), e["size"]))
                continue
            o = e["rec_off"]
            out[o + 28:o + 60] = hashlib.sha256(blob).digest()
        print("已重算 %d 个组件的 SHA-256（注意: 外层签名仍然失效）" % len(changed))
    with open(a.out, "wb") as f:
        f.write(out)
    print("改动组件 %d 个: %s" % (len(changed), ", ".join(e["name"] for e in changed) or "无"))
    same = out == u.d
    print("已生成 %s (%d 字节)  与原文件逐字节相同: %s" % (a.out, len(out), "是" if same else "否"))
    if not same:
        for i in range(len(out)):
            if out[i] != u.d[i]:
                print("  首个差异 @ 0x%X: 原=%02x 新=%02x" % (i, u.d[i], out[i]))
                break


def main():
    p = argparse.ArgumentParser(description="松下 LUMIX UPD 容器工具")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("info");    s.add_argument("fw"); s.set_defaults(f=cmd_info)
    s = sub.add_parser("extract"); s.add_argument("fw"); s.add_argument("-o", "--out", default="comps"); s.set_defaults(f=cmd_extract)
    s = sub.add_parser("verify");  s.add_argument("fw"); s.set_defaults(f=cmd_verify)
    s = sub.add_parser("pack");    s.add_argument("fw"); s.add_argument("-s", "--src", required=True); s.add_argument("-o", "--out", default="rebuilt.bin"); s.add_argument("--rehash", action="store_true"); s.set_defaults(f=cmd_pack)
    a = p.parse_args()
    sys.exit(a.f(a) or 0)


if __name__ == "__main__":
    main()
