"""Local V2.7 test components only. No device IO or updater packaging.

Variants (each is a separate component; they share the same cave budget and
are mutually exclusive on a real body):
  n1   default point smoothing at the pre-commit seam 0x395350
  n1o  output-only smoothing, same seam, stock history preserved
  n1w  box-clamped smoothing at the post-commit seam 0x3954AC
"""
import argparse
from pathlib import Path
import hashlib, json, struct, subprocess, sys
import capstone

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'work/upd_tools'))
import lz4_pr

OUTPUT = HERE / 'out'
BASE = 0x11ca36000
SITE, BODY, LIMIT = 0x395350, 0x1b78, 0x1d18
LLVM = Path('/opt/homebrew/opt/llvm/bin')
APP = ROOT / 'work/compress_pr_app.bin'
EEP = ROOT / 'analysis/comps/18_eep_fix.bin'
COMP = OUTPUT / '06_compress_pr.S5X27-N1.emu.bin'
OUTPUT_ONLY = HERE / 'out-n1o'
COMP_ONLY = OUTPUT_ONLY / '06_compress_pr.S5X27-N1O.emu.bin'
OUTPUT_B = HERE / 'out-n1b'
COMP_B = OUTPUT_B / '06_compress_pr.S5X27-N1B.emu.bin'
OUTPUT_PREC = HERE / 'out-precision'
COMP_PREC = OUTPUT_PREC / '06_compress_pr.S5X27-PREC.emu.bin'
# Same strh addresses and widths, only the source register changes.
OUT_STORES = {0x39538C: ('41000079', 16), 0x395394: ('60020079', 17)}

VARIANTS = {
    'n1': dict(entry='n1', src='point.S', define=None, seam=SITE, ret=SITE + 4,
               body=BODY, limit=LIMIT, output=OUTPUT, comp=COMP, seam_bytes='e04b40f9'),
    'n1o': dict(entry='n1', src='point.S', define='OUTPUT_ONLY', seam=SITE, ret=SITE + 4,
                body=BODY, limit=LIMIT, output=OUTPUT_ONLY, comp=COMP_ONLY,
                seam_bytes='e04b40f9'),
    'n1b': dict(entry='n1b', src='point_b.S', define=None, seam=SITE, ret=SITE + 4,
                body=0x1d20, limit=0x2120, output=OUTPUT_B, comp=COMP_B,
                seam_bytes='e04b40f9'),
    'precision': dict(output=OUTPUT_PREC, comp=COMP_PREC),
}
sha = lambda data: hashlib.sha256(data).hexdigest()


def require(cond, message):
    if not cond:
        raise ValueError(message)


def reference():
    stock = APP.read_bytes()
    require(sha(stock) == '75a4946f2b762f0bee32fcd501fcdac0ff7e00f4ba31ab46fa84e2b69eb3b333', 'Unexpected base image')
    require(sha(EEP.read_bytes()) == '43a58802a3a37536a5ffcdc7ce0ed3b36b930d6712f5b37d8b1bfd5a7661b3f5', 'Unexpected calibration image')
    require(stock[SITE:SITE+4].hex() == 'e04b40f9' and not any(stock[BODY:LIMIT]), 'Wrong point site or occupied range')
    require(not any(stock[0x1d20:0x2120]), 'Second cave not empty')
    return stock


def compile_point(cfg):
    output = cfg['output']
    output.mkdir(exist_ok=True)
    (output/'layout.ld').write_text(
        f"ENTRY({cfg['entry']})\n"
        f"SECTIONS {{ . = {BASE+cfg['body']}; .text : {{ *(.text) }} }}\n"
        f"stock_commit = {BASE+cfg['ret']};\n"
        f"b_ret = {BASE+cfg['ret']};\n")
    def run(*args):
        return subprocess.run(args, cwd=output, check=True, stdout=subprocess.PIPE, text=True).stdout
    defines = ['-D' + cfg['define']] if cfg['define'] else []
    run('/usr/bin/clang','-target','aarch64-none-elf','-mcpu=cortex-a53',*defines,'-c',HERE/cfg['src'],'-o','point.o')
    run(LLVM/'ld.lld','-T','layout.ld','point.o','-o','point.elf')
    require('no relocations' in run(LLVM/'llvm-readelf','-r','point.elf'), 'Unresolved relocation')
    run(LLVM/'llvm-objcopy','-O','binary','--only-section=.text','point.elf','point.bin')
    payload=(output/'point.bin').read_bytes()
    require(0<len(payload)<=cfg['limit']-cfg['body'] and len(payload)%4==0,'Payload bounds')
    md=capstone.Cs(capstone.CS_ARCH_ARM64,0)
    md.detail=True
    ins=list(md.disasm(payload,BASE+cfg['body']))
    require(len(ins)*4==len(payload) and ins[-1].mnemonic=='b' and ins[-1].operands[-1].imm==BASE+cfg['ret'],'Bad native return')
    writes = [i for i in ins if i.mnemonic.startswith('st')]
    allowed = ()
    for i in ins:
        if i.mnemonic in allowed:
            continue
        require(not i.mnemonic.startswith(('st','bl','ret','br')), 'Unexpected write/call')
        if i.group(capstone.CS_GRP_JUMP) and i!=ins[-1]:
            require(i.address<i.operands[-1].imm<BASE+cfg['body']+len(payload),'Nonlocal or backward branch')
    require(not writes, 'point modules must not write memory')
    return payload


