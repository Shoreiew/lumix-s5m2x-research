"""N1 / N1-O / N1-B component differential, local Unicorn only.

Every variant is started from the stock caller after refinement, so the point
calculation, the 6-slot history, the subject-box mapping and the scoring path
all run as stock. Only the patched module differs.

  stock  untouched baseline
  n1     default smoothing at the pre-commit seam 0x395350
  n1o    output-only smoothing, stock history preserved
  n1b    smoothing plus an inline subject-box clamp (pre-commit seam)
"""
import dataclasses
import json
import struct
from dataclasses import dataclass

from unicorn import (Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE,
                     UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_PROT_READ, UC_PROT_EXEC)
from unicorn import arm64_const as reg

import build
from test_n1 import (BASE, SITE, CAM, COLROW, HISTX, HISTY, OUTX, SCORE,
                     STACK, SP, MODULE, run_to)

ENTRY, END, SELECT = 0x377F84, 0x377F9C, 0x391E30
DESC, CAL = 0x115C20988, 0x10F870000
READY, DELTA = 0x115C89A28, 0x115C89A34
AGE, INIT = 0x115C8A04C, 0x115C8A048
GEOMETRY = (0x115C8A08C, 0x115C8A094, 0x115C8A0A2, 0x115C8A09C)
BOX_SEAM = 0x3954AC
SAVED = [getattr(reg, f'UC_ARM64_REG_X{i}') for i in range(19, 31)] + [reg.UC_ARM64_REG_SP]

VAR = {
    'stock': None,
    'n1': dict(comp=build.COMP, seam=SITE, body=0x1B78, clamped=False),
    'n1o': dict(comp=build.COMP_ONLY, seam=SITE, body=0x1B78, clamped=False),
    'n1b': dict(comp=build.COMP_B, seam=SITE, body=0x1D20, clamped=True),
}


def images():
    stock = build.reference()
    out = {'stock': stock}
    for name, cfg in VAR.items():
        if cfg is not None:
            out[name] = bytes(build.lz4_pr.decompress(cfg['comp'].read_bytes()))
    for name, cfg in VAR.items():
        if cfg is None:
            continue
        size = json.loads((cfg['comp'].parent / 'manifest.json').read_text())['payload_bytes']
        allow = lambda i: (cfg['seam'] <= i < cfg['seam'] + 4 or cfg['body'] <= i < cfg['body'] + size
                           or (name == 'n1o' and i in (0x39538C, 0x395394)))
        diff = [i for i in range(len(stock)) if stock[i] != out[name][i]]
        assert all(allow(i) for i in diff), (name, 'stray change')
        assert any(cfg['seam'] <= i < cfg['seam'] + 4 for i in diff), (name, 'seam not patched')
    return out


@dataclass(frozen=True)
class Frame:
    x: int = 1000
    y: int = 600
    cw: int = 96
    ch: int = 120
    col: int = 6
    row: int = 2
    score: int = 60
    recording: int = 8
    subject: int = 1
    mode: int = 1
    cx: int = 160
    cy: int = 120
    geom: int = 36
    d58: int = 0
    width: int = 64
    height: int = 64
    active: int = 1
    ready: int = 1
    dx: int = 0
    dy: int = 0
    initialize: bool = False


def read(uc, addr, fmt):
    return struct.unpack('<' + fmt, uc.mem_read(addr, struct.calcsize('<' + fmt)))


def history(uc):
    return tuple(read(uc, addr, '6H') for addr in (HISTX, HISTY))


def machine(image, previous, older):
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for offset, size in [(0x1000, 0x4000), (0x321000, 0x1000), (0x357000, 0x1000),
                         (0x377000, 0x3000), (0x391000, 0x5000), (0x4E0000, 0x1000),
                         (0x83C000, 0x1000)]:
        uc.mem_map(BASE + offset, size, UC_PROT_READ | UC_PROT_EXEC)
        uc.mem_write(BASE + offset, image[offset:offset+size])
    calibration = build.EEP.read_bytes()
    uc.mem_map(CAL, len(calibration), UC_PROT_READ)
    uc.mem_write(CAL, calibration)
    for addr, size in [(STACK, 0x10000), (0x115C0C000, 0x3000), (0x115C20000, 0x1000),
                       (0x115C89000, 0x2000), (0x1172BC000, 0x4000), (0x11EAD8000, 0x1000)]:
        uc.mem_map(addr, size)
    uc.reg_write(reg.UC_ARM64_REG_SP, SP)
    uc.mem_write(DESC + 0x30, struct.pack('<4H2I2H', 0, 4000, 0, 2400, 0, 0, 2, 2))
    uc.mem_write(DESC + 0x64, bytes([36]))
    uc.mem_write(0x11EAD8130, struct.pack('<H', 48))  # modelled zoom table, index 0
    uc.mem_write(AGE, b'\x06')
    uc.mem_write(OUTX, b'\xad\xde\xef\xbe\xff')
    for addr, now, then in zip((HISTX, HISTY), previous, older):
        uc.mem_write(addr, struct.pack('<6H', now, then, 301, 302, 303, 304))
    return uc


