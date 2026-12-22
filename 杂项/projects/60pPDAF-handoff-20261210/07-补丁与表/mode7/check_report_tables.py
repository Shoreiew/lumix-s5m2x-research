# -*- coding: utf-8 -*-
import re, sys
sys.path.insert(0, r'work\modedeep')
import mm

p = r'analysis\354-七件套_借空闲id造16比9h1模式.md'
txt = open(p, encoding='utf-8').read().replace('**', '')

# parse 24-row table
rows = re.findall(r'^\| (\d+) \| (\d+) \| `0x([0-9A-F]+)` \| `0x4_([0-9A-F]+)` \| `0x([0-9A-F]+)` \| `0x([0-9A-F]+)` \|$', txt, re.M)
print('parsed rows', len(rows))
ok = True
seen = set()
for slot, sid, sf, spa, df, big in rows:
    slot, sid, sf, df, big = int(slot), int(sid), int(sf, 16), int(df, 16), int(big, 16)
    pptr = mm.u64(0x20C4320 + 16 * sid + 8) - mm.BASE
    d = mm.u64(pptr + 8) - mm.BASE
    b = mm.u64(d + 0x10)
    good = (pptr == sf and d == df and b == big and (sf - 0x20C3120) // 0xC0 == slot)
    ok = ok and good
    seen.add(sid)
    if not good:
        print('MISMATCH', slot, sid, hex(sf), hex(pptr), hex(df), hex(d), hex(big), hex(b))
print('all 24 match firmware:', ok, 'ids seen:', sorted(seen) == list(range(24)))

# patch table check vs m7.json
import json
man = json.load(open(r'work/mode7/m7.json', encoding='utf-8'))
for pc in man['pieces']:
    print(pc['idx'], pc['name'], pc['file'], pc['pa'], pc['len'], 'file-in-report:', pc['file'].upper().replace('0X', '0x') in txt or pc['file'][2:].upper() in txt.upper())
