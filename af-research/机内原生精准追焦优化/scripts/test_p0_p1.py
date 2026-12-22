"""Unicorn verification & EL3 v4 rampatch builder for:
- Track P0 (20 B inline, 0 cave, 5 descriptors):
    * PDAF-60Hz: 0x38975C cmp w0,#0x1e -> cmp w0,#0x3c (full 60Hz PDAF in 60p rec)
    * S1R2-AFC : 0x326EC8/0x326FD8/0x327000 ldrh w20,[x3,#0x1db2/b0/ae] -> mov w20,#5
                 0x346C64 ldrh w1,[x1,#0x16a0] -> mov w1,#65
- Track P1 (B3v2 41x19 fine PD-zone override relocated to cave 0x1F00, 888 B):
    * Zero overlap with MovLock (0x1B78), SlotHyst (0x1D20), CellHyst (0x1E60).
    * Core seams: 0x38A098, 0x38A0E0 -> bl 0x11CA37F00.
"""
import hashlib
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import capstone
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
import unicorn.arm64_const as reg

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import build
import build_rampatch as br

BASE = build.BASE
APP_PA = br.APP_PA
LLVM = build.LLVM

# Track P0 inline patches (0 cave!)
P0_PATCHES = [
    ('pdaf_60hz',    0x38975c, bytes.fromhex('1f780071'), struct.pack('<I', 0x7100f01f)),  # cmp w0, #0x3c
    ('s1r2_spd2',    0x326ec8, bytes.fromhex('74647b79'), struct.pack('<I', 0x528000b4)),  # mov w20, #5
    ('s1r2_spd1',    0x326fd8, bytes.fromhex('74607b79'), struct.pack('<I', 0x528000b4)),  # mov w20, #5
    ('s1r2_spd0',    0x327000, bytes.fromhex('745c7b79'), struct.pack('<I', 0x528000b4)),  # mov w20, #5
    ('s1r2_ctr65',   0x346c64, bytes.fromhex('21406d79'), struct.pack('<I', 0x52800821)),  # mov w1, #65
]

# Track P1: B3v2 relocated to 0x1F00 (888 B, zero overlap with 0x1B78..0x1ED0)
B3_CAVE = 0x1F00
B3_LIMIT = 0x2300
B3_SEAMS = [0x38A098, 0x38A0E0]


def verify_p0_unicorn(stock):
    patched = bytearray(stock)
    for name, off, orig, new in P0_PATCHES:
        got = stock[off:off+4]
        assert got == orig, f'{name} @ 0x{off:x}: got {got.hex()}, expect {orig.hex()}'
        patched[off:off+4] = new
    patched = bytes(patched)

    # Execute real 0x389744..0x38976c / 0x389ecc in Unicorn for fps = 24, 30, 60, 120
    def run_rate(img, fps):
        uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
        uc.mem_map(BASE + 0x389000, 0x10000)
        uc.mem_map(0x120000000, 0x10000)
        uc.mem_write(BASE + 0x389000, img[0x389000:0x38a000])
        cam = 0x120001000
        status = 0x120002000
        uc.mem_write(cam + 0xaa0, bytes([8]))  # recording state
        uc.mem_write(status + 0xc8, struct.pack('<I', fps))
        uc.reg_write(reg.UC_ARM64_REG_X3, cam)
        uc.reg_write(reg.UC_ARM64_REG_X1, status)
        uc.reg_write(reg.UC_ARM64_REG_W0, fps)
        uc.reg_write(reg.UC_ARM64_REG_W2, 0)  # skip=0
        uc.emu_start(BASE + 0x389744, BASE + 0x38959c)
        eff = struct.unpack('<I', uc.mem_read(status + 0xc8, 4))[0]
        half_flag = uc.reg_read(reg.UC_ARM64_REG_W27)
        return eff, half_flag

    print('[Track P0] PDAF-60Hz (4 B @ 0x38975C) + S1R2-AFC (4 x 4 B) Unicorn verification:')
    for fps in (24, 30, 60, 120):
        s_eff, s_hf = run_rate(stock, fps)
        p_eff, p_hf = run_rate(patched, fps)
        print(f'  fps={fps:3d} (rec): stock=({s_eff:2d}Hz, half={s_hf}) -> patched=({p_eff:2d}Hz, half={p_hf})')
        if fps <= 30:
            assert (s_eff, s_hf) == (p_eff, p_hf) == (fps, 0)
        elif fps == 60:
            assert (s_eff, s_hf) == (30, 1) and (p_eff, p_hf) == (60, 0)
        else:
            assert (s_eff, s_hf) == (p_eff, p_hf) == (60, 1)
    print('  S1R2-AFC sites (0x326EC8/FD8/7000 -> 5, 0x346C64 -> 65): 4/4 orig bytes matched -> PASS')


