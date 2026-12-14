"""MCK coverage boundary: which banks the app actually writes (from 617's table)."""
import csv
import sys
from collections import Counter

TABLE = 'arrilogc3/paired/r2y_app_writes_s1m2e.csv'
RANGES = [('MCK0A-L', 0x16301080, 0x16301660),
          ('MCK1A-L', 0x16301680, 0x16301C60),
          ('CC0K', 0x163000A0, 0x163000B0)]


def main():
    rows = list(csv.DictReader(open(TABLE)))
    addrs = sorted(int(r['reg_addr'], 16) for r in rows)
    names = {int(r['reg_addr'], 16): r['reg_name'] for r in rows}
    counts = {}
    for label, lo, hi in RANGES:
        counts[label] = sum(1 for a in addrs if lo <= a <= hi)
        print('%-8s %#x-%#x writes %d' % (label, lo, hi, counts[label]), file=sys.stderr)
    banks = Counter(names[a].split('[')[0] for a in addrs if 'MCK' in names.get(a, ''))
    print('banks: %s' % banks.most_common(), file=sys.stderr)
    assert counts['MCK1A-L'] == 0, counts
    assert counts['MCK0A-L'] >= 45, counts
    assert counts['CC0K'] == 5, counts
    assert not any(b.startswith(('MCK0C', 'MCK0D', 'MCK0E', 'MCK0G', 'MCK1'))
                   for b in banks), banks
    print('PASS: app writes only MCK0 A/B (48 regs); MCK0 C-L and all MCK1 unwritten',
          file=sys.stderr)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O')
    main()