def filter_step(cand, prev, prev2, k):
    """The integer filter used by every patched variant."""
    out = []
    for c, p in zip(cand, prev):
        delta = c - p
        if delta == 0:
            out.append(p)
            continue
        step = (abs(delta) * k + 2) >> 2
        if step == 0:
            step = 1
        out.append(p + step if delta > 0 else p - step)
    return out


def gain(cand, prev, prev2, score):
    motion = (prev[0]-prev2[0])*(cand[0]-prev[0]) + (prev[1]-prev2[1])*(cand[1]-prev[1])
    k = 3 if motion > 0 else 1
    return 1 if score < 10 else k


def predict_clamped(cand, prev, prev2, box, f, score):
    """Independent model of the N1-B gates and filter: (acted, point)."""
    if f.recording != 8 or f.subject != 1 or f.mode > 2:
        return False, cand
    if f.geom & 0x7f == 0:
        return False, cand
    if not 1 <= score <= 100:
        return False, cand
    if box is None or box[0] > box[1] or box[2] > box[3]:
        return False, cand
    if not (prev[0] and prev[1]):
        return False, cand
    if not (box[0] <= prev[0] <= box[1] and box[2] <= prev[1] <= box[3]):
        return False, cand
    smoothed = filter_step(cand, prev, prev2, gain(cand, prev, prev2, score))
    return True, (min(max(smoothed[0], box[0]), box[1]), min(max(smoothed[1], box[2]), box[3]))


def frame(uc, f, name):
    cfg = VAR[name]
    for addr, value in zip(GEOMETRY, (f.x, f.y, f.cw, f.ch)):
        uc.mem_write(addr, struct.pack('<H', value))
    for addr, value in [(CAM + 0xAA0, f.recording), (CAM + 0x2F32, f.active), (READY, f.ready)]:
        uc.mem_write(addr, bytes([value]))
    uc.mem_write(CAM + 0x2E74, struct.pack('<I', f.subject))
    uc.mem_write(CAM + 0x2E28, struct.pack('<I4H', f.mode, f.cx, f.cy, f.width, f.height))
    uc.mem_write(DELTA, struct.pack('<hh', f.dx, f.dy))
    uc.mem_write(DESC + 0x64, bytes([f.geom]))
    uc.mem_write(CAM + 0xD58, struct.pack('<H', f.d58))
    before, old_point = history(uc), read(uc, OUTX, '2H')
    path, seen, writes = [], {}, []

    def trace(u, pc, size, data):
        offset = pc - BASE
        path.append(offset)
        if offset == SELECT and not f.initialize:
            assert u.reg_read(reg.UC_ARM64_REG_LR) == BASE + 0x3952DC
            u.mem_write(COLROW, bytes([f.col, f.row]))
            u.reg_write(reg.UC_ARM64_REG_X0, f.score)
            u.reg_write(reg.UC_ARM64_REG_PC, BASE + 0x3952DC)
        if cfg and offset == cfg['seam']:
            seen['entered'] = True
            seen['cand'] = (u.reg_read(reg.UC_ARM64_REG_W1), u.reg_read(reg.UC_ARM64_REG_W2))
            seen['hist_seam'] = history(u)
            seen['score_seam'] = read(u, SP - 0x100 + 0xA0, 'I')[0]
            seen['saved'] = tuple(u.reg_read(r) for r in SAVED)
        if cfg and offset == cfg['seam'] + 4:
            assert tuple(u.reg_read(r) for r in SAVED) == seen['saved'], 'callee-saved clobbered'
        if offset == BOX_SEAM:
            seen['box'] = read(u, SP - 0x100 + 0xF2, '4H')
        if offset == 0x395398:
            seen['committed'] = read(u, OUTX, '2H')
            seen['commit'] = True

    def store(u, access, address, size, value, data):
        writes.append((u.reg_read(reg.UC_ARM64_REG_PC) - BASE, address, size))

    hooks = [uc.hook_add(UC_HOOK_CODE, trace), uc.hook_add(UC_HOOK_MEM_WRITE, store)]
    try:
        run_to(uc, BASE + ENTRY, BASE + END, count=9000)
    finally:
        for hook in hooks:
            uc.hook_del(hook)
    assert uc.reg_read(reg.UC_ARM64_REG_SP) == SP
    assert writes[-1] == (0x377F98, OUTX + 4, 1)
    assert not [w for w in writes if cfg and cfg['body'] <= w[0] < cfg['body'] + 0x400], 'module wrote memory'
    x, y, final = read(uc, OUTX, 'HHB')
    raw, _, counter, _, _, returned, weight = read(uc, SCORE, '7B')
    assert final == returned == uc.reg_read(reg.UC_ARM64_REG_W0)
    if f.active != 1 or not f.ready:
        assert SELECT not in path
        assert old_point == (x, y) and history(uc) == before and raw == final == 0
        return dict(point=(x, y), raw=0, final=0, count=counter, box=None)
    if not seen.get('commit'):
        # The stock body returned before the point commit: nothing may change.
        assert (x, y) == old_point and history(uc) == before, 'module acted without a commit'
        return dict(point=(x, y), raw=raw, final=final, count=counter,
                    box=seen.get('box'), committed=old_point)
    assert raw == (0 if f.initialize else f.score)
    committed = seen['committed']
    hist = history(uc)
    if cfg is None:
        assert (x, y) == committed
    elif name == 'n1o':
        # N1-O writes the smoothed point to out only; the history keeps the stock centre.
        assert (hist[0][0], hist[1][0]) == seen['cand'], 'N1-O must not touch the history'
    else:
        assert (hist[0][0], hist[1][0]) == (x, y), 'history slot 0 must hold the written point'
    if cfg is not None and cfg['clamped']:
        box = seen.get('box')
        cand, hs = seen['cand'], seen['hist_seam']
        prev, prev2 = (hs[0][0], hs[1][0]), (hs[0][1], hs[1][1])
        acted, want = predict_clamped(cand, prev, prev2, box, f, seen['score_seam'])
        assert (x, y) == want, ('N1-B output', (x, y), want, box, cand, prev, prev2)
        if acted:
            assert box[0] <= x <= box[1] and box[2] <= y <= box[3], ((x, y), box)
    return dict(point=(x, y), raw=raw, final=final, count=counter,
                box=seen.get('box'), committed=committed)


