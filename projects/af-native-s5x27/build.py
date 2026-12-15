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


def build(name='n1'):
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
