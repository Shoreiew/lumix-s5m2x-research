"""Offline S5M2X / S1M2E TDL comparison. No firmware output or camera access."""
from pathlib import Path
from itertools import permutations, product
import json
import struct
import hashlib
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
FULL = 2**21 - 1


def image(path, digest):
    data = (ROOT / path).read_bytes()
    if hashlib.sha256(data).hexdigest()[:16] != digest:
        raise ValueError(f'Unexpected source version: {path}')
    return data


def tables():
    s = image('work/compress_pr_app.bin', '75a4946f2b762f0b')
    e = image('work/s1m2e_base/decrypted/S1M2E/_views/app.bin', 'f740fec0febba3ae')
    base = 0x11D3D6000

    def ptr(k):
        return struct.unpack_from('<Q', e, k)[0] - base

    def table(k):
        data = np.frombuffer(e, '<u4', 4913*3, k).reshape(3, -1).T
        assert data.max() == FULL and data.min() == 0
        assert abs(data[::307].astype(int) - np.arange(17)[:, None]*131072).max() <= 1
        return data.astype(float)

    # Indexed branch at 0x8b2c80. Confirm tag, branch, single pointer and R2Y triple.
    for tag, text, idx, branch, single, triple, first in [
        (0x891880, b'VLOG', 10, 0x8b4d60, 0x8b4d90, 0x8b82e8, 0x21b7a60),
        (0x891870, b'LOGC3', 37, 0x8b4d18, 0x8b4d98, 0x8b8300, 0x2161480)]:
        assert e[ptr(tag):ptr(tag)+len(text)+1] == text + b'\0'
        jump = struct.unpack_from('<h', e, ptr(0x8b4e00)+2*idx)[0]
        assert 0x8b2c98 + 4*jump == branch
        assert ptr(single) == first
        assert all(ptr(triple+8*i) == first+0x4cc4*i for i in range(3))
    db = ptr(0x8b8138)
    assert db == ptr(0x8abdd8) == 0x1e8e460
    assert e[db+22*1060:].startswith(b'cam_dbg.c')
    for n in (7, 15):
        assert e[db+n*1060:db+(n+1)*1060] == s[0x1d154fc:0x1d154fc+1060]
    assert s[0x1f30520:0x1f30520+58956] == e[0x21b7a60:0x21b7a60+58956]
    for n, m in enumerate([119, 122, 123, 124, 127, 128, 129, 126, 130], 109):
        a = 0x1d130b0 + (n-117)*208
        b = 0x1e87370 + m*208
        assert s[a:a+208] == e[b:b+208]
    assert ptr(0x1e870f8) == 0x1e8bbc0 and ptr(0x1e87140) == 0x1e8baf0
    assert 0x5189c4 + 4*struct.unpack_from('<h', e, ptr(0x5191f0)+26*2)[0] == 0x518ffc
    assert struct.unpack_from('<I', e, 0x519018)[0] == 0x52800ca0  # mov w0, #101
    assert e[0x1e8baf0:0x1e8bbc0] == e[0x1e8bbc0:0x1e8bbc0+208]
    return table(0x21b7a60), table(0x2161480)


def tetrahedra():
    axes = np.array(list(permutations([289, 17, 1])))
    offsets = np.cumsum(np.column_stack([np.zeros(6, int), axes]), axis=1)
    origins = np.array(list(product(range(16), repeat=3))) @ [289, 17, 1]
    return (origins[:, None, None]+offsets).reshape(-1, 4)


def forward(grid, coords):
    """Shared pre-TDL input in table-axis order, [0,16]^3. Returns internal units."""
    q = np.asarray(coords, float).reshape(-1, 3)
    if not np.all((q >= 0) & (q <= 16)):
        raise ValueError('Expected grid coordinates, 0..16')
    cell = np.minimum(q.astype(int), 15)
    frac = q - cell
    order = np.argsort(-frac, axis=1)
    r, g, b = np.take_along_axis(frac, order, axis=1).T
    weights = np.column_stack((1-r, r-g, g-b, b))
    step = np.array([289, 17, 1])
    first = cell @ step
    vertices = np.column_stack((first, first+step[order[:, 0]], first+307-step[order[:, 2]], first+307))
    return np.einsum('ij,ijk->ik', weights, grid[vertices])