def build_and_verify_b3v2(stock):
    b3_script = ROOT / 'analysis/AI识别全景/drafts/14b/build_b3_v2_cave.py'
    ns = {'__file__': str(b3_script)}
    exec(b3_script.read_text(encoding='utf-8').split('def assemble')[0], ns)
    asm_src = ns['ASM']
    assert not any(stock[B3_CAVE:B3_LIMIT]), 'B3 cave 0x1F00 not empty!'
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        (out / 'b3.S').write_text(asm_src)
        (out / 'b3.ld').write_text(
            f'ENTRY(_start)\n'
            f'SECTIONS {{ . = {BASE + B3_CAVE}; .text : {{ *(.text) }} }}\n'
            f'F_388100 = {BASE + 0x388100};\n'
        )
        def run(*args):
            return subprocess.run(args, cwd=out, check=True, stdout=subprocess.PIPE, text=True).stdout
        run('/usr/bin/clang', '-target', 'aarch64-unknown-elf', '-mcpu=cortex-a53', '-c', 'b3.S', '-o', 'b3.o')
        run(str(LLVM / 'ld.lld'), '-T', 'b3.ld', 'b3.o', '-o', 'b3.elf')
        assert 'no relocations' in run(str(LLVM / 'llvm-readelf'), '-r', 'b3.elf')
        run(str(LLVM / 'llvm-objcopy'), '-O', 'binary', '--only-section=.text', 'b3.elf', 'b3.bin')
        payload = (out / 'b3.bin').read_bytes()
    assert len(payload) <= B3_LIMIT - B3_CAVE, len(payload)

    # Verify in real Unicorn: call B3v2 @ 0x1F00 with fake 0x388100 capture stub to verify
    # (1) valid subject rect -> exact 41x19 override & full restore of desc
    # (2) low score (<10) -> fallback with untouched desc
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for addr in (BASE, BASE + 0x388000, 0x115C80000, 0x1172B0000, 0x120000000, 0x120100000, 0x120200000):
        uc.mem_map(addr & ~0xffff, 0x20000)
    uc.mem_write(BASE + B3_CAVE, payload)
    # Minimal stub at 0x388100: copy desc+0x45..48, +0x56, +0x58 to capture buffer 0x120200000, return 0
    # Instead, just hook PC == BASE + 0x388100 and put `mov w0, #0; ret` there!
    uc.mem_write(BASE + 0x388100, struct.pack('<II', 0x52800000, 0xd65f03c0))
    captured = []
    def on_388100(u, addr, size, data):
        d = u.reg_read(reg.UC_ARM64_REG_X0)
        captured.append((bytes(u.mem_read(d + 0x45, 4)), u.mem_read(d + 0x56, 1)[0],
                         struct.unpack('<I', u.mem_read(d + 0x58, 4))[0]))
    uc.hook_add(4, on_388100, begin=BASE + 0x388100, end=BASE + 0x388100)  # UC_HOOK_CODE = 4

    DESC = 0x115C89050
    CAM = 0x1172BC3E0
    PBUF = 0x120100000
    QBUF = 0x120108000
    STAT = 0x120104000
    orig_rect = bytes([10, 5, 10, 5])
    uc.mem_write(DESC + 0x45, orig_rect)
    uc.mem_write(DESC + 0x56, bytes([3]))
    uc.mem_write(DESC + 0x58, struct.pack('<I', 2))
    uc.mem_write(CAM + 0x2E74, struct.pack('<I', 1))   # subject AF ON
    uc.mem_write(CAM + 0x2E02, struct.pack('<HH', 320, 240))  # ai_w, ai_h
    uc.mem_write(CAM + 0x2E2C, struct.pack('<HHHH', 160, 120, 32, 24))  # center subject box
    uc.mem_write(STAT + 0xC0, struct.pack('<Q', QBUF))
    uc.mem_write(QBUF + 0x7AF1, bytes([0, 0, 41, 19]))  # full PAS rect
    uc.mem_write(PBUF + 0x3188, bytes([1] * 779))       # full PD coverage

    # Case 1: score = 60 -> must override to 41x19 box around center (col~18, row~8, w~5, h~3) and restore desc!
    uc.mem_write(0x115C8A049, bytes([60]))
    uc.reg_write(reg.UC_ARM64_REG_SP, 0x120008000)
    uc.reg_write(reg.UC_ARM64_REG_X0, DESC)
    uc.reg_write(reg.UC_ARM64_REG_X1, PBUF)
    uc.reg_write(reg.UC_ARM64_REG_X2, STAT)
    uc.reg_write(reg.UC_ARM64_REG_X30, BASE + 0x388108)
    uc.emu_start(BASE + B3_CAVE, BASE + 0x388108)
    assert len(captured) == 1 and captured[0][1] == 1 and captured[0][2] == 1, captured
    r_ov = list(captured[0][0])
    assert 17 <= r_ov[0] <= 19 and 7 <= r_ov[1] <= 9 and 3 <= r_ov[2] <= 6 and 1 <= r_ov[3] <= 4, r_ov
    assert bytes(uc.mem_read(DESC + 0x45, 4)) == orig_rect
    assert uc.mem_read(DESC + 0x56, 1)[0] == 3

    # Case 2: score = 5 (<10) -> must fallback to original desc untouched!
    captured.clear()
    uc.mem_write(0x115C8A049, bytes([5]))
    uc.reg_write(reg.UC_ARM64_REG_SP, 0x120008000)
    uc.reg_write(reg.UC_ARM64_REG_X0, DESC)
    uc.reg_write(reg.UC_ARM64_REG_X1, PBUF)
    uc.reg_write(reg.UC_ARM64_REG_X2, STAT)
    uc.reg_write(reg.UC_ARM64_REG_X30, BASE + 0x388108)
    uc.emu_start(BASE + B3_CAVE, BASE + 0x388108)
    assert captured[0] == (orig_rect, 3, 2), captured

    print(f'[Track P1] B3v2 relocated to 0x{B3_CAVE:x} ({len(payload)} B, sha256 {hashlib.sha256(payload).hexdigest()[:12]}):')
    print(f'  Case 1 (center subject 32x24 on 320x240): 41x19 rect={r_ov}, count=1, restored=OK')
    print(f'  Case 2 (score<10 fallback)              : orig desc preserved -> PASS')
    return payload


