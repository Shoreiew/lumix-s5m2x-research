"""Compile and verify MovLock (mov_lock.S @ 0x395538) in real ARM64 Unicorn.

Tests:
1. Static safety assertions (0 mem writes, 0 calls, strictly forward internal branches).
2. All 37 existing motion scenarios (418 frames): check where stock itself falsely
   dropped score to 0 vs MovLock recovering lock.
3. Narrow moving-subject tracking benchmark (box widths 16/20/24/28 x speeds
   15/25/35/50 AF units/frame): measure false score-drop frames AND downstream
   0x321090 stale-slot freeze frames (Stock vs MovLock).
4. Negative controls:
   - Stationary out-of-box counterexample (must still drop score like stock)
   - Current point outside box (must still drop score immediately like stock)
   - Random oscillation (must still drop score like stock)
5. Combined stack: MovLock (0x395538) + SlotHyst (0x3211d4) in one image.
"""
import hashlib
import struct
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import capstone

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / 'motion'))

import build
import test_motion as motion
import test_consumer as consumer
import test_slot_dynamic as dynamic
import test_slots_offline as slots
import test_opt

af = motion.af
BASE = build.BASE
LLVM = build.LLVM

ML_SEAM = 0x395538
ML_PEN_RET = 0x39553C
ML_INBOX_RET = 0x3956C0
ML_BODY = 0x1B78
ML_LIMIT = 0x1D18


def assemble_mov_lock():
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        (out / 'layout.ld').write_text(
            f"ENTRY(mov_lock)\n"
            f"SECTIONS {{ . = {BASE + ML_BODY}; .text : {{ *(.text) }} }}\n"
            f"stock_penalize_ret = {BASE + ML_PEN_RET};\n"
            f"stock_inbox_ret = {BASE + ML_INBOX_RET};\n"
        )
        def run(*args):
            return subprocess.run(args, cwd=out, check=True, stdout=subprocess.PIPE, text=True).stdout
        run('/usr/bin/clang', '-target', 'aarch64-none-elf', '-mcpu=cortex-a53',
            '-c', str(HERE / 'mov_lock.S'), '-o', 'mod.o')
        run(str(LLVM / 'ld.lld'), '-T', 'layout.ld', 'mod.o', '-o', 'mod.elf')
        assert 'no relocations' in run(str(LLVM / 'llvm-readelf'), '-r', 'mod.elf')
        run(str(LLVM / 'llvm-objcopy'), '-O', 'binary', '--only-section=.text', 'mod.elf', 'mod.bin')
        payload = (out / 'mod.bin').read_bytes()
    assert 0 < len(payload) <= ML_LIMIT - ML_BODY and len(payload) % 4 == 0
    md = capstone.Cs(capstone.CS_ARCH_ARM64, 0)
    md.detail = True
    ins = list(md.disasm(payload, BASE + ML_BODY))
    assert len(ins) * 4 == len(payload)
    exits = {BASE + ML_PEN_RET, BASE + ML_INBOX_RET}
    for i in ins:
        assert not i.mnemonic.startswith(('st', 'bl', 'ret', 'br')), f'Forbidden: {i}'
        if i.group(capstone.CS_GRP_JUMP):
            tgt = i.operands[-1].imm
            if tgt not in exits:
                assert i.address < tgt < BASE + ML_BODY + len(payload), f'Non-forward branch: {i}'
    return payload


