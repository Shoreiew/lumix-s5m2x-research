#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fw_verify.py —— 用已恢复的公钥验证 LUMIX UPD 固件签名

只读、离线。用于：
- 判断固件是否由对应机型公钥签名；
- 检测篡改/非官方包；
- 不依赖 AES key，不刷机。

用法：
  python analysis/fw_verify.py fw/S5m2XV27.bin
"""
import hashlib
import json
import pathlib
import struct
import sys

from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives import hashes
from cryptography.exceptions import InvalidSignature

BASE = pathlib.Path(__file__).resolve().parent


def _load_keys():
    """Locate public_keys.json in either layout.

    Supports both `analysis/keys/` (source tree) and `../analysis/keys/`
    (handoff package, where this script lives under tools/).
    """
    for cand in (BASE / "keys" / "public_keys.json",
                 BASE.parent / "analysis" / "keys" / "public_keys.json",
                 BASE.parent / "keys" / "public_keys.json"):
        if cand.is_file():
            return json.loads(cand.read_text(encoding="utf-8"))["keys"]
    raise SystemExit(f"public_keys.json not found near {BASE}")


KEYS = _load_keys()


def table_end(d):
    n = 0
    for i in range(64):
        o = 0x2EC + i * 92
        name = d[o:o + 16].split(b"\0")[0]
        if not name or any(c < 0x20 or c > 0x7E for c in name):
            break
        n += 1
    return n, 0x2EC + n * 92


def verify(path):
    d = pathlib.Path(path).read_bytes()
    if d[:4] != b"UPD\0":
        return dict(ok=False, reason="not UPD")
    model = d[0x0C:0x14].split(b"\0")[0].decode("latin1")
    n, end = table_end(d)
    name = "S5M2X" if model.startswith("MC8223X") else "S5M2" if model.startswith("MC8223") else None
    if name is None or name not in KEYS:
        return dict(ok=False, reason=f"unknown model {model}", model=model, entries=n)
    pub = ec.EllipticCurvePublicKey.from_encoded_point(
        ec.SECP256R1(), bytes.fromhex(KEYS[name]["compressed"]))
    raw = d[0x220:0x260]
    if len(raw) != 64:
        return dict(ok=False, reason="short signature", model=model, entries=n)
    r = int.from_bytes(raw[:32], "little")
    s = int.from_bytes(raw[32:], "little")
    digest = hashlib.sha256(d[0x2A0:end]).digest()
    try:
        pub.verify(utils.encode_dss_signature(r, s), digest[::-1],
                   ec.ECDSA(utils.Prehashed(hashes.SHA256())))
        ok = True
    except InvalidSignature:
        ok = False
    return dict(ok=ok, model=name, entries=n, message_end=end,
                sig_r=f"{r:064x}", sig_s=f"{s:064x}",
                digest=digest.hex())


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    bad = 0
    for p in sys.argv[1:]:
        r = verify(p)
        print(("VALID  " if r["ok"] else "INVALID"), p, r)
        bad += 0 if r["ok"] else 1
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
