"""Continuous, isolated mode-0 AF slot replay on synthetic changing rectangles."""
from pathlib import Path
import json
import struct

from test_slot_guard import protect
import test_slots_offline as replay

af = replay.af
BRANCHES = ('stock', 'n1b', 'same', 'stale', 'checked', 'mixed')


def checked(point_frame, table_frame, *args):
    """The frame tags are synthetic provenance, not fields read from the camera."""
    if point_frame is None or table_frame is None or point_frame != table_frame:
        return None
    return protect(*args)


def table(i, moving):
    shift = (0, 9, -12, 19, -8, 3, -4, 15)[i % 8] if moving else 0
    half = 50 + (i % 5 if moving else 0)
    return {k: (x + shift - half, x + shift + half + (i % 2 if moving else 0))
            for k, x in replay.CENTRES.items()}


def select(vm, current, x, score, boxes):
    """Use the slot left by the previous call. Never replace the six-point history."""
    assert af.read(vm, replay.CURRENT, 'B')[0] == current
    saved = bytes(vm.mem_read(af.OUTX, 5))
    history = af.history(vm)
    assert saved[4] == score
    for slot, pair in boxes.items():
        vm.mem_write(replay.TABLE + slot * 0x3CC + 0x340, struct.pack('<HH', *pair))
    vm.mem_write(af.OUTX, struct.pack('<H', x))
    vm.reg_write(af.reg.UC_ARM64_REG_X0, 0)
    vm.reg_write(af.reg.UC_ARM64_REG_LR, af.BASE + af.END)
    reads, writes = [], []

    def observe(uc, access, addr, size, value, data):
        if addr in (replay.CURRENT, af.OUTX, af.OUTX + 4):
            reads.append((addr, int.from_bytes(uc.mem_read(addr, size), 'little')))

    def record(uc, access, addr, size, value, data):
        if addr == replay.CURRENT:
            writes.append(value)

    hooks = [vm.hook_add(af.UC_HOOK_MEM_READ, observe), vm.hook_add(af.UC_HOOK_MEM_WRITE, record)]
    try:
        af.run_to(vm, af.BASE + replay.SLOT_ENTRY, af.BASE + af.END)
    finally:
        for hook in hooks:
            vm.hook_del(hook)
        vm.mem_write(af.OUTX, saved)
    expected = [(replay.CURRENT, current), (af.OUTX + 4, score)]
    if score >= 60:
        expected.append((af.OUTX, x))
    assert reads == expected, (reads, expected)
    slot = af.read(vm, replay.CURRENT, 'B')[0]
    assert writes == [slot] and 0 <= slot < 6
    assert score >= 60 or slot == current
    assert af.history(vm) == history
    return slot


def run(images, moving, initial):
    origin = (980, 600)
    vm, prior = {}, {}
    for k in BRANCHES:
        vm[k] = af.machine(images['n1b' if k == 'n1b' else 'stock'], origin, origin)
        vm[k].mem_write(af.DESC + 0x106, b'\x01')
        vm[k].mem_write(replay.CURRENT, bytes([initial]))
        prior[k] = initial
    previous = table(0, moving)
    result = []
    for i in range(48):
        boxes = table(i, moving)
        x = (1001, 997, 995, 1006, 991, 999, 1014, 984, 1189, 1200, 1195, 1171)[i % 12]
        score = (60, 59, 59, 61, 60, 60, 61, 59, 60, 60, 61, 60)[i % 12]
        f = af.Frame(mode=0, x=x, score=score)
        pts = {k: af.frame(vm[k], f, 'n1b' if k == 'n1b' else 'stock') for k in BRANCHES}
        stock, smoothed = pts['stock'], pts['n1b']
        for key in ('same', 'stale', 'checked', 'mixed'):
            assert pts[key] == stock
            assert af.history(vm['stock']) == af.history(vm[key])
        original, suggestion = stock['point'][0], smoothed['point'][0]
        src, alt = stock['final'], smoothed['final']
        options = dict(stock=original, n1b=suggestion)
        tags = {'same': i, 'stale': i-1, 'checked': i-1, 'mixed': (i, i-1, None, i)[i % 4]}
        for k, tag in tags.items():
            snapshot = boxes if tag == i else previous
            args = (original, suggestion, src, alt, stock['box'][:2], snapshot)
            proposal = protect(*args) if k == 'stale' else checked(i, tag, *args)
            options[k] = original if proposal is None else proposal
            if k != 'stale' and tag != i:
                assert options[k] == original
        slots = {k: select(vm[k], prior[k], options[k], pts[k]['final'], boxes) for k in BRANCHES}
        assert slots['stock'] == slots['same'] == slots['checked'] == slots['mixed'], (i, slots, options)
        result.append(dict(i=i, x=options, score=src, n1b_score=alt, prior=prior, slot=slots, mixed_table=tags['mixed']))
        prior, previous = slots, boxes
    return result


def verify():
    images = af.images()
    results = {}
    for moving in (False, True):
        seqs = [run(images, moving, start) for start in (0, 2, 3, 4, 5)]
        rows = [r for seq in seqs for r in seq]
        diffs = {k: sum(r['slot'][k] != r['slot']['stock'] for r in rows) for k in BRANCHES[1:]}
        low = sum(r['score'] < 60 and r['n1b_score'] < 60 and r['slot']['stock'] != r['slot']['n1b'] for r in rows)
        assert diffs['n1b'] > 0 and low > 0 and diffs['same'] == 0
        assert (diffs['stale'] > 0) == moving
        mixed_retained = sum(r['x']['mixed'] != r['x']['stock'] for r in rows)
        mixed_rejected = sum(r['mixed_table'] != r['i'] for r in rows)
        assert mixed_retained > 0 and mixed_rejected == 120
        summary = dict(frames=len(rows), disagreements=diffs, low_score_carryover=low,
                       mixed_retained=mixed_retained, mixed_rejected=mixed_rejected,
                       retained=sum(r['x']['same'] != r['x']['stock'] for r in rows),
                       score_changes=sum(r['score'] != r['n1b_score'] for r in rows))
        label = 'moving' if moving else 'fixed'
        print(label, summary)
        results[label] = dict(summary=summary, traces=seqs)
    return results


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions required')
    Path(__file__).with_name('dynamic-slots.json').write_text(json.dumps(verify(), indent=2)+'\n')