def run_frames(imgs, name, frames, previous=(960, 640), older=None):
    uc = machine(imgs[name], previous, older or previous)
    return [frame(uc, f, name) for f in frames]


def test_n11():
    imgs = images()
    cases = []

    def compare(label, frames, expect_n1=None, previous=(960, 640), older=None):
        rows = {name: run_frames(imgs, name, frames, previous, older) for name in VAR}
        for i, f in enumerate(frames):
            if f.active != 1 or not f.ready:
                assert rows['n1'][i]['final'] == 0 == rows['stock'][i]['final']
                continue
            if expect_n1 is not None:
                assert rows['n1'][i]['point'] == expect_n1[i], (label, i, rows['n1'][i]['point'])
            cases.append(rows['n1b'][i])
        print(f"{label:22} {len(frames):2}  stock={rows['stock'][-1]['point']} "
              f"n1={rows['n1'][-1]['point']} n1o={rows['n1o'][-1]['point']} "
              f"n1b={rows['n1b'][-1]['point']} score={rows['n1b'][-1]['final']}")
        return rows

    base = Frame()
    def variant(**kw):
        return dataclasses.replace(base, **kw)
    compare('active=0', [variant(active=0)])
    compare('ready=0', [variant(ready=0)])
    compare('stock initialization', [variant(initialize=True)] * 2)
    for key, value in [('recording', 5), ('subject', 0), ('mode', 3), ('mode', 5),
                       ('width', 0), ('height', 0), ('score', 0), ('score', 101),
                       ('col', 7), ('row', 3), ('col', 13), ('row', 5), ('cw', 3), ('ch', 3),
                       ('cx', 120), ('cy', 90), ('cx', 200), ('width', 160)]:
        prev = (1000, 640) if key in ('cw',) else (960, 600) if key in ('ch',) else (960, 640)
        compare(f'{key}={value}', [variant(**{key: value})], previous=prev)
    compare('old y missing', [base], older=(950, 0))
    compare('previous x missing', [base], previous=(0, 640))
    for score in (1, 9, 10, 100):
        compare(f'score={score}', [variant(score=score)], older=(950, 650))
    compare('closed loop', [base] * 5,
            expect_n1=[(970, 630), (993, 607), (998, 602), (1000, 600), (1000, 600)])
    compare('submode 2', [variant(mode=2)])
    for dx, dy in [(1, -1), (2, 0), (0, -2)]:
        compare(f'delta={dx},{dy}', [variant(dx=dx, dy=dy)])
    # coverage: geometry byte, 0x357DF0 offsets, submode 2 and combinations
    for geom in (0xA4, 0x20, 0x0C, 0x00):
        compare(f'geom={geom:#04x}', [variant(geom=geom)])
    for d58 in (0x200, 0x300, 0x400, 0x600, 0x900, 0xA00):
        compare(f'd58={d58:#05x}', [variant(d58=d58)])
    compare('submode2', [variant(mode=2)])
    compare('submode2+d58', [variant(mode=2, d58=0x900)])
    compare('submode2+geom', [variant(mode=2, geom=0x0C)])
    compare('submode2+box edge', [variant(mode=2, cx=200)], previous=(1000, 640))
    # the same modes with the previous point inside the shifted/shrunk box,
    # so the extended mapping must actually drive the smoothing
    compare('d58=0x400 inside', [variant(d58=0x400)], previous=(1100, 600))
    compare('d58=0x900 inside', [variant(d58=0x900)], previous=(1000, 800))
    compare('submode2 inside', [variant(mode=2)], previous=(1000, 580))
    compare('submode2+d58 inside', [variant(mode=2, d58=0x300)], previous=(1000, 620))
    compare('geom 0xa4 inside', [variant(geom=0xA4)], previous=(1000, 600))
    compare('size gate', [variant(cw=2, ch=4)])
    compare('outside body', [variant(x=1450)] + [base] * 3, previous=(1410, 640))
    print(f'PASS {len(cases)} frames across 4 variants')
    delayed_score(imgs)
    compare_motion(imgs)
    compare_grid(imgs)