def compile_module(output, name, src, entry, body, limit, syms, defines=(), allowed_stores=0):
    output.mkdir(exist_ok=True)
    sym_lines = '\n'.join(f'{k} = {BASE + v};' for k, v in syms.items())
    ld = output / f'{name}.ld'
    ld.write_text(f'ENTRY({entry})\nSECTIONS {{ . = {BASE + body}; .text : {{ *(.text) }} }}\n{sym_lines}\n')
    def run(*args):
        return subprocess.run(args, cwd=output, check=True, stdout=subprocess.PIPE, text=True).stdout
    defs = [f'-D{d}' for d in defines]
    run('/usr/bin/clang', '-target', 'aarch64-none-elf', '-mcpu=cortex-a53', *defs,
        '-c', HERE / src, '-o', f'{name}.o')
    run(LLVM / 'ld.lld', '-T', ld.name, f'{name}.o', '-o', f'{name}.elf')
    require('no relocations' in run(LLVM / 'llvm-readelf', '-r', f'{name}.elf'), f'{name}: Unresolved relocation')
    run(LLVM / 'llvm-objcopy', '-O', 'binary', '--only-section=.text', f'{name}.elf', f'{name}.bin')
    payload = (output / f'{name}.bin').read_bytes()
    require(0 < len(payload) <= limit - body and len(payload) % 4 == 0, f'{name}: Payload bounds')
    md = capstone.Cs(capstone.CS_ARCH_ARM64, 0)
    md.detail = True
    ins = list(md.disasm(payload, BASE + body))
    require(len(ins) * 4 == len(payload), f'{name}: Undecoded bytes')
    exits = {BASE + v for k, v in syms.items() if k.endswith('_ret')}
    stores = [i for i in ins if i.mnemonic.startswith('st')]
    require(len(stores) == allowed_stores, f'{name}: Expected {allowed_stores} stores, got {len(stores)}')
    for i in ins:
        require(not i.mnemonic.startswith(('bl', 'ret', 'br')), f'{name}: Unexpected call/ret')
        if i.group(capstone.CS_GRP_JUMP):
            tgt = i.operands[-1].imm
            if tgt not in exits:
                require(i.address < tgt < BASE + body + len(payload), f'{name}: Non-forward branch')
    return payload


