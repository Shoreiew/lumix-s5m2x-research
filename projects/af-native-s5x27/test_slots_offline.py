"""Replay the S5M2X V2.7 AF point/score and independent stock slot consumer.

Use the existing local images and AF simulation API. No builds or device I/O.
Run from the repository root with the command in SLOTS-OFFLINE.md.
"""
import json
from pathlib import Path
import struct

import test_n11 as af


SLOT_ENTRY = 0x321090
CURRENT = 0x115C0C1E0 + 0x8E
TABLE = 0x115C0CA98
CENTRES = {2: 600, 4: 900, 0: 1100, 5: 1300}
START = 4
FIVE = (1190, 1000, 1000, 1000, 1000)
RESULT = Path(__file__).with_name('slots-offline.json')


def score_frame(uc, f, variant):
    path = []
    hook = uc.hook_add(af.UC_HOOK_CODE, lambda u, pc, size, data: path.append(pc - af.BASE))
    try:
        row = af.frame(uc, f, variant)
    finally:
        uc.hook_del(hook)
    assert path[0] == af.ENTRY and path[-1] == af.END and path.count(af.SELECT) == 1
    assert path[-2] == 0x377F98 and path.count(0x395398) == 1
    # The controlled SELECT entry is skipped by frame(), END is a stop address.
    row['frame_insns'] = len(path) - 2
    row['after_commit_insns'] = len(path) - 1 - path.index(0x395398)
    row['history_x'] = af.history(uc)[0]
    row['weight'] = af.read(uc, af.SCORE + 6, 'B')[0]
    assert row.pop('committed') == row['point']
    return row


def consume_slot(uc, row):
    """Run the unmodified selector against frame()'s own output, as in 805 §4."""
    uc.mem_write(af.DESC + 0x106, b'\x01')
    uc.mem_write(CURRENT, bytes([START]))
    for i, x in CENTRES.items():
        uc.mem_write(TABLE + i * 0x3CC + 0x340, struct.pack('<2H', x - 50, x + 50))
    uc.reg_write(af.reg.UC_ARM64_REG_X0, 0)
    # Reuse frame()'s mapped stop address as a return sentinel, never executed.
    uc.reg_write(af.reg.UC_ARM64_REG_LR, af.BASE + af.END)
    reads, stores, path = [], [], []
    watch = {CURRENT, af.OUTX, af.OUTX + 4, af.CAL + 0x62E0}

    def read(u, access, addr, size, value, data):
        if addr in watch:
            pc = u.reg_read(af.reg.UC_ARM64_REG_PC) - af.BASE
            reads.append((pc, addr, size, int.from_bytes(u.mem_read(addr, size), 'little')))

    def store(u, access, addr, size, value, data):
        if addr == CURRENT:
            stores.append((u.reg_read(af.reg.UC_ARM64_REG_PC) - af.BASE, size, value))

    hooks = [uc.hook_add(af.UC_HOOK_CODE, lambda u, pc, s, d: path.append(pc - af.BASE)),
             uc.hook_add(af.UC_HOOK_MEM_READ, read), uc.hook_add(af.UC_HOOK_MEM_WRITE, store)]
    try:
        af.run_to(uc, af.BASE + SLOT_ENTRY, af.BASE + af.END)
    finally:
        for hook in hooks:
            uc.hook_del(hook)
    assert path[0] == SLOT_ENTRY and path[-1] == af.END
    assert uc.reg_read(af.reg.UC_ARM64_REG_SP) == af.SP
    expected = [(0x3210A8, CURRENT, 1, START), (0x321134, af.OUTX + 4, 1, row['final']),
                (0x32113C, af.CAL + 0x62E0, 2, 60)]
    if row['final'] >= 60:
        expected.append((0x321148, af.OUTX, 2, row['point'][0]))
    assert reads == expected, reads
    slot = af.read(uc, CURRENT, 'B')[0]
    assert stores == [(0x3211D8, 1, slot)] and slot in range(6), stores
    assert af.read(uc, af.OUTX, 'HHB') == (*row['point'], row['final'])
    x_read = next((value for pc, addr, size, value in reads if addr == af.OUTX), None)
    if x_read is None:
        assert slot == START
    row.update(score_read=reads[1][-1], x_read=x_read, slot=slot, slot_insns=len(path) - 1)


