#!/usr/bin/env python3
"""逐帧核验 af_step。统计实际执行的 AArch64 指令，不能换算为机内耗时。"""

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import unicorn as uc
from unicorn import arm64_const as arm

HERE = Path(__file__).resolve().parent
ENTRY, RETURN, TOP = 0x100000, 0x200000, 0x300000
STACK = 64 * 1024
TIMEOUT_US = 2_000_000
FLAGS = ("-std=c11 -O2 -mcpu=cortex-a53 -mgeneral-regs-only --target=aarch64-none-elf "
         "-ffreestanding -fno-builtin -fno-stack-protector -ffunction-sections").split()


def build(llvm_bin, optimization='O2'):
    flags = ['-' + optimization if flag == '-O2' else flag for flag in FLAGS]
    def tool(name):
        path = llvm_bin / name
        return path.absolute() if path.is_file() else name

    clang, lld = tool('clang'), tool('ld.lld')
    with TemporaryDirectory() as tmp:
        # 入口放在首字节，保留可达子函数、常量和对齐填充，不带 ELF 文件头。
        Path(tmp, 'link.ld').write_text('''ENTRY(af_step)
SECTIONS {
  . = START;
  .text : { *(.text.af_step) *(.text .text.*) }
  .rodata : { *(.rodata .rodata.*) }
  .data : { *(.data .data.*) }
  .bss : { *(.bss .bss.* COMMON) }
  ASSERT(af_step == START, "af_step must be first")
  ASSERT(SIZEOF(.data) + SIZEOF(.bss) == 0, "unexpected mutable globals")
}''')
        subprocess.run([clang, *flags, '-c', HERE / 'selector.c', '-o', 'step.o'], cwd=tmp, check=True)
        subprocess.run([lld, '--gc-sections', '--oformat=binary', f'--defsym=START={ENTRY}',
                        '-T', 'link.ld', 'step.o', '-o', 'step.bin'], cwd=tmp, check=True)
        image = Path(tmp, 'step.bin').read_bytes()
    versions = [subprocess.check_output([x, '--version'], text=True).splitlines()[0] for x in (clang, lld)]
    return image, versions


