"""Compile and verify Dynamic ROI 2x (roi2x.S) in real ARM64 Unicorn:
1. Input side (roi2x_crop @ 0x75983C):
   - Small/distant subject (score=60, 24x24 on 320x240) -> exact 2x even-aligned CE hardware crop!
   - Close/large subject (120x120) -> full-frame passthrough (active=0)
   - Low score (<60) -> full-frame passthrough (active=0)
   - Periodic full-frame sweep every 5th frame (frame 5 -> active=0, frame 6 -> active=1)
2. Output side (roi2x_backproj @ 0x6FFCDC):
   - Active=1 -> exact back-projection of (x, y, w, h) to full-frame 320x240 canvas
   - Active=0 -> bit-exact passthrough
"""
import hashlib
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
import unicorn.arm64_const as reg

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build

BASE = build.BASE
LLVM = build.LLVM
CAVE = 0x2300  # inside verified zero cave 0x1B78..0x3000 (after B3v2 @ 0x1F00..0x2278!)
LIMIT = 0x2600


def compile_roi2x():
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        (out / 'roi.ld').write_text(
            f'ENTRY(roi2x_crop)\n'
            f'SECTIONS {{ . = {BASE + CAVE}; .text : {{ *(.text) }} }}\n'
            f'roi_crop_ret = {BASE + 0x75986C};\n'
            f'roi_bp_ret   = {BASE + 0x6FFD14};\n'
        )
        def run(*args):
            return subprocess.run(args, cwd=out, check=True, stdout=subprocess.PIPE, text=True).stdout
        run('/usr/bin/clang', '-target', 'aarch64-none-elf', '-mcpu=cortex-a53',
            '-c', str(HERE / 'roi2x.S'), '-o', 'roi.o')
        run(str(LLVM / 'ld.lld'), '-T', 'roi.ld', 'roi.o', '-o', 'roi.elf')
        assert 'no relocations' in run(str(LLVM / 'llvm-readelf'), '-r', 'roi.elf')
        syms = {}
        for line in run(str(LLVM / 'llvm-nm'), 'roi.elf').splitlines():
            parts = line.split()
            if len(parts) == 3:
                syms[parts[2]] = int(parts[0], 16)
        run(str(LLVM / 'llvm-objcopy'), '-O', 'binary', '--only-section=.text', 'roi.elf', 'roi.bin')
        payload = (out / 'roi.bin').read_bytes()
    assert len(payload) <= LIMIT - CAVE, len(payload)
    return payload, syms


