"""Emit a real-machine rampatch package for one point-module variant.

The package is what the EL3 v4 write stub consumes:
  patch_desc.bin     16 B per descriptor: <QII = PA, len, src_off
  patch_payload.bin  the new bytes, concatenated (<= 0x400 per batch)
  patch_expect.bin   the bytes expected to be there first (stock), same order
  README.md          what to stage, what to expect back

This only prepares files. It never touches the camera, NAND or the updater.
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path

import build

HERE = Path(__file__).resolve().parent
APP_PA = 0x4_1CA36000          # app component base on the machine (win0)
BATCH_LIMIT = 0x400            # v4 ABI: NEW <= 0x400 per batch


def emit_bundle(out, name, sites):
    desc, off = b'', 0
    for pa, ln, new, old in sites:
        assert len(new) == len(old) == ln
        desc += struct.pack('<QII', pa, ln, off)
        off += ln
    payload = b''.join(new for _, _, new, _ in sites)
    expect = b''.join(old for _, _, _, old in sites)
    assert len(desc) == 16 * len(sites) and len(sites) <= 8, 'v4 ABI supports <= 8 descriptors'
    assert len(payload) == len(expect) <= BATCH_LIMIT, f'payload {len(payload)} exceeds one v4 batch'
    assert all(old != new for _, _, new, old in sites), 'a descriptor would be a no-op'

    out.mkdir(parents=True, exist_ok=True)
    (out / 'patch_desc.bin').write_bytes(desc)
    (out / 'patch_payload.bin').write_bytes(payload)
    (out / 'patch_expect.bin').write_bytes(expect)
    sha = lambda b: hashlib.sha256(b).hexdigest()
    (out / 'README.md').write_text(
        f"# {name} rampatch package\n\n"
        "> Prepared offline only. Staging and arming are separate, gated steps.\n\n"
        f"- descriptors: {len(sites)} (16 B each), payload {len(payload)} B, expect {len(expect)} B\n"
        "- order: caves first, seams/inline last\n"
        "- sites: " + ", ".join(f"PA {pa:#x} len {ln}" for pa, ln, _, _ in sites) + "\n\n"
        "| file | sha256 |\n|---|---|\n"
        f"| patch_desc.bin | `{sha(desc)}` |\n"
        f"| patch_payload.bin | `{sha(payload)}` |\n"
        f"| patch_expect.bin | `{sha(expect)}` |\n\n"
        "Readback after APPLIED: all ranges must equal patch_payload.bin, and the\n"
        "rest of the component must still equal stock.\n")
    return out, len(payload), sha(payload), sha(desc)


def package(name):
    stock = build.reference()
    if name == 'pdaf_f18':
        site = 0x3745a8
        new = struct.pack('<I', 0x52800003 | (1800 << 5))
        old = stock[site:site + 4]
        assert old.hex() == '034c7879'
        return emit_bundle(HERE / 'out-precision/rampatch-pdaf-f18', name,
                           [(APP_PA + site, 4, new, old)])
    if name == 'precision':
        out_dir = HERE / 'out-precision'
        manifest = json.loads((out_dir / 'manifest.json').read_text())
        caves, seams = [], []
        for m in manifest['modules']:
            seam = int(m['seam'], 16)
            if 'body' in m:
                body = int(m['body'], 16)
                mod = (out_dir / f"{m['name']}.bin").read_bytes()
                assert len(mod) == m['bytes']
                caves.append((APP_PA + body, len(mod), mod, stock[body:body + len(mod)]))
                br = struct.pack('<I', 0x14000000 | (((body - seam) // 4) & 0x3ffffff))
                seams.append((APP_PA + seam, 4, br, stock[seam:seam + 4]))
            else:
                new = bytes.fromhex(m['patched'])
                seams.append((APP_PA + seam, len(new), new, stock[seam:seam + len(new)]))
        # Caves MUST be written before seams so RTOS never branches into zeros.
        return emit_bundle(out_dir / 'rampatch', name, caves + seams)
    cfg = build.VARIANTS[name]
    manifest = json.loads((cfg['comp'].parent / 'manifest.json').read_text())
    module = (cfg['comp'].parent / 'point.bin').read_bytes()
    assert len(module) == manifest['payload_bytes']
    patch = struct.pack('<I', 0x14000000 | (((cfg['body'] - cfg['seam']) // 4) & 0x3ffffff))

    sites = [(APP_PA + cfg['body'], len(module), module,
              stock[cfg['body']:cfg['body'] + len(module)]),
             (APP_PA + cfg['seam'], 4, patch, stock[cfg['seam']:cfg['seam'] + 4])]
    return emit_bundle(cfg['comp'].parent / 'rampatch', name, sites)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('variant', nargs='?', default='n1b',
                        choices=sorted([*build.VARIANTS, 'pdaf_f18']))
    args = parser.parse_args()
    path, size, psha, dsha = package(args.variant)
    print(f'{args.variant}: rampatch package in {path} — {size} B payload, desc {dsha[:8]}, payload {psha[:8]}')