def build_precision():
    stock = reference()
    out = OUTPUT_PREC
    out.mkdir(exist_ok=True)
    modules = [
        dict(name='mov_lock', src='mov_lock.S', entry='mov_lock', seam=0x395538, seam_bytes='00000090',
             body=0x1b78, limit=0x1d18, syms=dict(stock_penalize_ret=0x39553c, stock_inbox_ret=0x3956c0),
             defines=(), allowed_stores=0),
        dict(name='slot_hyst', src='slot_hyst.S', entry='slot_hyst', seam=0x3211d4, seam_bytes='e06543f9',
             body=0x1d20, limit=0x1e60, syms=dict(hyst_ret=0x3211d8),
             defines=('HYST=8',), allowed_stores=0),
        dict(name='cell_hyst', src='cell_hyst.S', entry='cell_hyst', seam=0x393bb8, seam_bytes='810c8052',
             body=0x1e60, limit=0x1fe0, syms=dict(stock_col_page=0x393000, cell_hyst_ret=0x393c10),
             defines=('DEADBAND=15',), allowed_stores=2),
    ]
    pdaf_site, pdaf_orig = 0x3745a8, '034c7879'
    pdaf_patch = struct.pack('<I', 0x52800003 | (1800 << 5))  # mov w3, #1800
    image = bytearray(stock)
    mod_info = []
    for m in modules:
        require(stock[m['seam']:m['seam']+4].hex() == m['seam_bytes'], f"{m['name']}: Unexpected seam bytes")
        require(not any(image[m['body']:m['limit']]), f"{m['name']}: Cave occupied")
        payload = compile_module(out, m['name'], m['src'], m['entry'], m['body'], m['limit'],
                                 m['syms'], m['defines'], m['allowed_stores'])
        branch = struct.pack('<I', 0x14000000 | (((m['body'] - m['seam']) // 4) & 0x3ffffff))
        image[m['seam']:m['seam']+4] = branch
        image[m['body']:m['body']+len(payload)] = payload
        mod_info.append(dict(name=m['name'], seam=hex(m['seam']), body=hex(m['body']),
                             bytes=len(payload), sha256=sha(payload)))
    require(stock[pdaf_site:pdaf_site+4].hex() == pdaf_orig, 'pdaf_f18: Unexpected seam bytes')
    image[pdaf_site:pdaf_site+4] = pdaf_patch
    mod_info.append(dict(name='pdaf_f18', seam=hex(pdaf_site), bytes=4,
                         orig=pdaf_orig, patched=pdaf_patch.hex()))
    component = lz4_pr.compress(bytes(image), total=1<<24)
    decoded = bytearray(lz4_pr.decompress(component))
    require(decoded == image, 'Compressed image differs')
    for m, info in zip(modules, mod_info):
        decoded[m['seam']:m['seam']+4] = stock[m['seam']:m['seam']+4]
        decoded[m['body']:m['body']+info['bytes']] = bytes(info['bytes'])
    decoded[pdaf_site:pdaf_site+4] = stock[pdaf_site:pdaf_site+4]
    require(decoded == stock, 'Unexpected changes outside precision stack')
    COMP_PREC.write_bytes(component)
    total = sum(m['bytes'] for m in mod_info)
    manifest = dict(model='MC8223X V2.7', purpose='Offline emulator validation only', variant='precision',
                    total_payload_bytes=total, component_bytes=len(component),
                    stock=sha(stock), image=sha(bytes(image)), component=sha(component),
                    modules=mod_info)
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(f"precision: 4-module stack {total} bytes ({len(component)} B LZ4); component roundtrip + reverse diff PASS")


def build(name='n1'):
    if name == 'precision':
        return build_precision()
    cfg = VARIANTS[name]
    stock = reference()
    require(stock[cfg['seam']:cfg['seam']+4].hex() == cfg['seam_bytes'], 'Unexpected seam bytes')
    payload = compile_point(cfg)
    patch = struct.pack('<I', 0x14000000 | (((cfg['body']-cfg['seam'])//4) & 0x3ffffff))
    image = bytearray(stock)
    image[cfg['seam']:cfg['seam']+4] = patch
    image[cfg['body']:cfg['body']+len(payload)] = payload
    if name == 'n1o':
        for addr, (expected, source) in OUT_STORES.items():
            require(stock[addr:addr+4].hex() == expected, 'Unexpected stock output store')
            image[addr] = (image[addr] & 0xe0) | source
        md = capstone.Cs(capstone.CS_ARCH_ARM64, 0)
        md.detail = True
        commit = list(md.disasm(bytes(image[cfg['ret']:0x395398]), BASE+cfg['ret']))
        require(len(commit) == 17, 'Incomplete stock commit')
        for i in commit:
            _, writes = i.regs_access()
            require(not any(i.reg_name(r) in ('w16', 'w17', 'x16', 'x17') for r in writes)
                    and not i.group(capstone.CS_GRP_JUMP) and not i.group(capstone.CS_GRP_CALL),
                    'Output registers may be clobbered')
    component = lz4_pr.compress(bytes(image), total=1<<24)
    decoded = bytearray(lz4_pr.decompress(component))
    require(decoded == image, 'Compressed image differs')
    decoded[cfg['seam']:cfg['seam']+4] = stock[cfg['seam']:cfg['seam']+4]
    decoded[cfg['body']:cfg['body']+len(payload)] = bytes(len(payload))
    if name == 'n1o':
        for addr in OUT_STORES:
            decoded[addr] = stock[addr]
    require(decoded == stock, 'Unexpected changes outside the variant patch')
    cfg['comp'].write_bytes(component)
    info = dict(model='MC8223X V2.7', purpose='Offline emulator validation only', variant=name,
                seam=hex(cfg['seam']), ret=hex(cfg['ret']), body=hex(cfg['body']),
                payload_bytes=len(payload), component_bytes=len(component),
                stock=sha(stock), payload=sha(payload), component=sha(component))
    if name == 'n1o':
        info['stores'] = {hex(a): image[a:a+4].hex() for a in OUT_STORES}
    (cfg['output']/'manifest.json').write_text(json.dumps(info, indent=2) + '\n')
    print(f"{name}: Cortex-A53 point module {len(payload)} bytes; component roundtrip + reverse diff PASS")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('variant', nargs='?', default='n1', choices=sorted(VARIANTS))
    parser.add_argument('--output-only', action='store_true', help='legacy alias for the n1o variant')
    args = parser.parse_args()
    build('n1o' if args.output_only else args.variant)