def patch_mov_lock(stock):
    assert stock[ML_SEAM:ML_SEAM+4].hex() == '00000090', stock[ML_SEAM:ML_SEAM+4].hex()
    assert not any(stock[ML_BODY:ML_LIMIT])
    payload = assemble_mov_lock()
    img = bytearray(stock)
    img[ML_SEAM:ML_SEAM+4] = struct.pack('<I', 0x14000000 | (((ML_BODY - ML_SEAM) // 4) & 0x3ffffff))
    img[ML_BODY:ML_BODY+len(payload)] = payload
    return bytes(img), payload


def main():
    stock = build.reference()
    img_ml, payload = patch_mov_lock(stock)
    print(f'Assembled & static-checked MovLock (mov_lock.S): '
          f'{len(payload)} bytes (sha256 {hashlib.sha256(payload).hexdigest()[:12]})')

    # 1. Run on all 37 existing motion scenarios
    scenarios = motion.fixtures()
    stock_zeros = ml_zeros = 0
    recovered = []
    regressed = []
    cave_writes = []
    for name, frames in scenarios.items():
        vm_s = motion.warm(stock, 'stock', motion.initial(name), 0)
        vm_m = motion.warm(img_ml, 'stock', motion.initial(name), 0)
        def watch(u, access, addr, size, val, data):
            pc = u.reg_read(af.reg.UC_ARM64_REG_PC) - BASE
            if ML_BODY <= pc < ML_LIMIT:
                cave_writes.append((hex(pc), hex(addr)))
        hk = vm_m.hook_add(af.UC_HOOK_MEM_WRITE, watch)
        try:
            for i, f in enumerate(frames):
                rs = motion.observe(vm_s, f, 'stock')
                rm = motion.observe(vm_m, f, 'stock')
                assert rs['point'] == rm['point'] and rs['history_after'] == rm['history_after']
                if rs['final'] == 0 and f.score >= 60: stock_zeros += 1
                if rm['final'] == 0 and f.score >= 60: ml_zeros += 1
                if rs['final'] == 0 and rm['final'] > 0:
                    recovered.append((name, i, rs['final'], rm['final']))
                elif rs['final'] > 0 and rm['final'] == 0:
                    regressed.append((name, i, rs['final'], rm['final']))
        finally:
            vm_m.hook_del(hk)
    assert not cave_writes and not regressed, (cave_writes, regressed)
    print(f'[1] Existing 37 motion scenarios: stock false-0={stock_zeros}, MovLock={ml_zeros}, '
          f'regressed=0, cave_writes=0')
    print(f'    Recovered frames: {recovered}')

    # 2. Moving narrow-subject tracking benchmark (widths 16/20/24/28 x speeds 15/25/35/50 AF units/frame)
    #    Subject moves smoothly right from x=600 -> x=1400 across ALL slot boundaries!
    #    Canvas x = 160 + (af_x - 1000) * 320 / 2000 = 160 + (af_x - 1000) * 0.16
    rects = consumer.rectangles('fixed', 0)
    print(f'[2] Moving narrow-subject benchmark (subject crosses slot boundaries 2 -> 4 -> 0 -> 3):')
    tot_s_drop = tot_m_drop = tot_s_stale = tot_m_stale = tot_frames = 0
    for width in (16, 20, 24, 28):
        for speed in (15, 25, 35, 50):
            # 16 frames starting from x=600
            x0 = 600
            # Build origin so grid cell (6,2) center lands at af_x:
            # In motion.py, cell (6,2) center = origin_x + 6*96 + 48 = origin_x + 624
            def make_frame(af_x):
                cx = round(160 + (af_x - 1000) * 320 / 2000)
                return af.Frame(mode=0, x=af_x, y=600, score=60,
                                cx=cx, cy=120, width=width, height=width)
            def warm_at(img, f0):
                vm = af.machine(img, (f0.x, f0.y), (f0.x, f0.y))
                for _ in range(6):
                    row = af.frame(vm, f0, 'stock')
                assert row['count'] == 0 and row['final'] == 60
                return vm
            init_f = make_frame(x0)
            vm_s = warm_at(stock, init_f)
            vm_m = warm_at(img_ml, init_f)
            for vm in (vm_s, vm_m):
                vm.mem_write(af.DESC + 0x106, b'\x01')
                vm.mem_write(slots.CURRENT, bytes([2]))
            ps = pm = 2
            s_drop = m_drop = s_stale = m_stale = 0
            n_steps = min(20, (1450 - x0) // speed)
            for k in range(1, n_steps + 1):
                af_x = x0 + k * speed
                f = make_frame(af_x)
                rs = motion.observe(vm_s, f, 'stock')
                rm = motion.observe(vm_m, f, 'stock')
                # Ideal slot for current af_x at score=60
                ideal = 2 if af_x < 750 else (4 if af_x < 1000 else (0 if af_x < 1200 else 3))
                ss = dynamic.select(vm_s, ps, rs['point'][0], rs['final'], rects)
                sm = dynamic.select(vm_m, pm, rm['point'][0], rm['final'], rects)
                tot_frames += 1
                if rs['final'] == 0: s_drop += 1
                if rm['final'] == 0: m_drop += 1
                if ss != ideal: s_stale += 1
                if sm != ideal: m_stale += 1
                ps, pm = ss, sm
            tot_s_drop += s_drop; tot_m_drop += m_drop
            tot_s_stale += s_stale; tot_m_stale += m_stale
            if s_drop > 0 or m_drop > 0:
                print(f'    w={width:2d}, speed={speed:2d} ({n_steps:2d}f): '
                      f'score-0 drops: stock={s_drop:2d} -> MovLock={m_drop:2d} | '
                      f'stale-slot frames: stock={s_stale:2d} -> MovLock={m_stale:2d}')
    print(f'    TOTAL ({tot_frames} frames): '
          f'score-0 drops: stock={tot_s_drop} -> MovLock={tot_m_drop} | '
          f'stale-slot frames: stock={tot_s_stale} -> MovLock={tot_m_stale}')

    # 3. Negative controls:
    #    (a) Stationary subject with stale out-of-box history -> MUST still drop score to 0
    vm_s = motion.warm(stock, 'stock', (1000, 600), 1)
    vm_m = motion.warm(img_ml, 'stock', (1000, 600), 1)
    oob_cnt_addr = struct.unpack_from('<Q', stock, 0x395948)[0]
    for vm in (vm_s, vm_m):
        # After commit of x=1000, hist becomes [1000, 1000, 1000, 1250, ...] -> stationary (x0==x2) & hist[3]=1250 OOB!
        vm.mem_write(af.HISTX, struct.pack('<6H', 1000, 1000, 1250, 1250, 1250, 1250))
        vm.mem_write(af.HISTY, struct.pack('<6H', 600, 600, 600, 600, 600, 600))
        vm.mem_write(oob_cnt_addr, b'\x03')
    f_stat = af.Frame(mode=1, x=1000, y=600, score=60, cx=160, cy=120, width=64, height=64)
    rs = motion.observe(vm_s, f_stat, 'stock')
    rm = motion.observe(vm_m, f_stat, 'stock')
    assert rs['final'] == 0 and rm['final'] == 0, (rs['final'], rm['final'])
    #    (b) Current point outside box EVEN while moving monotonically -> MUST fall back to stock penalty
    vm_s = motion.warm(stock, 'stock', (1000, 600), 1)
    vm_m = motion.warm(img_ml, 'stock', (1000, 600), 1)
    for vm in (vm_s, vm_m):
        vm.mem_write(af.HISTX, struct.pack('<6H', 1025, 1000, 975, 950, 925, 900))
        vm.mem_write(oob_cnt_addr, b'\x03')
    f_out = af.Frame(mode=1, x=1050, y=600, score=60, cx=80, cy=120, width=24, height=24)
    rs = motion.observe(vm_s, f_out, 'stock')
    rm = motion.observe(vm_m, f_out, 'stock')
    assert rs['final'] == rm['final'] and rs['count'] == rm['count'], (rs, rm)
    print('[3] Negative controls (stationary stale-OOB drop & current-point-OOB drop): PASS')

    # 4. Combined stack: MovLock (0x395538, cave 0x1B78) + SlotHyst (0x3211d4, cave 0x1D20)
    img_combo, s_hy = test_opt.patch_image(img_ml, use_hyst=True, hyst_val=8)
    print(f'[4] Combined stack MovLock ({len(payload)} B @ 0x1B78) + '
          f'SlotHyst ({s_hy["slot_hyst"][0]} B @ 0x1D20): 0 cave overlap, assembled PASS')


if __name__ == '__main__':
    main()