def delayed_score(imgs):
    frames = [Frame(x=x) for x in (1190, 1000, 1000, 1000, 1000)]
    rows = {name: run_frames(imgs, name, frames, previous=(1230, 600), older=(1230, 600)) for name in VAR}
    for name in VAR:
        print('Delayed score', name, [r['final'] for r in rows[name]], [r['point'][0] for r in rows[name]])
        assert all(r['raw'] == 60 for r in rows[name])
    assert [r['final'] for r in rows['stock']] == [60, 60, 60, 60, 60]
    assert [r['final'] for r in rows['n1']] == [60, 60, 60, 0, 60], 'known N1 regression'
    assert [r['final'] for r in rows['n1o']] == [60, 60, 60, 60, 60]
    assert [r['final'] for r in rows['n1b']] == [60, 60, 60, 60, 60], 'N1-B must keep the score'
    # Frame 1 keeps the stock centre because the previous point sits outside the
    # freshly moved box; smoothing only starts once the point is back inside.
    assert [r['point'][0] for r in rows['n1b']] == [1190, 1047, 1012, 1003, 1001]
    for r in rows['n1b']:
        assert r['box'][0] <= r['point'][0] <= r['box'][1]


def compare_motion(imgs):
    for label, motion in [('jitter', (0, 3, -3, 2, -2, 1, -1, 0, 2, -2)), ('step', (40,) * 5)]:
        frames = [Frame(x=1000 + dx) for dx in motion]
        rows = {name: run_frames(imgs, name, frames, previous=(1000, 600), older=(1000, 600)) for name in VAR}
        spans = {}
        for name in VAR:
            xs = [r['point'][0] - 1000 for r in rows[name]]
            spans[name] = max(xs) - min(xs)
            print(label, name, xs)
        if label == 'step':
            assert spans['n1b'] == spans['n1']
        else:
            assert spans['n1b'] <= spans['stock']


def compare_grid(imgs):
    tested = 0
    for row in range(5):
        for col in range(13):
            f = Frame(col=col, row=row, cw=95, ch=119)
            for sx, sy in ((-1, -1), (1, 1)):
                for extra_x, extra_y in ((0, 0), (1, 0), (0, 1)):
                    cx = 1000 + (col - 6) * f.cw
                    cy = 600 + (row - 2) * f.ch
                    prev = (cx + sx * (48 + extra_x), cy + sy * (60 + extra_y))
                    rows = {name: run_frames(imgs, name, [f], previous=prev, older=prev) for name in VAR}
                    assert rows['stock'][0]['point'] == (cx, cy)
                    # frame() already checked n1b against the model and the box clamp.
                    tested += 1
    print(f'PASS {tested} four-variant comparisons across all 65 cells')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without -O for assertion-based verification')
    test_n11()
