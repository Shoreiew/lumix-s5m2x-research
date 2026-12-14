# -*- coding: utf-8 -*-
import sys, json, struct
sys.path.insert(0, r'work\modedeep')
import mm

fw = mm.D
OUT = r'work\mode7'

# ---------- 24-row id<->slot ----------
rows = []
for i in range(24):
    p = mm.u64(0x20C4320 + 16 * i + 8)
    sf = p - mm.BASE
    dp = mm.u64(sf + 8)
    df = dp - mm.BASE
    big = mm.u64(df + 0x10)
    slot_s = (sf - 0x20C3120) // 0xC0
    slot_d = (df - 0x20C44B0) // 40
    slot_b = (big - 0x10FA680B0) // 0x530
    rows.append((i, slot_s, slot_d, slot_b, sf, df, big))
assert len(set(r[1] for r in rows)) == 24
assert all(r[1] == r[2] == r[3] for r in rows)
print('=== consistency: slot_struct == slot_desc == slot_bigcfg for all 24: True ===')
print('id,slot,struct_file,struct_pa,desc_file,desc_pa,bigcfg_va,bigcfg_pa')
for i, s, d, b, sf, df, big in sorted(rows, key=lambda r: r[1]):
    print('%d,%d,0x%08x,0x%x,0x%08x,0x%x,0x%x,0x%x' % (
        i, s, sf, mm.f2pa(sf), df, mm.f2pa(df), big, big + 0x300000000))

# ---------- candidate table ----------
def sdm(i):
    p = mm.u64(0x20C4320 + 16 * i + 8) - mm.BASE
    return dict(H=mm.u16(p + 0x14), Hs=mm.u16(p + 0x16), Vs=mm.u16(p + 0x18), Vw=mm.u16(p + 0x1a),
                Ht=mm.u16(p + 0x1e), Vt=mm.u16(p + 0x36), h=mm.u16(p + 0x24), v=mm.u16(p + 0x26),
                Ha=mm.u16(p + 0x3e), Va=mm.u16(p + 0x40), cls=mm.u16(p + 0x84), stride=mm.u16(p + 0x88))
# TG body lookup
def tgbody(i, fps):
    def parse(o, n):
        for k in range(n):
            m = mm.u32(o + 16 * k)
            if m == 24: break
            if m == i and mm.u32(o + 16 * k + 4) == fps:
                return mm.u64(o + 16 * k + 8) - mm.BASE
        return None
    return parse(0x20C4870, 80) or parse(0x20C4C50, 18)
def mds(i):
    b = mm.D[0x20BADC8 + i]
    # handler entry = 0x97A49C + (s8)b*4 ; read mov w0,#imm
    f = 0x97A49C + ((b if b < 128 else b - 256) * 4)
    w = mm.u32(f)
    if w == 0xB900003F:   # str wzr,[x1]  -> preset 0
        return b, 0
    assert (w & 0xFFE0001F) == 0x52800000, (i, b, hex(w))
    return b, (w >> 5) & 0xFFFF
for i in (0, 2, 3, 10, 23):
    s = sdm(i)
    b, preset = mds(i)
    tb = tgbody(i, 5994)
    print('CAND id %2d h%dv%d WxH %dx%d cls %d stride %d map %#x preset %d TGbody %s' % (
        i, s['h'], s['v'], s['Ha'] * s['h'], s['Va'] * s['v'], s['cls'], s['stride'], b, preset,
        hex(tb) if tb else None))
    print('   H_win %d Hs %d Vs %d V_win %d Htot %d Vtot %d Hact %d Vact %d' % (
        s['H'], s['Hs'], s['Vs'], s['Vw'], s['Ht'], s['Vt'], s['Ha'], s['Va']))
    if tb:
        print('   TG u16', [mm.u16(tb + k) for k in range(0, 26, 2)])

# ---------- bigcfg10 expected head ----------
pat = bytearray(fw[0x114B530:0x114B530])  # noqa
# use bigcfg23's runtime dump pattern from 346 (first 0x40) but Htotal 6104 already:
head = bytes.fromhex('00000000010104020400d81703000001020304050607ff00'
                     '00000000010000000100000001000000'
                     '0000000000d8170300070605040302010000000000000000')
print('\nbigcfg10 expected first 0x40 (from 346 bigcfg23 pattern, H_total=6104):')
print(head.hex())
print('  +0x0A u16 =', struct.unpack_from('<H', head, 0x0A)[0])
print('  +0x2D u16 =', struct.unpack_from('<H', head, 0x2D)[0])

# ---------- struct diff ----------
S10 = 0x20C3F60
old = fw[S10:S10 + 192]
new = open(OUT + r'\m7_payload.bin', 'rb').read()[0:192]
print('\n=== SDM10 struct changed fields (%d) ===' % sum(1 for o in range(0, 192, 2) if old[o:o+2] != new[o:o+2]))
for o in range(0, 192, 2):
    a = struct.unpack_from('<H', old, o)[0]; b = struct.unpack_from('<H', new, o)[0]
    if a != b:
        print('0x%02x,%d,%d' % (o, a, b))

# ---------- patch table ----------
man = json.load(open(OUT + r'\m7.json', encoding='utf-8'))
print('\n=== patch pieces ===')
for p in man['pieces']:
    print(p['idx'], p['name'], p['file'], p['pa'], p['len'], p['old_hex'], p['new_hex'])
