"""Compile, Unicorn-verify, and emit EL3 v4 rampatch for TailZero (tail_zero.S @ 0x6FFD2C).
Cave: 0x2520..0x25A0 (inside verified zero cave 0x1B78..0x3000, zero overlap with
MovLock 0x1B78, SlotHyst 0x1D20, CellHyst 0x1E60, B3v2 0x1F00, ROI2x 0x2300!).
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
import build_rampatch as br

BASE = build.BASE
APP_PA = br.APP_PA
LLVM = build.LLVM
SEAM = 0x6FFD2C
RET = 0x6FFD30
CAVE = 0x2520
LIMIT = 0x25A0


def compile_tz():
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        (out / 'tz.ld').write_text(
            f'ENTRY(tail_zero)\n'
            f'SECTIONS {{ . = {BASE + CAVE}; .text : {{ *(.text) }} }}\n'
            f'tz_ret_page = {BASE + 0x6ff000};\n'
            f'tz_ret      = {BASE + RET};\n'
        )
        def run(*args):
            return subprocess.run(args, cwd=out, check=True, stdout=subprocess.PIPE, text=True).stdout
        run('/usr/bin/clang', '-target', 'aarch64-none-elf', '-mcpu=cortex-a53',
            '-c', str(HERE / 'tail_zero.S'), '-o', 'tz.o')
        run(str(LLVM / 'ld.lld'), '-T', 'tz.ld', 'tz.o', '-o', 'tz.elf')
        assert 'no relocations' in run(str(LLVM / 'llvm-readelf'), '-r', 'tz.elf')
        run(str(LLVM / 'llvm-objcopy'), '-O', 'binary', '--only-section=.text', 'tz.elf', 'tz.bin')
        payload = (out / 'tz.bin').read_bytes()
    assert len(payload) <= LIMIT - CAVE, len(payload)
    return payload


def main():
    stock = build.reference()
    assert stock[SEAM:SEAM+4].hex() == '00000090', stock[SEAM:SEAM+4].hex()
    assert not any(stock[CAVE:LIMIT]), 'Cave 0x2520 not empty!'
    payload = compile_tz()
    print(f'Assembled tail_zero.S: {len(payload)} bytes @ 0x{CAVE:x} (sha256 {hashlib.sha256(payload).hexdigest()[:12]})')

    # Verify in real Unicorn for count = 0, 1, 5, 39, 40:
    # Pre-fill all 40 slots (buf+0x0C..0x1EC) with 0xAA, keep header (+0..0x0B) & footer (+0x1EC..0x203) as 0x55.
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for addr in (BASE, BASE + 0x6ff000, 0x120000000):
        uc.mem_map(addr & ~0xffff, 0x20000)
    uc.mem_write(BASE + CAVE, payload)
    BUF = 0x120001000
    # Put BUF pointer at [BASE + 0x6ffda8]
    uc.mem_write(BASE + 0x6ffda8, struct.pack('<Q', BUF))

    for count in (0, 1, 5, 39, 40):
        init = bytearray(b'\x55' * 0x0C + b'\xAA' * (40 * 12) + b'\x55' * (0x204 - 0x1EC))
        uc.mem_write(BUF, bytes(init))
        uc.reg_write(reg.UC_ARM64_REG_X19, BASE + 0x6ff000)
        uc.reg_write(reg.UC_ARM64_REG_W5, count)
        uc.emu_start(BASE + CAVE, BASE + RET)
        out = bytes(uc.mem_read(BUF, 0x204))
        assert uc.reg_read(reg.UC_ARM64_REG_X0) == BASE + 0x6ff000
        assert out[:0x0C] == b'\x55' * 0x0C, 'header touched!'
        assert out[0x1EC:] == b'\x55' * (0x204 - 0x1EC), 'footer touched!'
        assert out[0x0C:0x0C + count * 12] == b'\xAA' * (count * 12), f'valid slots touched at count={count}!'
        assert out[0x0C + count * 12:0x1EC] == b'\x00' * ((40 - count) * 12), f'tail not zeroed at count={count}!'
    print('[Unicorn] count=0, 1, 5, 39, 40: valid boxes preserved, all ghost tail slots zeroed, header/footer untouched -> PASS')

    # Emit EL3 v4 rampatch bundle (caves first, seam last -> 1 tiny 64 B batch!)
    br_ins = struct.pack('<I', 0x14000000 | (((CAVE - SEAM) // 4) & 0x3ffffff))
    sites = [(APP_PA + CAVE, len(payload), payload, stock[CAVE:CAVE + len(payload)]),
             (APP_PA + SEAM, 4, br_ins, stock[SEAM:SEAM + 4])]
    p, sz, psha, dsha = br.emit_bundle(HERE / 'out-precision/rampatch-tailzero', 'tail_zero', sites)
    print(f'[Rampatch TailZero] {p}: {sz} B (2 descs, 1 batch), desc={dsha[:8]}, payload={psha[:8]}')


if __name__ == '__main__':
    main()
