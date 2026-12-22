"""N1 原生模块指令级验证（Unicorn，只读镜像；不接相机、不写设备）。

覆盖：
  A 单帧门控（录像态 / 主体 AF 门 / 子模式 / 分数 / 历史 / 跨格）× 原厂直通一致性
  A 无内存写入、读地址落在允许集合、sp/LR/callee-saved 不变
  B 真实闭环：原厂格矩形 → 模块 → 原厂 0x395354..0x395398 历史写回 → 下一帧读回
  B 静止抖动收敛；C 格内位移逐帧推进；D 反向保守；E 低分不放大步长
"""
from pathlib import Path
import struct

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM
from unicorn.unicorn_const import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm64_const import (
    UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X2, UC_ARM64_REG_X3, UC_ARM64_REG_X4,
    UC_ARM64_REG_X5, UC_ARM64_REG_X6, UC_ARM64_REG_X7, UC_ARM64_REG_X19, UC_ARM64_REG_X20,
    UC_ARM64_REG_X21, UC_ARM64_REG_X22, UC_ARM64_REG_X23, UC_ARM64_REG_X24, UC_ARM64_REG_X28,
    UC_ARM64_REG_SP, UC_ARM64_REG_LR,
)

ROOT = Path(__file__).resolve().parents[2]
APP = (ROOT / 'work/compress_pr_app.bin').read_bytes()
MODULE = (Path(__file__).resolve().parent / 'out/point.bin').read_bytes()
BASE, SITE, BODY = 0x11CA36000, 0x395350, 0x1B78
PAGE, CELL, CELLPAGE = 0x11CDCB000, 0x11CDC75B0, 0x11CDC7000
SHARED, OUT, CAM = 0x115C88000, 0x115C0C000, 0x1172BC3E0
STACK, SP = 0x120000000, 0x120008000
COMMIT, RETURN = 0x11CDCB354, 0x11CDCB398
SCORE, COLROW, HISTX, HISTY = 0x115C8A049, 0x115C8A053, 0x115C8A070, 0x115C8A080
OUTX, OUTY = 0x115C0CA00, 0x115C0CA02
SENTINEL = 0x12000F000
ALLOWED = [(BASE + 0x1000, BASE + 0x5000), (STACK, STACK + 0xE000), (SHARED, SHARED + 0x4000),
           (PAGE, PAGE + 0x2000), (0x1172B0000, 0x1172D0000)]
CW, CH = 96, 120


def target(word, pc):
    imm = word & 0x3FFFFFF
    return pc + (imm - 0x4000000 if imm & 0x2000000 else imm) * 4


def precheck():
    assert len(APP) == 36_160_000 and APP[SITE:SITE + 4].hex() == 'e04b40f9'
    assert not any(APP[BODY:BODY + 0x1A0])
    assert 0 < len(MODULE) <= 0x1A0 and len(MODULE) % 4 == 0
    assert target(struct.unpack('<I', MODULE[-4:])[0], BASE + BODY + len(MODULE) - 4) == COMMIT


def machine():
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for base, size in [(BASE + 0x1000, 0x4000), (PAGE, 0x2000), (CELLPAGE, 0x1000),
                       (SHARED, 0x4000), (OUT, 0x1000), (0x1172B0000, 0x20000),
                       (STACK, 0xE000), (0x12000E000, 0x2000)]:
        uc.mem_map(base, size)
    uc.mem_write(BASE + BODY, MODULE)
    uc.mem_write(PAGE, APP[0x395000:0x397000])
    uc.mem_write(CELLPAGE, APP[0x391000:0x392000])
    uc.mem_write(SENTINEL, b'\xc0\x03\x5f\xd6')
    return uc


def run_to(uc, begin, stop, count=600):
    hit = []

    def code(u, addr, size, _):
        if addr == stop:
            hit.append(addr)
            u.emu_stop()

    hook = uc.hook_add(UC_HOOK_CODE, code)
    try:
        uc.emu_start(begin, 0, count=count)
    finally:
        uc.hook_del(hook)
    assert hit, 'did not reach 0x%X' % stop


def stock_rect(uc, col, row, bx, by):
    """真实 0x3915B0：sp+0xD8..0xDE = 选中格矩形。"""
    uc.mem_write(SP, struct.pack('<QQ', SP + 0xDC, SP + 0xDE))
    for reg, val in [(UC_ARM64_REG_X0, col), (UC_ARM64_REG_X1, row), (UC_ARM64_REG_X2, bx),
                     (UC_ARM64_REG_X3, by), (UC_ARM64_REG_X4, CW), (UC_ARM64_REG_X5, CH),
                     (UC_ARM64_REG_X6, SP + 0xD8), (UC_ARM64_REG_X7, SP + 0xDA),
                     (UC_ARM64_REG_SP, SP), (UC_ARM64_REG_LR, SENTINEL)]:
        uc.reg_write(reg, val)
    run_to(uc, CELL, SENTINEL, 400)
    return struct.unpack('<4H', uc.mem_read(SP + 0xD8, 8))


def center(rect):
    return (rect[0] + rect[1]) >> 1, (rect[2] + rect[3]) >> 1


def commit(uc):
    """真实 0x395354..0x395398：5 槽历史右移 + 写 out。"""
    run_to(uc, COMMIT, RETURN)


