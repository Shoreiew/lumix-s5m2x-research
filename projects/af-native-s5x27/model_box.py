"""Validate the full subject-box model against the stock 0x391770 output.

Covers: the canvas-to-AF geometry byte (default / bit7 4:3 / arbitrary 36/f),
the 0x357DF0 display-mode offsets, and the submode-2 rectangle shrink.
"""
import struct
import test_n11 as t

M32 = 0xFFFFFFFF
OFFSETS = {0x000: (0, 0), 0x200: (0, 0x0D), 0x300: (0, 0x1E), 0x400: (0x28, 0),
           0x600: (0, 0x24), 0x900: (0, 0x3D), 0xA00: (0, 0x28)}


def s32(v):
    v &= M32
    return v - (1 << 32) if v & 0x80000000 else v


def u32(v):
    return v & M32


def asr(v, n):
    return s32(v) >> n


def s64(v):
    v &= 0xFFFFFFFFFFFFFFFF
    return v - (1 << 64) if v & (1 << 63) else v


def smull(a, b):
    return (s32(a) * s32(b)) & 0xFFFFFFFFFFFFFFFF


def axis(centre, size, scale, span, centre_frame):
    """One axis of 0x391770: (centre-δ)*scale rounding, extent, and the frame centre."""
    delta = 160 if span == 320 else 120
    v = u32((centre - delta) * scale)
    mag = delta
    adj = u32(v + mag) if s32(v) >= 0 else u32(v - mag)
    if span == 320:
        off = (s64(smull(adj, 0x66666667)) >> 39) - asr(adj, 31)
        ext = (u32(scale * size + 319) * 0xCCCCCCCD) >> 40
    else:
        q = (smull(adj, 0x88888889) >> 32) & M32
        off = asr(u32(q + adj), 7) - asr(adj, 31)
        ext = (u32(scale * size + 239) * 0x88888889) >> 39
    lo = off + centre_frame - ((ext + 1) >> 1)
    lo = lo if lo >= 0 else 0
    lo &= 0xFFFF
    hi = ((lo + ext) & 0xFFFF) if ext > 1 else lo
    return lo, hi


def box(frame, geom, d58, mode, cx, cy, bw, bh, eep):
    left, right, top, bottom = frame
    fw, fh = right - left, bottom - top
    bit7, f = geom & 0x80, geom & 0x7F
    if f == 0:
        return None
    kx = (((fw << 2) & 0x3FFF) * 0xAAAAAAAB) >> 33 if bit7 else fw
    ky = (36 * fh) // f
    if mode == 2:
        cy = u32(cy - bh // 10) & 0xFFFF
        bw = (u32(eep[0] * bw) // eep[1]) & 0xFFFF if eep[1] else 0
        bh = (u32(eep[2] * bh) // eep[3]) & 0xFFFF if eep[3] else 0
    dx, dy = OFFSETS.get(d58 & 0xF00, (0, 0))
    cx, cy = u32(cx + dx) & 0xFFFF, u32(cy + dy) & 0xFFFF
    lo, hi = axis(cx, bw, kx, 320, (left + right + 1) >> 1)
    tp, bt = axis(cy, bh, ky, 240, (top + bottom + 1) >> 1)
    return lo, hi, tp, bt


def probe(geom, d58, mode, cx, cy, bw, bh):
    uc = t.machine(t.images()['stock'], (960, 640), (960, 640))
    cap = {}
    from unicorn import arm64_const as reg

    def hook(u, pc, *_):
        off = pc - t.BASE
        sp = u.reg_read(reg.UC_ARM64_REG_SP)
        if off == 0x39547c:
            cap['frame'] = tuple(struct.unpack('<H', u.mem_read(sp + o, 2))[0]
                                 for o in (0xa4, 0xa8, 0xac, 0xb0))
        if off == 0x3954ac:
            cap['box'] = struct.unpack('<4H', u.mem_read(sp + 0xf2, 8))
    uc.hook_add(t.UC_HOOK_CODE, hook)
    t.frame(uc, t.Frame(cx=cx, cy=cy, width=bw, height=bh, mode=mode, geom=geom, d58=d58), 'stock')
    return cap


if __name__ == '__main__':
    eep = struct.unpack('<4H', t.build.EEP.read_bytes()[0xB2E8:0xB2F0])
    print('eep shrink ratios', eep)
    cases = [(g, d, m, 160, 120, 64, 64) for g in (0x24, 0xA4, 0x20, 0x0C)
             for d in (0x000, 0x200, 0x300, 0x400, 0x600, 0x900, 0xA00)
             for m in (0, 1, 2)]
    cases += [(0x24, 0, 1, 60, 40, 200, 180), (0xA4, 0x900, 2, 250, 200, 40, 30),
              (0x24, 0x400, 2, 100, 90, 120, 120), (0x0C, 0x600, 1, 300, 230, 20, 20)]
    ok = bad = 0
    for geom, d58, mode, cx, cy, bw, bh in cases:
        cap = probe(geom, d58, mode, cx, cy, bw, bh)
        want = cap['box']
        got = box(cap['frame'], geom, d58, mode, cx, cy, bw, bh, eep)
        if want == got:
            ok += 1
        else:
            bad += 1
            print('MISMATCH geom', hex(geom), 'd58', hex(d58), 'mode', mode, 'box', want, 'model', got)
    print('ok', ok, 'bad', bad)