def measure(image, vectors, limit):
    ns, no = vectors['stateBytes'], vectors['outBytes']
    if not all(type(n) is int and n > 0 for n in (ns, no, limit)):
        raise ValueError('stateBytes, outBytes and limit must be positive integers')
    cpu = uc.Uc(uc.UC_ARCH_ARM64, uc.UC_MODE_LITTLE_ENDIAN, cpu=arm.UC_CPU_ARM64_A53)
    read, rw = uc.UC_PROT_READ, uc.UC_PROT_READ | uc.UC_PROT_WRITE
    cpu.mem_map(ENTRY, (len(image) + 4095) & -4096, read | uc.UC_PROT_EXEC)
    cpu.mem_write(ENTRY, image)
    cpu.mem_map(TOP - STACK, STACK, rw)

    # 每个缓冲区末端紧接未映射页。只读限制作用于被测程序。
    end = TOP
    args = []
    for i, (size, perm) in enumerate(((ns, rw), (516, read), (48, read), (no, rw))):
        span = (size + 4095) & -4096
        cpu.mem_map(end + 4096, span, perm)
        end += 4096 + span
        args.append(end - size)
        cpu.reg_write(arm.UC_ARM64_REG_X0 + i, args[-1])
    state, block, inp, out = args
    cpu.reg_write(arm.UC_ARM64_REG_SP, TOP)
    cpu.reg_write(arm.UC_ARM64_REG_LR, RETURN)
    initial = cpu.context_save()  # 只恢复寄存器，状态内存按 run 延续。
    steps = depth = 0

    def observe(machine, pc, size, data):
        nonlocal steps, depth
        steps += 1
        used = TOP - machine.reg_read(arm.UC_ARM64_REG_SP)
        if not 0 <= used <= STACK:
            raise ValueError(f'invalid SP at {pc:#x}')
        depth = max(depth, used)

    cpu.hook_add(uc.UC_HOOK_CODE, observe)
    counts = defaultdict(list)
    for run in vectors['runs']:
        cpu.mem_write(state, bytes(ns))
        for index, frame in enumerate(run['frames']):
            where = f"{run['name']}[{index}] ({frame['tag']})"

            def decode(field, length):
                buf = bytes.fromhex(frame[field])
                if len(buf) != length:
                    raise ValueError(f'{where}: {field} requires {length} bytes, got {len(buf)}')
                return buf

            cpu.mem_write(block, decode('block', 516))
            cpu.mem_write(inp, decode('input', 48))
            cpu.mem_write(out, bytes(no))
            cpu.context_restore(initial)
            steps = 0
            try:
                cpu.emu_start(ENTRY, RETURN, timeout=TIMEOUT_US, count=limit)
            except (uc.UcError, ValueError) as exc:
                raise ValueError(f'{where}: {exc} after {steps} instructions') from exc
            if cpu.query(uc.UC_QUERY_TIMEOUT):
                raise ValueError(f'{where}: timeout after {steps} instructions')
            pc = cpu.reg_read(arm.UC_ARM64_REG_PC)
            if steps > limit or (steps == limit and pc != RETURN):
                raise ValueError(f'{where}: instruction limit {limit} exceeded')
            if not steps or pc != RETURN or cpu.reg_read(arm.UC_ARM64_REG_SP) != TOP:
                raise ValueError(f'{where}: incomplete return at {pc:#x}')

            # 期望值只在返回后读取，绝不写入模拟内存。
            for field, addr, n in (('output', out, no), ('state', state, ns)):
                got, ref = cpu.mem_read(addr, n), decode(field, n)
                if got != ref:
                    k = next(i for i in range(n) if got[i] != ref[i])
                    raise ValueError(f'{where}: {field}+{k} A53={got[k]:02x}, WASM={ref[k]:02x}')
            counts[frame['tag']].append(steps)

    if not counts:
        raise ValueError('no frames to verify')
    groups = {tag: dict(n=len(c), min=min(c), mean=sum(c) / len(c), max=max(c))
              for tag, c in counts.items()}
    return dict(stateBytes=ns, outBytes=no, frames=sum(map(len, counts.values())),
                stackBytes=depth, imageBytes=len(image), maxInstructions=max(map(max, counts.values())),
                groups=groups, instructionLimit=limit, timeoutUs=TIMEOUT_US,
                target='AArch64 Cortex-A53', unicorn=uc.__version__, verified='output+state')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vectors', type=Path, default=HERE / 'vectors.json')
    parser.add_argument('--output', type=Path, default=HERE / 'bench.json')
    parser.add_argument('--optimization', choices=['O2', 'Os', 'Oz'], default='O2')
    parser.add_argument('--llvm-bin', type=Path, default=os.getenv('LLVM_BIN', '/opt/homebrew/opt/llvm/bin'))
    parser.add_argument('--limit', type=int, default=20_000, help='单次调用的指令上限（默认 20000）')
    args = parser.parse_args()
    if args.optimization != 'O2' and args.output.resolve() == (HERE / 'bench.json').resolve():
        parser.error('use --output for alternate builds to preserve the release measurement')
    try:
        vectors = json.loads(args.vectors.read_bytes())
        signature = {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()[:16]
                     for name in ('selector.c', 'selector.wasm', 'vectors.js', 'lab.js')}
        if vectors.get('signature') != signature:
            raise ValueError('stale vectors: rebuild the core and regenerate vectors.js output')
        image, versions = build(args.llvm_bin, args.optimization)
        result = measure(image, vectors, args.limit)
        if result['stackBytes'] > 512 or result['stateBytes'] > 256:
            raise ValueError('memory budget exceeded')
        result['signature'] = signature
        result['optimization'] = args.optimization
        result['clang'], result['lld'] = versions
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        print(f"{result['frames']} frames verified, max {result['maxInstructions']} instructions, "
              f"stack {result['stackBytes']} B, image {len(image)} B")
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError, uc.UcError) as exc:
        parser.exit(1, f'bench: {exc}\n')


if __name__ == '__main__':
    main()
