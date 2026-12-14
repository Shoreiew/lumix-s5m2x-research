#!/usr/bin/env python3
"""Build hardened Option A (SPL button-triggered Boot ROM Mode 2/3 SD.DAT -> safe fallback)
recovery prototype on top of stock S5M2 V3.7 01_loader1.bin.

Verified against real S5M2 V3.7 hardware GPIO four-state dumps (docs/19-opta-preflight-gpio-dump-results.md):
  - Playback     : *(volatile u32*)0x0D15101C bit 7 == 0 (released = 0x0000038F, active-low pull-up)
  - Half-Shutter : *(volatile u32*)0x0D151030 bit 2 == 0 (released = 0x0000073F, active-low pull-up)
  - Full-Shutter : *(volatile u32*)0x0D151030 bit 1 == 0 (optional 3rd key for Mode 4 USB)

Hardening:
  1. Non-zero register guard (cbz w1 / cbz w2 -> normal boot) prevents unclocked/all-zero false triggers.
  2. 32-iteration consecutive debounce loop ensures stable physical hold at cold reset.
  3. Safe Variant A1 default: tries SD Slot 1 SD.DAT (Mode 2, 0xE190(2)) -> SD Slot 2 SD.DAT (Mode 3, 0xE190(3));
     if no SD.DAT is present, cleanly falls back to normal boot (0x08200004) unless Full-Shutter is also held
     (Variant A2: enters Boot ROM Mode 4 USB 2B88:200F at 0xE518).
"""

import os
from pathlib import Path
import struct
import subprocess
import tempfile

REPO = Path("<home>/lumix/s5m2-emulator")
OUT_DIR = REPO / "work/research/optA"
OUT_DIR.mkdir(parents=True, exist_ok=True)

HDR_SIZE = 0x800
BASE = 0x08200000
STUB_VA = 0x08216000


def movz_x(rd, imm16, hw=0): return 0xd2800000 | (hw << 21) | (imm16 << 5) | rd
def movk_x(rd, imm16, hw=0): return 0xf2800000 | (hw << 21) | (imm16 << 5) | rd
def movz_w(rd, imm16, hw=0): return 0x52800000 | (hw << 21) | (imm16 << 5) | rd
def ldr_w(rt, rn, imm12=0): return 0xb9400000 | ((imm12 >> 2) << 10) | (rn << 5) | rt
def str_w(rt, rn, imm12=0): return 0xb9000000 | ((imm12 >> 2) << 10) | (rn << 5) | rt
def cbz_w(rt, delta_insns): return 0x34000000 | ((delta_insns & 0x7ffff) << 5) | rt
def cbnz_w(rt, delta_insns): return 0x35000000 | ((delta_insns & 0x7ffff) << 5) | rt
def tbnz(rt, bit, delta_insns):
    b5 = (bit >> 5) & 1
    b40 = bit & 0x1f
    return 0x37000000 | (b5 << 31) | (b40 << 19) | ((delta_insns & 0x3fff) << 5) | rt
def b_rel(from_va, to_va):
    return 0x14000000 | (((to_va - from_va) >> 2) & 0x3ffffff)
def blr(rn): return 0xd63f0000 | (rn << 5)
def br(rn):  return 0xd61f0000 | (rn << 5)


def emit_call_rom(code, rom_addr):
    code.append(movz_x(16, rom_addr & 0xffff, 0))
    if rom_addr >> 16:
        code.append(movk_x(16, (rom_addr >> 16) & 0xffff, 1))
    code.append(blr(16))