def emit_rampatches(stock, b3_payload):
    out_root = HERE / 'out-precision'
    # 1. P0 single 20 B bundle (1 shutter press!)
    p0_sites = [(APP_PA + off, 4, new, orig) for _, off, orig, new in P0_PATCHES]
    p, sz, psha, dsha = br.emit_bundle(out_root / 'rampatch-p0', 'p0-60hz-s1r2afc', p0_sites)
    print(f'[Rampatch P0] {p}: {sz} B (5 descs, 1 batch), desc={dsha[:8]}, payload={psha[:8]}')

    # 2. P1 B3v2 split into 4 small <=256 B chunks + seams (each fits comfortably under USB budget)
    chunks = [(0, 224), (224, 224), (448, 224), (672, len(b3_payload) - 672)]
    for idx, (off, ln) in enumerate(chunks):
        part = b3_payload[off:off+ln]
        old = stock[B3_CAVE + off:B3_CAVE + off + ln]
        p, sz, psha, dsha = br.emit_bundle(out_root / f'rampatch-b3v2-p{idx+1}', f'b3v2-cave-p{idx+1}',
                                           [(APP_PA + B3_CAVE + off, ln, part, old)])
        print(f'[Rampatch P1.{idx+1}] {p}: {sz} B cave chunk @ 0x{B3_CAVE+off:x}')
    seam_sites = []
    for s in B3_SEAMS:
        bl = struct.pack('<I', 0x94000000 | (((B3_CAVE - s) // 4) & 0x3ffffff))
        seam_sites.append((APP_PA + s, 4, bl, stock[s:s+4]))
    p, sz, psha, dsha = br.emit_bundle(out_root / 'rampatch-b3v2-seams', 'b3v2-seams', seam_sites)
    print(f'[Rampatch P1.seams] {p}: {sz} B (2 core BL seams @ 0x38A098, 0x38A0E0)')


if __name__ == '__main__':
    stock = build.reference()
    verify_p0_unicorn(stock)
    b3_payload = build_and_verify_b3v2(stock)
    emit_rampatches(stock, b3_payload)
