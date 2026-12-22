"""Parallel Unicorn verification of:
- Track A: PDAF Aperture Gate (0x3745A8: F8.0 -> F18.0, 4-byte patch, 0 cave)
- Track B: 0x391E30 CellHyst (cell_hyst.S @ 0x393BB8, +-0.15 cell hysteresis)
- Combined 4-module precision stack:
    MovLock (260 B @ 0x1B78) + SlotHyst (284 B @ 0x1D20) +
    CellHyst (~140 B @ 0x1E60) + PDAF-F18 (4 B @ 0x3745A8)
"""
import hashlib
import random
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import capstone
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
import unicorn.arm64_const as reg

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'motion'))

import build
import test_mov_lock
import test_opt

BASE = build.BASE
LLVM = build.LLVM

# Track A: 0x3745A8: ldrh w3, [x0, #0x1c26] -> movz w3, #1800 (0x708)
PDAF_SITE = 0x3745A8
PDAF_ORIG = bytes.fromhex('034c7879')  # ldrh w3, [x0, #0x1c26]
PDAF_MOV1800 = struct.pack('<I', 0x52800003 | (1800 << 5))  # mov w3, #1800

# Track B: CellHyst at 0x393BB8 -> returns to 0x393C10, cave 0x1E60..0x1FE0
CH_SEAM = 0x393BB8
CH_RET = 0x393C10
CH_BODY = 0x1E60
CH_LIMIT = 0x1FE0


def assemble_cell_hyst(deadband=15):
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        (out / 'layout.ld').write_text(
            f"ENTRY(cell_hyst)\n"
            f"SECTIONS {{ . = {BASE + CH_BODY}; .text : {{ *(.text) }} }}\n"
            f"stock_col_page = {BASE + 0x393000};\n"
            f"cell_hyst_ret = {BASE + CH_RET};\n"
        )
        def run(*args):
            return subprocess.run(args, cwd=out, check=True, stdout=subprocess.PIPE, text=True).stdout
        run('/usr/bin/clang', '-target', 'aarch64-none-elf', '-mcpu=cortex-a53',
            f'-DDEADBAND={deadband}', '-c', str(HERE / 'cell_hyst.S'), '-o', 'mod.o')
        run(str(LLVM / 'ld.lld'), '-T', 'layout.ld', 'mod.o', '-o', 'mod.elf')
        assert 'no relocations' in run(str(LLVM / 'llvm-readelf'), '-r', 'mod.elf')
        run(str(LLVM / 'llvm-objcopy'), '-O', 'binary', '--only-section=.text', 'mod.elf', 'mod.bin')
        payload = (out / 'mod.bin').read_bytes()
    assert 0 < len(payload) <= CH_LIMIT - CH_BODY and len(payload) % 4 == 0
    md = capstone.Cs(capstone.CS_ARCH_ARM64, 0)
    md.detail = True
    ins = list(md.disasm(payload, BASE + CH_BODY))
    assert len(ins) * 4 == len(payload)
    assert ins[-1].mnemonic == 'b' and ins[-1].operands[-1].imm == BASE + CH_RET
    stores = [i for i in ins if i.mnemonic.startswith('st')]
    assert len(stores) == 2 and all(i.mnemonic == 'strb' for i in stores), stores
    for i in ins:
        assert not i.mnemonic.startswith(('bl', 'ret', 'br')), f'Forbidden: {i}'
        if i.group(capstone.CS_GRP_JUMP) and i != ins[-1]:
            assert i.address < i.operands[-1].imm < BASE + CH_BODY + len(payload)
    return payload