def build_stub():
    code = []
    # 1. Debounced 32-sample read of Playback (0x0D15101C bit 7) & Half-Shutter (0x0D151030 bit 2)
    #    with non-zero bus sanity guard (real hardware released: 0x38F / 0x73F).
    code.append(movz_x(0, 0x101c, 0))
    code.append(movk_x(0, 0x0d15, 1))
    code.append(movz_w(3, 32, 0))           # w3 = 32 consecutive debounce samples
    debounce_top = len(code)
    code.append(ldr_w(1, 0, 0))             # w1 = *(0x0D15101C)
    cbz1_idx = len(code); code.append(0)    # cbz w1, normal_boot (reject all-zero bus)
    tbnz1_idx = len(code); code.append(0)   # tbnz w1, #7, normal_boot (Playback released)
    code.append(ldr_w(2, 0, 0x14))          # w2 = *(0x0D151030)
    cbz2_idx = len(code); code.append(0)    # cbz w2, normal_boot (reject all-zero bus)
    tbnz2_idx = len(code); code.append(0)   # tbnz w2, #2, normal_boot (Half-Shutter released)
    code.append(0x51000463)                 # sub w3, w3, #1
    code.append(cbnz_w(3, debounce_top - len(code)))

    # Save w2 (0x0D151030) in w20 to check optional Full-Shutter (bit 1) for Mode 4 USB fallback
    code.append(0x2a0203f4)                 # mov w20, w2

    # --- Recovery Path (Playback + Half-Shutter stably held for 32 reads!) ---
    # 2. Re-run Boot ROM crt0 state (exact mirror of Boot ROM 0x00000f88..0x0000101c)
    code.append(movz_x(0, 0x0c0e, 0))       # SCR_EL3 = 0x400|0x800|0x8|0x4|0x2
    code.append(0xd51e1100)                 # msr SCR_EL3, x0

    # memcpy(dst=0x08400000, src=0x00015380, len=0x300)
    code.append(movz_x(0, 0x5380, 0))
    code.append(movk_x(0, 0x0001, 1))
    code.append(movz_x(1, 0x0000, 0))
    code.append(movk_x(1, 0x0840, 1))
    code.append(movz_x(2, 0x0300, 0))
    code.append(0xa8c11404)                 # ldp x4, x5, [x0], #0x10
    code.append(0xa8811424)                 # stp x4, x5, [x1], #0x10
    code.append(0xd1004042)                 # sub x2, x2, #0x10
    code.append(0xb5ffffa2)                 # cbnz x2, -3 insns

    # memset(0x08400400..0x08408478, 0)
    code.append(movz_x(1, 0x0400, 0))
    code.append(movk_x(1, 0x0840, 1))
    code.append(movz_x(2, 0x8478, 0))
    code.append(movk_x(2, 0x0840, 1))
    code.append(0xf800843f)                 # str xzr, [x1], #8
    code.append(0xeb02003f)                 # cmp x1, x2
    code.append(0x54ffffc3)                 # b.lo -2 insns

    # Clean/inv cache + set Boot ROM stack SP=0x08410000 (safe from 0x08200000 overwrite!)
    emit_call_rom(code, 0x00001050)
    code.append(0xd5033f9f)                 # dsb sy
    code.append(0xd5033fdf)                 # isb
    code.append(movz_x(0, 1, 0))
    code.append(0xd5184200)                 # msr SPSel, x0
    code.append(movz_x(0, 0x0000, 0))
    code.append(movk_x(0, 0x0841, 1))
    code.append(0x9100001f)                 # mov sp, x0

    # Boot ROM peripheral/GIC/timer init (0x1004..0x101c)
    emit_call_rom(code, 0x0000eba4)
    emit_call_rom(code, 0x0000ebd4)
    emit_call_rom(code, 0x0000e960)
    emit_call_rom(code, 0x0000eac8)
    code.append(movz_x(0, 0x5dc0, 0))
    code.append(movz_x(1, 1, 0))
    emit_call_rom(code, 0x0000eaf4)

    # 3. Primary: Boot ROM Mode 2 (SD Slot 1 @0x19820000, 'SD.DAT' -> 0x08200000)
    code.append(movz_x(19, 0x7c68, 0))
    code.append(movk_x(19, 0x0840, 1))      # x19 = &boot_mode (0x08407C68)
    code.append(movz_w(0, 2, 0))
    code.append(str_w(0, 19, 0))
    emit_call_rom(code, 0x00014b64)
    code.append(movz_w(0, 2, 0))
    emit_call_rom(code, 0x0000e190)

    # 4. Secondary: Boot ROM Mode 3 (SD Slot 2 @0x19824000, 'SD.DAT' -> 0x08200000)
    code.append(movz_w(0, 3, 0))
    code.append(str_w(0, 19, 0))
    emit_call_rom(code, 0x00014b64)
    code.append(movz_w(0, 3, 0))
    emit_call_rom(code, 0x0000e190)

    # 5. Safe Fallback:
    #    - If Full-Shutter (w20 bit 1) was NOT held (Variant A1): return cleanly to normal boot!
    #    - If Full-Shutter (w20 bit 1 == 0) WAS also held (Variant A2): enter Mode 4 USB (0xE518)!
    tbnz3_idx = len(code); code.append(0)   # tbnz w20, #1, normal_boot
    code.append(movz_w(0, 4, 0))
    code.append(str_w(0, 19, 0))
    code.append(0xd10103ff)                 # sub sp, sp, #0x40
    code.append(movz_x(16, 0xe518, 0))
    code.append(br(16))

    # --- Normal Boot Return (zero side effects) ---
    normal_idx = len(code)
    code[cbz1_idx]  = cbz_w(1, normal_idx - cbz1_idx)
    code[tbnz1_idx] = tbnz(1, 7, normal_idx - tbnz1_idx)
    code[cbz2_idx]  = cbz_w(2, normal_idx - cbz2_idx)
    code[tbnz2_idx] = tbnz(2, 2, normal_idx - tbnz2_idx)
    code[tbnz3_idx] = tbnz(20, 1, normal_idx - tbnz3_idx)
    code.append(0xaa1f03e0)                 # mov x0, xzr
    code.append(0xaa1f03e1)                 # mov x1, xzr
    code.append(0xaa1f03e2)                 # mov x2, xzr
    code.append(0xaa1f03e3)                 # mov x3, xzr
    cur_va = STUB_VA + len(code) * 4
    code.append(b_rel(cur_va, BASE + 4))    # b 0x08200004 (stock Loader1!)
    return code


def main():
    raw = bytearray((REPO / "work/nand/plain/loader1.bin").read_bytes())
    assert len(raw) == 0x20000
    body = raw[HDR_SIZE:]
    cave_off = STUB_VA - BASE
    assert all(b == 0 for b in body[cave_off:cave_off + 0x400]), "Zero cave not empty!"
    assert struct.unpack_from("<I", body, 0)[0] == 0xaa1f03e0, "Unexpected insn at 0x08200000"

    stub = build_stub()
    stub_bytes = b"".join(struct.pack("<I", insn) for insn in stub)
    print(f"Hardened Option A stub: {len(stub)} instructions ({len(stub_bytes)} bytes) at 0x{STUB_VA:x}")

    struct.pack_into("<I", raw, HDR_SIZE, b_rel(BASE, STUB_VA))
    raw[HDR_SIZE + cave_off:HDR_SIZE + cave_off + len(stub_bytes)] = stub_bytes

    out_full = OUT_DIR / "loader1-optA.bin"
    out_body = OUT_DIR / "loader1-optA-body.bin"
    out_full.write_bytes(raw)
    out_body.write_bytes(raw[HDR_SIZE:])
    print(f"Wrote {out_full} ({len(raw)} B) and {out_body} ({len(raw)-HDR_SIZE} B)")


if __name__ == "__main__":
    main()
