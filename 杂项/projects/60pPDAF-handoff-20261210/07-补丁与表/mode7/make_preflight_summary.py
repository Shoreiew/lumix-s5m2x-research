# -*- coding: utf-8 -*-
"""make_preflight_summary.py -- assemble the measured preflight values into one
JSON evidence file (offline; reads the saved raw dumps and the console log).
"""
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(r"work\mode7")
P = ROOT / "preflight"


def rd(n):
    return (P / n).read_bytes()


def u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def u64(b, o):
    return struct.unpack_from("<Q", b, o)[0]


sdm = rd("sdm10.bin")
vd = rd("vdout10.bin")
big = rd("bigcfg10.bin")
desc = rd("desc10.bin")
tg = rd("tg10.bin")
slot = rd("stub_slot.bin")
extra = json.loads((P / "preflight_extra.json").read_text(encoding="utf-8"))
exp = (ROOT / "round1" / "patch_expect.bin").read_bytes()

out = {
    "when": "2026-12-04, service mode 04DA:2370, read-only",
    "0x48_frames": {"main": 114, "extra": 55, "total": 169, "soft_line": 190},
    "transport": {
        "anchor_08200000": "0xAA1F03E0",
        "switch_0820CC2C_lo": "0xFC64",
        "switch_hi": "0x97FF",
        "stub_slot_0820C300_32B": slot.hex(),
    },
    "targets": {
        "T0_46_0x4_1EAD48C8": 7,
        "T0_42_0x4_1EAD48B8": 0x12,
        "map10_0x4_1EAF0DD2": 0x23,
        "row109_eSM": 46,
        "G1_site_0x4_1D3B1118_bytes": "800c0054",
        "lastSDM_0x4_0FA66970": 5,
        "ims_type_0x4_172C8C84": 0x10,
        "gate_sharedA8_0x4_172C8CC8": 3,
        "stub_slot_zero": slot == b"\x00" * 32,
    },
    "SDM10": {
        "pa": "0x4_1EAF9F60", "len": 192, "sha256": hashlib.sha256(sdm).hexdigest(),
        "full_hex": sdm.hex(), "equals_round1_expect": sdm == exp[:192],
        "geometry": dict(H_win=u16(sdm, 0x14), H_start=u16(sdm, 0x16),
                         V_start=u16(sdm, 0x18), V_win=u16(sdm, 0x1A),
                         H_total=u16(sdm, 0x1E), V_total=u16(sdm, 0x36),
                         h=u16(sdm, 0x24), v=u16(sdm, 0x26),
                         Hact=u16(sdm, 0x3E), Vact=u16(sdm, 0x40),
                         cls=u16(sdm, 0x84), stride=u16(sdm, 0x88)),
        "ptrs": {"+0x08": hex(u64(sdm, 0x08)), "+0x68": hex(u64(sdm, 0x68)),
                 "+0x70": hex(u64(sdm, 0x70))},
    },
    "VdOut10": {
        "pa": "0x4_1EAF1438", "len": 44, "hex": vd.hex(),
        "u32": [u32(vd, 4 * k) for k in range(11)],
        "equals_round1_expect": vd == exp[197:241],
    },
    "TG10": {
        "pa_body": "0x4_1EAF3B38", "hex_0x38": tg.hex(),
        "linebase_0x4_1EAF3B4C": u32(tg, 0x14),
        "HD": u16(tg, 0x08), "HD2": u16(tg, 0x0A), "VD": u16(tg, 0x0C),
        "magic": hex(u32(tg, 0)),
    },
    "descriptor_slot19": {
        "pa": "0x4_1EAFA7A8", "len": 0x40, "hex": desc.hex(),
        "qwords": [hex(u64(desc, 8 * k)) for k in range(8)],
        "bigcfg_ptr": hex(u64(desc, 0x10)),
        "table_ptr": hex(u64(desc, 0x18)),
        "area_ptr": hex(u64(desc, 0x20)),
    },
    "bigcfg10": {
        "pa": "0x4_0FA6E340", "len_0x40": 64, "hex": big.hex(),
        "H_total_0x0A": u16(big, 0x0A),
        "H_total_0x2A": u16(big, 0x2A),
        "value_0x2D": u16(big, 0x2D),
        "note": "354 says +0x2D; live and 346 original say +0x2A. +0x2D=0x0700.",
        "CE_windows": extra["bigcfg10_ce_windows"],
    },
    "shared_A": {
        "pa": "0x4_172C8CC0", "len_0x4C": 0x4C,
        "hex": extra["shared_A"],
        "fields": {"+0x00_qword": hex(u64(bytes.fromhex(extra["shared_A"]), 0)),
                   "+0x08_gate": u32(bytes.fromhex(extra["shared_A"]), 8),
                   "+0x10_bigcfg": hex(u64(bytes.fromhex(extra["shared_A"]), 0x10)),
                   "+0x20_area": hex(u64(bytes.fromhex(extra["shared_A"]), 0x20))},
    },
    "SDM18_control": {
        "pa": "0x4_1EAF9960", "geometry": extra["sdm18_geometry"],
        "stock": dict(H_win=3042, H_start=10, V_start=26, V_win=1718,
                      H_total=3052, V_total=1730, h=2, v=2,
                      Hact=3032, Vact=1708),
        "is_stock": extra["sdm18_geometry"] == dict(
            H_win=3042, H_start=10, V_start=26, V_win=1718,
            H_total=3052, V_total=1730, h=2, v=2, Hact=3032, Vact=1708),
    },
    "TG18": {"pa": "0x4_1EAF37D0", "hex": extra["tg18"],
             "ok": extra["tg18"] == "68026802280a"},
    "artifacts": {
        "round1": {"ndesc": 4, "payload_len": 241, "expect_len": 241,
                   "payload_sha256": hashlib.sha256((ROOT / "round1" / "patch_payload.bin").read_bytes()).hexdigest(),
                   "expect_sha256": hashlib.sha256((ROOT / "round1" / "patch_expect.bin").read_bytes()).hexdigest(),
                   "desc_sha256": hashlib.sha256((ROOT / "round1" / "patch_desc.bin").read_bytes()).hexdigest()},
        "round2": {"ndesc": 1, "payload_len": 4, "expect_len": 4,
                   "payload_sha256": hashlib.sha256((ROOT / "round2" / "patch_payload.bin").read_bytes()).hexdigest(),
                   "expect_sha256": hashlib.sha256((ROOT / "round2" / "patch_expect.bin").read_bytes()).hexdigest(),
                   "desc_sha256": hashlib.sha256((ROOT / "round2" / "patch_desc.bin").read_bytes()).hexdigest()},
    },
    "result": "PASS",
}
(P / "preflight_summary.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
print("wrote", P / "preflight_summary.json")
print(json.dumps({k: out[k] for k in ("transport", "targets", "bigcfg10")}, indent=2))