class Inverse:
    """Invert a piecewise affine source LUT, retaining ambiguity and singularity flags."""
    def __init__(self, src, dst):
        ix = tetrahedra()
        self.x, self.y = src[ix], dst[ix]
        delta = self.x[:, 1:] - self.x[:, :1]
        # Integer 3x3 determinant with Python integers prevents cancellation near flats.
        a, b, c = delta.astype(np.int64).astype(object).transpose(1, 2, 0)
        det = (a[0]*(b[1]*c[2]-b[2]*c[1]) - a[1]*(b[0]*c[2]-b[2]*c[0])
               + a[2]*(b[0]*c[1]-b[1]*c[0]))
        self.flat = det == 0
        self.inv = np.zeros_like(delta)
        self.inv[~self.flat] = np.linalg.inv(delta[~self.flat])
        self.bins = {}
        lo = (self.x.min(1)/131072).astype(int)
        hi = (self.x.max(1)/131072).astype(int)
        for j, (lower, upper) in enumerate(zip(lo, hi)):
            for key in product(*(range(l, h+1) for l, h in zip(lower, upper))):
                self.bins.setdefault(key, []).append(j)

    def solve(self, points):
        """Return targets in internal units. Reject flat bounding boxes conservatively."""
        points = np.asarray(points, float).reshape(-1, 3)
        if not np.all((points >= 0) & (points <= FULL)):
            raise ValueError('Expected 21-bit TDL output triples')
        result = np.full_like(points, np.nan)
        status = np.full(len(points), 'outside', dtype='<U10')
        bins = {}
        for i, key in enumerate((points/131072).astype(int)):
            bins.setdefault(tuple(key), []).append(i)
        for key, ids in bins.items():
            js = np.asarray(self.bins.get(key, []), int)
            if not len(js):
                continue
            x = self.x[js]
            p = points[ids, None, :]
            # A saturated face may round a few ulps inward as well as outward.
            inside_box = ((p >= x.min(1)-1e-8) & (p <= x.max(1)+1e-8)).all(2)
            suspect = (inside_box & self.flat[js]).any(1)
            h, j = np.where(inside_box & ~self.flat[js])
            j = js[j]
            t = np.einsum('ij,ijk->ik', p[h, 0]-self.x[j, 0], self.inv[j])
            w = np.column_stack([1-t.sum(1), t])
            good = (w >= -1e-9).all(1)
            matches = np.asarray(ids)[h[good]]
            vals = np.einsum('ij,ijk->ik', w[good], self.y[j[good]])
            result[matches] = vals
            status[matches] = 'unique'
            conflict = abs(result[matches]-vals).max(1) > 1e-4
            status[matches[conflict]] = 'ambiguous'
            status[np.asarray(ids)[suspect]] = 'flat_box'
        result[status != 'unique'] = np.nan
        return result, status


def audit():
    src, dst = tables()
    _, groups, counts = np.unique(src, axis=0, return_inverse=True, return_counts=True)
    collisions = []
    for group in np.flatnonzero(counts > 1):
        ids = np.flatnonzero(groups == group)
        if np.ptp(dst[ids], axis=0).max() > 0:
            collisions.append(dict(ids=ids.tolist(), source=src[ids[0]].astype(int).tolist(),
                                   targets=dst[ids].astype(int).tolist()))
    assert len(collisions) == 1 and collisions[0]['ids'] == [4639, 4640]
    inv = Inverse(src, dst)
    grid = np.indices((17, 17, 17)).reshape(3, -1).T
    for lut in (src, dst):
        np.testing.assert_array_equal(forward(lut, grid), lut)
    recovered, flags = inv.solve(src)
    ok = flags == 'unique'
    assert not ok[4639:4641].any()
    np.testing.assert_array_equal(np.rint(recovered[ok]), dst[ok])
    report = dict(nodes=len(src), different=int((src != dst).any(1).sum()), collisions=collisions,
                  inverse_nodes=int(ok.sum()), flat_tetrahedra=int(inv.flat.sum()), trials={})
    # Random point per cell simplex. Only the source output is passed to the inverse.
    weights = np.random.default_rng(607).dirichlet([1]*4, size=len(inv.x))
    coords = np.einsum('ij,ijk->ik', weights, grid[tetrahedra()])
    points = forward(src, coords)
    assert points.min() >= 0 and points.max() <= FULL + 1e-8
    points = np.minimum(points, FULL)  # roundoff of convex combinations on the top face
    truth = forward(dst, coords)
    for mode, data in [('float', points), ('linear10', np.rint(points/FULL*1023)/1023*FULL)]:
        got, flags = inv.solve(data)
        mask = flags == 'unique'
        err = abs(got[mask]-truth[mask]).max(1)
        report['trials'][mode] = dict(total=len(data), counts={k:int((flags==k).sum()) for k in np.unique(flags)},
            max_error_internal=float(err.max()), p95_error_internal=float(np.percentile(err, 95)),
            same_rounded21=int((np.rint(got[mask]) == np.rint(truth[mask])).all(1).sum()))
        if mode == 'float':
            assert mask.sum() > len(data)/2 and err.max() < 0.001
    return report


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without -O so checks stay active')
    print(json.dumps(audit(), indent=2))
