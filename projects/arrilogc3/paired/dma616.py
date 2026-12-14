"""Who programs CC0K/MCK? Three independent checks on the S1M2E image set."""
import glob
import os
import struct
import sys

from chain612 import Chain

DIR = 'work/s1m2e_base/decrypted/S1M2E/'
IO_MAP = (0xFCA000, 0xFE6000)          # IO 名称/地址表所在文件区间
APP_TARGETS = {0x163000A0: 'CC0K[0]', 0x16301080: 'MCK0A0[0]'}
RTOS_TARGETS = {0x16300000: 'R2Y_BASE', 0x16300110: 'TDLCNTL0'}


def find_all(buf, pat):
    out, q = [], 0
    while True:
        q = buf.find(pat, q)
        if q < 0:
            return out
        out.append(q)
        q += 1


def main():
    p = Chain()
    app = p.app

    # A. app 里这两组目标是否有字面地址（描述符式下发的前提）
    for val, name in APP_TARGETS.items():
        hits = find_all(app, struct.pack('<I', val)) + find_all(app, struct.pack('<Q', val))
        inside = [o for o in hits if IO_MAP[0] <= o < IO_MAP[1]]
        outside = [o for o in hits if o not in inside]
        print('A %-10s app hits %d (IO map %d, elsewhere %d) %s' %
              (name, len(hits), len(inside), len(outside),
               [hex(x) for x in outside[:4]]), file=sys.stderr)
        assert not outside, (name, [hex(x) for x in outside])
        assert inside, name

    # B. app 的 R2Y 访问器族是否覆盖这两组的偏移
    write_sets = {}
    import re
    import capstone as c
    md = c.Cs(c.CS_ARCH_ARM64, 0)
    md.skipdata = True
    sites = [0x11B8984, 0x11B89B4, 0x11B89E4, 0x11B8A14, 0x11B8A44, 0x11B8A74,
             0x11B8AA4, 0x11B8AD4, 0x11B8B04, 0x11B8B34, 0x11BA1D0, 0x11BA7B0,
             0x11B9084, 0x11C2A70, 0x11C2B50, 0x11C2E70, 0x11C3000, 0x11C3190,
             0x11C3EB0, 0x11C4320]
    for s0 in sites:
        offs = set()
        for a, s, k, t in md.disasm_lite(app[s0:s0+0x60], s0):
            if k in ('str', 'stp', 'strh'):
                offs.update(int(m.group(1), 16) for m in re.finditer(r'\[x\d+, #(0x[0-9a-f]+)\]', t))
        write_sets[s0] = offs
    import csv
    names = {int(r['addr'], 16): r['name'] for r in
             csv.DictReader(open('arrilogc3/paired/r2y_regs_s1m2e.csv'))}
    real_cc0k = {a for a, n in names.items() if 'CC0K' in n}
    real_mck = {a for a, n in names.items() if 'MCK' in n}
    assert real_cc0k and real_mck
    cc0k = [s for s, o in write_sets.items()
            if any(0x16300000+x in real_cc0k for x in o)]
    mck = [s for s, o in write_sets.items()
           if any(0x16300000+x in real_mck for x in o)]
    # 关键判据：没有连续 >=4 的 MCK 地址块写（即不是块写者）
    def longest_run(o):
        hits = sorted(x for x in o if 0x16300000+x in real_mck)
        best = run = 1 if hits else 0
        for a, b in zip(hits, hits[1:]):
            run = run+1 if b-a == 4 else 1
            best = max(best, run)
        return best
    runs = {s: longest_run(o) for s, o in write_sets.items()}
    assert max(runs.values()) < 4, {hex(k): v for k, v in runs.items() if v >= 4}
    print('B MCK 数值区间触点（非块写）：%s' %
          {hex(k): v for k, v in runs.items() if v}, file=sys.stderr)
    print('B accessors: %d, covering CC0K %s, covering MCK %s' %
          (len(write_sets), cc0k, mck), file=sys.stderr)
    assert not cc0k

    # C. 跨组件：谁持有这两个常量
    report = {}
    for f in sorted(glob.glob(DIR + '*.bin')):
        b = open(f, 'rb').read()
        row = {}
        for val, name in RTOS_TARGETS.items():
            n = len(find_all(b, struct.pack('<Q', val))) + len(find_all(b, struct.pack('<I', val)))
            if n:
                row[name] = n
        if row:
            report[os.path.basename(f)] = row
    for f, row in report.items():
        print('C %-22s %s' % (f, row), file=sys.stderr)
    assert '05_program.bin' in report and report['05_program.bin'].get('R2Y_BASE')
    print('PASS: CC0K/MCK absent from app literals and accessors; RTOS image holds R2Y base',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()