def replay(imgs, name, previous_x, xs, mode=0, score=60):
    previous = (previous_x, 600)
    uc = af.machine(imgs[name], previous, previous)
    rows = []
    for x in xs:
        row = score_frame(uc, af.Frame(x=x, mode=mode, score=score), name)
        if mode == 0:
            consume_slot(uc, row)
        rows.append(row)
    return rows


def compare_slots():
    imgs = af.images()
    # The entire mapped page of the stock selector must match in every variant.
    page = slice(0x321000, 0x322000)
    assert all(img[page] == imgs['stock'][page] for img in imgs.values())
    pair = ('stock', 'n1b')
    mode1 = {v: replay(imgs, v, 1230, FIVE, mode=1) for v in pair}
    mode0 = {v: replay(imgs, v, 1230, FIVE) for v in imgs}
    for v, rows in mode0.items():
        scores = [r['final'] for r in rows]
        slots = [r['slot'] for r in rows]
        print(v, 'x', [r['point'][0] for r in rows], 'scores', scores, 'slots', slots,
              'frame', [r['frame_insns'] for r in rows], 'tail', [r['after_commit_insns'] for r in rows],
              'selector', [r['slot_insns'] for r in rows])
        assert all(r['raw'] == 60 for r in rows)
        assert scores == ([60, 60, 60, 0, 60] if v == 'n1' else [60] * 5)
        expected = {'stock': [0] * 5, 'n1': [3, 0, 0, 4, 0], 'n1o': [3, 0, 0, 0, 0]}
        if v in expected:
            assert slots == expected[v], (v, slots)
    for v in pair:
        for rows in (mode0[v], mode1[v]):
            assert [r['final'] for r in rows] == [60] * 5
            assert [r['point'][0] for r in rows] == (list(FIVE) if v == 'stock' else [1190, 1047, 1012, 1003, 1001])
    assert [r['slot'] for r in mode0['n1b']] == [r['slot'] for r in mode0['stock']]

    edges = []
    for previous_x, center in ((980, 1000), (1020, 1000), (1180, 1200)):
        for x in (center - 1, center, center + 1):
            for score in ((59, 60, 61) if previous_x == 980 and x == 1001 else (60,)):
                rows = {v: replay(imgs, v, previous_x, [x], score=score)[0] for v in pair}
                assert all(r['final'] == score == r['raw'] for r in rows.values())
                print('edge', previous_x, x, score, [(r['point'][0], r['slot']) for r in rows.values()])
                edges.append(dict(previous_x=previous_x, x=x, score=score, **rows))
    # Recorded from the stock selector, not a Python coordinate-to-slot model.
    assert [(e['stock']['slot'], e['n1b']['slot']) for e in edges] == [
        (4, 4), (0, 4), (4, 4), (0, 4), (0, 4),  # previous x=980
        (4, 0), (0, 0), (0, 0),                   # previous x=1020
        (0, 0), (3, 0), (3, 0),                   # previous x=1180
    ]
    for e in edges:
        assert all(e[v]['box'] == (800, 1200, 440, 760) for v in pair)
    assert [edges[i]['n1b']['x_read'] for i in (2, 3, 5, 9)] == [None, 985, 1015, 1185]
    return dict(fixture=dict(initial_slot=START, centers=CENTRES, half_width=50, threshold=60,
                             five_x=FIVE, five_previous_x=1230, y=600, col=6, row=2),
                mode1_scores_only=mode1, mode0_five=mode0, mode0_edges=edges)


def test_slots_offline():
    compare_slots()


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without -O for assertion-based verification')
    result = compare_slots()
    RESULT.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print('PASS', RESULT.name)
