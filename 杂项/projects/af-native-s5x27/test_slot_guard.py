"""Pure offline suggestion gate for the isolated mode-0 consumer.

Keep the reference history and score. Only evaluate a proposed alternative x.
This file does not construct a camera component or model natural scheduling.
"""
from pathlib import Path
import json
import struct
import test_slots_offline as replay

af = replay.af
HERE = Path(__file__).resolve().parent
PAIRS = ((2, 4), (4, 0), (0, 5), (5, 2))


def protect(x, suggestion, stock_score, score, bounds, rects, *, mode=0):
    """Return None to abstain. Both coordinates and bounds are in AF units."""
    if mode != 0 or not rects or not bounds or stock_score != score or not 60 <= score <= 100:
        return None
    lo, hi = bounds
    if not (0 <= lo <= hi <= 65535 and 0 <= x <= 65535 and 0 <= suggestion <= 65535):
        return None
    for left, right in PAIRS:
        a, b = rects.get(left), rects.get(right)
        if not a or not b or not (0 <= a[0] < a[1] <= 65535 and 0 <= b[0] < b[1] <= 65535):
            return None
        pivot = (sum(a) + sum(b)) // 4
        if x < pivot:
            hi = min(hi, pivot - 1)
        else:
            lo = max(lo, pivot)
    return max(lo, min(hi, suggestion)) if lo <= hi else None


def verify():
    fixture = json.loads((HERE / 'slots-offline.json').read_text())
    rects = {k: (v - 50, v + 50) for k, v in replay.CENTRES.items()}
    assert protect(1001, 985, 60, 60, (800, 1200), rects) == 1000
    assert protect(999, 1015, 60, 60, (800, 1200), rects) == 999
    assert protect(1201, 1185, 60, 60, (800, 1150), rects) is None
    assert protect(1001, 985, 60, 59, (800, 1200), rects) is None
    assert protect(1001, 985, 60, 60, (800, 1200), {0: rects[0]}) is None
    assert protect(1001, 985, 60, 60, (800, 1200), rects, mode=1) is None
    image = af.build.reference()
    vm = af.machine(image, (980, 600), (980, 600))
    af.frame(vm, af.Frame(x=1001, mode=0, score=60), 'stock')
    before = af.history(vm)

    def consume(x, score):
        vm.mem_write(af.OUTX, struct.pack('<HHB', x, 600, score))
        record = dict(point=(x, 600), final=score)
        replay.consume_slot(vm, record)
        return record['slot']

    def compare(x, raw, s0, s1):
        alt = protect(x, raw, s0, s1, (800, 1200), rects)
        candidate = x if alt is None else alt
        if alt is not None:
            assert 800 <= alt <= 1200
        base = consume(x, s0)
        proposed = consume(raw, s1)
        checked = consume(candidate, s0)
        assert checked == base, (x, raw, s0, s1, alt, base, checked)
        return dict(x=x, proposed_x=raw, score=s0, guarded_x=alt,
                    original_slot=base, proposed_slot=proposed, guarded_slot=checked)

    edges = []
    for e in fixture['mode0_edges']:
        a, b = e['stock'], e['n1b']
        r = compare(a['point'][0], b['point'][0], a['final'], b['final'])
        assert (r['original_slot'], r['proposed_slot']) == (a['slot'], b['slot'])
        edges.append(r)
    assert len(edges) == 11
    assert sum(v['proposed_slot'] != v['original_slot'] for v in edges) == 6
    # 4 pivots × 7 positions × 7 synthetic residuals × 3 final scores.
    samples = [compare(x, max(800, min(1200, x+dx)), score, score)
               for pivot in (750, 950, 1000, 1200)
               for x in range(pivot-3, pivot+4)
               for dx in (-97, -16, -1, 0, 1, 16, 97)
               for score in (59, 60, 61)]
    assert af.history(vm) == before
    result = dict(edges=edges, sweep=dict(pairs=len(samples),
        before=sum(v['original_slot'] != v['proposed_slot'] for v in samples),
        after=sum(v['original_slot'] != v['guarded_slot'] for v in samples),
        abstain=sum(v['guarded_x'] is None for v in samples),
        retain_nonzero_smoothing=sum(v['guarded_x'] not in (None,v['x']) for v in samples)))
    print('PASS original 11 edges, disagreements 6 -> 0. Synthetic sweep:', result['sweep'])
    return result


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions required')
    (HERE / 'guard-results.json').write_text(json.dumps(verify(), indent=2)+'\n')