def begin(uc, *, recording=8, gate=1, submode=2, score=60, prev=(160, 120), prev2=None,
          col=6, row=2):
    prev2 = prev2 or prev
    uc.mem_write(COLROW, bytes([col, row]))
    uc.mem_write(SCORE, b'\x00')
    for slot, now, then in ((HISTX, prev[0], prev2[0]), (HISTY, prev[1], prev2[1])):
        uc.mem_write(slot, struct.pack('<6H', now, then, then, 0, 0, 0))
    uc.mem_write(OUTX, b'\xde\xad')
    uc.mem_write(CAM + 0xAA0, bytes([recording]))
    uc.mem_write(CAM + 0x2E74, struct.pack('<I', gate))
    uc.mem_write(CAM + 0x2E28, struct.pack('<I', submode))
    uc.mem_write(CAM + 0x2E30, struct.pack('<HH', 160, 120))
    uc.mem_write(SP + 0x90, struct.pack('<Q', PAGE))
    uc.mem_write(SP + 0x98, struct.pack('<Q', OUTX))
    uc.mem_write(SP + 0xA0, struct.pack('<I', score))
    return stock_rect(uc, col, row, 160, 120)


def module(uc, score, point, watch=None):
    reads, writes = [], []
    h1 = uc.hook_add(UC_HOOK_MEM_WRITE, lambda u, a, ad, s, v, _: writes.append(ad))
    h2 = uc.hook_add(UC_HOOK_MEM_READ, lambda u, a, ad, s, v, _: reads.append(ad))
    try:
        for reg, val in [(UC_ARM64_REG_X1, point[0]), (UC_ARM64_REG_X2, point[1]),
                         (UC_ARM64_REG_X19, OUTY), (UC_ARM64_REG_X20, CW),
                         (UC_ARM64_REG_X21, CH), (UC_ARM64_REG_X22, 160),
                         (UC_ARM64_REG_X23, 120), (UC_ARM64_REG_X24, PAGE),
                         (UC_ARM64_REG_X28, PAGE), (UC_ARM64_REG_SP, SP),
                         (UC_ARM64_REG_LR, SENTINEL)]:
            uc.reg_write(reg, val)
        run_to(uc, BASE + BODY, COMMIT, 500)
        out = uc.reg_read(UC_ARM64_REG_X1), uc.reg_read(UC_ARM64_REG_X2)
        state = (uc.reg_read(UC_ARM64_REG_SP), uc.reg_read(UC_ARM64_REG_LR),
                 uc.reg_read(UC_ARM64_REG_X19), uc.reg_read(UC_ARM64_REG_X24))
    finally:
        uc.hook_del(h1)
        uc.hook_del(h2)
    if watch is not None:
        watch.update(reads=reads, writes=writes)
    return out, state


def step(uc, bx, score=60, by=120):
    """一帧真实闭环：原厂格矩形 → 模块 → 原厂历史写回。"""
    rect = stock_rect(uc, 6, 2, bx, by)
    uc.mem_write(SP + 0xA0, struct.pack('<I', score))
    point, _ = module(uc, score, center(rect))
    commit(uc)
    return point[0]


def inside(addr):
    return any(lo <= addr < hi for lo, hi in ALLOWED)


STOCK_CASES = [
    ('非录像态', dict(recording=0)),
    ('主体 AF 门=0', dict(gate=0)),
    ('子模式=3', dict(submode=3)),
    ('子模式=5', dict(submode=5)),
    ('分数=0', dict(score=0)),
    ('分数=101', dict(score=101)),
    ('无历史', dict(prev=(0, 0))),
    ('历史不在选中格（跨格）', dict(prev=(1200, 120))),
]


def main():
    precheck()
    for name, kw in STOCK_CASES:
        uc = machine()
        watch = {}
        rect = begin(uc, **kw)
        cand = center(rect)
        point, state = module(uc, kw.get('score', 60), cand, watch)
        assert point == cand, f'{name}: {point} != 原厂 {cand}'
        assert state == (SP, SENTINEL, OUTY, PAGE)
        assert not watch['writes'], f'{name}: 模块写了内存'
        bad = [a for a in watch['reads'] if not inside(a)]
        assert not bad, f'{name}: 越界读 0x{bad[0]:X}'
        print(f'  A {name} → 原厂直通 {point}')

    uc = machine()
    begin(uc, prev=(160, 120))
    xs = [step(uc, v) for v in (160, 163, 157, 162, 158, 161, 159, 160, 162, 158)]
    assert max(xs) - min(xs) < 6, xs
    print(f'  B 静止抖动 157..163 → 输出 {min(xs)}..{max(xs)}')

    uc = machine()
    begin(uc, prev=(160, 120), prev2=(160, 120))
    seq = [step(uc, 200) for _ in range(5)]
    assert seq[0] > 160 and seq == sorted(seq) and seq[-1] <= 200, seq
    assert seq[-1] >= 195, seq
    print(f'  C 格内 160→200 逐帧: {seq}')

    uc = machine()
    begin(uc, prev=(200, 120), prev2=(200, 120))
    cur, steps = None, []
    for value in (170, 200, 170, 200, 170):
        now = step(uc, value)
        steps.append(None if cur is None else abs(now - cur))
        cur = now
    real = [s for s in steps if s is not None]
    assert all(s <= 12 for s in real), real
    print(f'  D 反向/折返步长: {real}')

    uc = machine()
    begin(uc, prev=(160, 120), prev2=(140, 120))
    low = step(uc, 200, score=5)
    uc2 = machine()
    begin(uc2, prev=(160, 120), prev2=(140, 120))
    high = step(uc2, 200, score=60)
    assert low - 160 < high - 160, (low, high)
    print(f'  E 低分 {low} < 高分 {high}（同 40 单位格内位移）')

    print(f'PASS · 8 门控直通 + B/C/D/E 四项闭环（模块 {len(MODULE)} B）')


if __name__ == '__main__':
    main()