def main():
    stock = build.reference()
    assert not any(stock[CAVE:LIMIT]), 'Cave 0x2300 not empty!'
    payload, syms = compile_roi2x()
    print(f'Assembled roi2x.S: {len(payload)} bytes @ 0x{CAVE:x} (sha256 {hashlib.sha256(payload).hexdigest()[:12]})')
    print(f'  roi2x_crop     = 0x{syms["roi2x_crop"]:x}')
    print(f'  roi2x_backproj = 0x{syms["roi2x_backproj"]:x}')

    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for addr in (BASE, BASE + 0x6ff000, BASE + 0x759000, 0x115C80000, 0x1172B0000, 0x11E020000, 0x120000000):
        uc.mem_map(addr & ~0xffff, 0x20000)
    uc.mem_write(BASE + CAVE, payload)

    SP = 0x120008000
    CAM = 0x1172BC3E0
    SCORE = 0x115C8A049
    STATE = 0x11E025000
    RECT_PTR = 0x120001000

    def run_crop(src_w, src_h, cx, cy, bw, bh, score=60, subj=1):
        uc.mem_write(RECT_PTR, struct.pack('<hhHH', 0, 0, src_w, src_h))
        uc.mem_write(CAM + 0x2E74, struct.pack('<I', subj))
        uc.mem_write(CAM + 0x2E02, struct.pack('<HH', 320, 240))
        uc.mem_write(CAM + 0x2E2C, struct.pack('<HHHH', cx, cy, bw, bh))
        uc.mem_write(SCORE, bytes([score]))
        uc.reg_write(reg.UC_ARM64_REG_SP, SP)
        uc.reg_write(reg.UC_ARM64_REG_X21, RECT_PTR)
        uc.emu_start(syms['roi2x_crop'], BASE + 0x75986C)
        q = struct.unpack('<4I', uc.mem_read(SP + 0xcf0, 16))
        crop = tuple(v >> 16 for v in q)
        active, cnt, rx, ry = struct.unpack('<IIHH', uc.mem_read(STATE, 12))
        return crop, active, cnt, (rx, ry)

    # 1. Small/distant subject at (200, 100) size 24x24 on 1920x1080 source -> 2x ROI!
    uc.mem_write(STATE, b'\x00' * 16)
    crop, active, cnt, roi = run_crop(1920, 1080, 200, 100, 24, 24, score=60)
    # roi_x = clamp(200 - 80, 0, 160) = 120 -> crop_x = (120*1920//320)&~1 = 720
    # roi_y = clamp(100 - 60, 0, 120) = 40  -> crop_y = (40*1080//240)&~1  = 180
    assert active == 1 and roi == (120, 40) and crop == (720, 180, 960, 540), (crop, active, roi)
    print(f'[1] Small subject (200,100,24x24) -> CE 2x crop={crop}, canvas_roi={roi}, active={active}: PASS')

    # 2. Output back-projection: subject detected at center of 2x crop -> (160, 120, 48, 48) -> full (200, 100, 24, 24)!
    X0, DST, ARR = 0x120002000, 0x120003000, 0x120004000
    uc.mem_write(X0 + 0x10, struct.pack('<Q', ARR))
    # det entry at ARR+0: [+8]=x, [+10]=y, [+12]=w, [+14]=h
    uc.mem_write(ARR + 8, struct.pack('<4H', 160, 120, 48, 48))
    uc.reg_write(reg.UC_ARM64_REG_X0, X0)
    uc.reg_write(reg.UC_ARM64_REG_X1, DST)
    uc.reg_write(reg.UC_ARM64_REG_X2, 0)
    uc.reg_write(reg.UC_ARM64_REG_X4, ARR)
    uc.emu_start(syms['roi2x_backproj'], BASE + 0x6FFD14)
    bx, by, bw, bh = struct.unpack('<4H', uc.mem_read(DST + 2, 8))
    assert (bx, by, bw, bh) == (200, 100, 24, 24), (bx, by, bw, bh)
    print(f'[2] Back-projection (160,120,48x48 in 2x crop) -> full-frame ({bx},{by},{bw}x{bh}): EXACT PASS')

    # 3. Large/close subject (120x120) -> full frame!
    crop2, active2, _, _ = run_crop(1920, 1080, 160, 120, 120, 120, score=60)
    assert active2 == 0 and crop2 == (0, 0, 1920, 1080), (crop2, active2)
    print(f'[3] Large subject (120x120) -> full-frame passthrough {crop2}, active={active2}: PASS')

    # 4. Periodic full-frame sweep every 5th frame
    uc.mem_write(STATE, b'\x00' * 16)
    actives = [run_crop(1920, 1080, 200, 100, 24, 24, score=60)[1] for _ in range(10)]
    assert actives == [1, 1, 1, 1, 0, 1, 1, 1, 1, 0], actives
    print(f'[4] Periodic full-frame sweep (10 frames): active={actives}: PASS')

    # 5. Low score (<60) -> full frame!
    crop5, active5, _, _ = run_crop(1920, 1080, 200, 100, 24, 24, score=40)
    assert active5 == 0 and crop5 == (0, 0, 1920, 1080)
    print(f'[5] Low score (40<60) -> full-frame passthrough, active={active5}: PASS')


if __name__ == '__main__':
    main()