def verify_track_a_pdaf(stock):
    """Run real 0x374450 in Unicorn across all 28 F-stops (F1.0..F22) for stock vs patched."""
    assert stock[PDAF_SITE:PDAF_SITE+4] == PDAF_ORIG, stock[PDAF_SITE:PDAF_SITE+4].hex()
    patched = bytearray(stock)
    patched[PDAF_SITE:PDAF_SITE+4] = PDAF_MOV1800
    patched = bytes(patched)

    eep = build.EEP.read_bytes()
    # Read literal pool pointers used by 0x374450
    p_ctx = struct.unpack_from('<Q', stock, 0x374678)[0]
    p_cam = struct.unpack_from('<Q', stock, 0x374680)[0]
    p_ftbl = struct.unpack_from('<Q', stock, 0x374688)[0]
    p_eep = struct.unpack_from('<Q', stock, 0x374698)[0]
    fvals = struct.unpack_from('<28H', stock, p_ftbl - BASE)

    def run_fstop(img, idx):
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        # Map code + F-stop table + data pages + stack
        pages = set()
        for addr in (BASE + 0x374000, p_ftbl, p_ctx, p_cam, p_eep, p_eep + 0x5000, 0x120000000, 0x120100000):
            pages.add(addr & ~0xffff)
        for p in sorted(pages):
            uc.mem_map(p, 0x10000)
        # Load code page and F-table page
        uc.mem_write(BASE + 0x374000, img[0x374000:0x375000])
        ft_page = p_ftbl & ~0xfff
        uc.mem_write(ft_page, img[ft_page - BASE:ft_page - BASE + 0x1000])
        # Load EEP page containing 0x5C26..0x5C80
        uc.mem_write(p_eep + 0x5000, eep[0x5000:0x6000])
        # Setup ctx: bit2 of [ctx+0x706] = 0 -> takes 0x37453c branch (default path)
        # [ctx+0x720] = s16 lens aperture code: idx = ((val + 0x2a) >> 8)*3 + ((val+0x2a)&0xff)//85
        # Inverse: val = (idx // 3) * 256 + (idx % 3) * 85 - 0x2a + 10
        code_val = (idx // 3) * 256 + (idx % 3) * 85 - 0x2a + 10
        uc.mem_write(p_ctx + 0x706, b'\x00')
        uc.mem_write(p_ctx + 0x720, struct.pack('<h', code_val))
        uc.mem_write(p_ctx + 0x71e, struct.pack('<h', 1000))  # <= 1835 (passes 0x3745c0)
        uc.mem_write(p_ctx + 0x70c, struct.pack('<h', 0))     # >= 0 (passes 0x3745cc)
        uc.mem_write(p_ctx + 0x818, struct.pack('<Q', 0x120100000))
        uc.mem_write(0x120100000, b'\x00')
        # cam+0x14f8 != 0x101 -> takes default eep+0x5C26 branch (0x37459c)
        uc.mem_write(p_cam + 0x14f8, struct.pack('<I', 0))
        uc.reg_write(reg.UC_ARM64_REG_SP, 0x120008000)
        uc.reg_write(reg.UC_ARM64_REG_X30, BASE + 0x374FF0)
        uc.emu_start(BASE + 0x374450, BASE + 0x374FF0)
        return uc.reg_read(reg.UC_ARM64_REG_W0)

    stock_res = [run_fstop(stock, i) for i in range(28)]
    patch_res = [run_fstop(patched, i) for i in range(28)]
    unlocked = [fvals[i] / 100 for i in range(28) if stock_res[i] != 0 and patch_res[i] == 0]
    still_blocked = [fvals[i] / 100 for i in range(28) if patch_res[i] != 0]
    assert all(stock_res[i] == patch_res[i] == 0 for i in range(19))  # F1.0..F8.0 identical
    assert unlocked == [9.0, 10.0, 11.0, 13.0, 14.0, 16.0, 18.0], unlocked
    assert still_blocked == [20.0, 22.0], still_blocked
    print(f'[Track A] PDAF Aperture Gate (4 B @ 0x3745A8):')
    print(f'  F1.0..F8.0  : stock=PDAF ON, patched=PDAF ON (100% identical)')
    print(f'  F9.0..F18.0 : stock=DFD(2) -> patched=PDAF ON(0) | unlocked={unlocked}')
    print(f'  F20..F22    : stock=DFD(2), patched=DFD(2) (safe cap preserved) -> PASS')
    return patched


def verify_track_b_cell_hyst(stock):
    """Run real 0x393BB8..0x393C10 in Unicorn for stock vs CellHyst."""
    payload = assemble_cell_hyst(deadband=15)
    img = bytearray(stock)
    img[CH_SEAM:CH_SEAM+4] = struct.pack('<I', 0x14000000 | (((CH_BODY - CH_SEAM) // 4) & 0x3ffffff))
    img[CH_BODY:CH_BODY+len(payload)] = payload
    img = bytes(img)

    p_col = struct.unpack_from('<Q', stock, 0x393cf0)[0]
    p_row = struct.unpack_from('<Q', stock, 0x393cf8)[0]

    def make_vm(image):
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        pages = {BASE, (BASE + 0x393000) & ~0xffff, p_col & ~0xffff, p_row & ~0xffff, 0x120000000}
        for p in sorted(pages):
            uc.mem_map(p, 0x10000)
        uc.mem_write(BASE, image[0:0x3000])
        uc.mem_write(BASE + 0x393000, image[0x393000:0x394000])
        return uc

    def run_round(uc, col100, row100, prev_col, prev_row):
        sp = 0x120008000
        uc.mem_write(sp + 0xa8, struct.pack('<I', prev_col))
        uc.mem_write(sp + 0xac, struct.pack('<i', 0))  # motion_sign = 0
        uc.reg_write(reg.UC_ARM64_REG_SP, sp)
        uc.reg_write(reg.UC_ARM64_REG_W0, col100)
        uc.reg_write(reg.UC_ARM64_REG_W5, row100)
        uc.reg_write(reg.UC_ARM64_REG_W28, prev_row)
        uc.emu_start(BASE + CH_SEAM, BASE + CH_RET)
        c = uc.mem_read(p_col, 1)[0]
        r = uc.mem_read(p_row, 1)[0]
        return c, r

    vm_s = make_vm(stock)
    vm_h = make_vm(img)

    print(f'[Track B] CellHyst (cell_hyst.S, {len(payload)} B @ 0x{CH_BODY:x}, sha256 {hashlib.sha256(payload).hexdigest()[:12]}):')
    # 1. Half-cell boundary jitter benchmark (col100 jittering around 650 = cell 6.50 -> 96 AF unit jumps!)
    for amp in (5, 10, 15, 25):
        s_jumps = h_jumps = 0
        for seed in range(20):
            rng = random.Random(2000 + seed)
            vals = [650 + rng.randint(-amp, amp) for _ in range(60)]
            pc_s = pc_h = 6
            for i, v in enumerate(vals):
                cs_v, _ = run_round(vm_s, v, 200, pc_s, 2)
                ch_v, _ = run_round(vm_h, v, 200, pc_h, 2)
                if i > 0 and cs_v != pc_s: s_jumps += 1
                if i > 0 and ch_v != pc_h: h_jumps += 1
                pc_s, pc_h = cs_v, ch_v
        print(f'  centroid jitter +/-0.{amp:02d} cell (1200f): 96-unit cell jumps -> stock={s_jumps:3d}, CellHyst={h_jumps:3d}')

    # 2. Full sweep 0.00 -> 12.00 -> 0.00 (cols) and 0.00 -> 4.00 -> 0.00 (rows)
    pc = 0
    vis_c = [0]
    for v in list(range(0, 1201, 5)) + list(range(1200, -1, -5)):
        c, _ = run_round(vm_h, v, 200, pc, 2)
        if c != pc: vis_c.append(c)
        pc = c
    assert vis_c == list(range(13)) + list(range(11, -1, -1)), vis_c
    pr = 0
    vis_r = [0]
    for v in list(range(0, 401, 5)) + list(range(400, -1, -5)):
        _, r = run_round(vm_h, 600, v, 6, pr)
        if r != pr: vis_r.append(r)
        pr = r
    assert vis_r == list(range(5)) + list(range(3, -1, -1)), vis_r
    print(f'  Full sweep cols 0..12..0 & rows 0..4..0: 0 stuck cells, exact monotonic traversal -> PASS')
    return payload


def main():
    stock = build.reference()
    # Track A
    verify_track_a_pdaf(stock)
    # Track B
    ch_payload = verify_track_b_cell_hyst(stock)
    # Combined 4-module stack check (0 overlap across caves & seams)
    img1, ml_payload = test_mov_lock.patch_mov_lock(stock)          # seam 0x395538, cave 0x1B78..0x1C7C
    img2, s_hy = test_opt.patch_image(img1, use_hyst=True, hyst_val=8)  # seam 0x3211D4, cave 0x1D20..0x1E3C
    img3 = bytearray(img2)
    assert not any(img3[CH_BODY:CH_BODY+len(ch_payload)]), 'Cave overlap!'
    img3[CH_SEAM:CH_SEAM+4] = struct.pack('<I', 0x14000000 | (((CH_BODY - CH_SEAM) // 4) & 0x3ffffff))
    img3[CH_BODY:CH_BODY+len(ch_payload)] = ch_payload
    assert img3[PDAF_SITE:PDAF_SITE+4] == PDAF_ORIG
    img3[PDAF_SITE:PDAF_SITE+4] = PDAF_MOV1800
    total_bytes = len(ml_payload) + s_hy['slot_hyst'][0] + len(ch_payload) + 4
    print(f'\n[Combined 4-Module Precision Stack] 0 cave/seam overlap, total = {total_bytes} bytes:')
    print(f'  1. MovLock  (0x395538, cave 0x1B78): {len(ml_payload):3d} B')
    print(f'  2. SlotHyst (0x3211D4, cave 0x1D20): {s_hy["slot_hyst"][0]:3d} B')
    print(f'  3. CellHyst (0x393BB8, cave 0x1E60): {len(ch_payload):3d} B')
    print(f'  4. PDAF-F18 (0x3745A8, inline 4 B ):   4 B')
    print(f'  Combined image sha256: {hashlib.sha256(bytes(img3)).hexdigest()[:12]} -> ALL PASS')


if __name__ == '__main__':
    main()
