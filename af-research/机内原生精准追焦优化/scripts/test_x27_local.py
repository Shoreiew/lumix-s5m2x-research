"""Local x27 full-machine QEMU boot & PA byte-for-byte readback verification
for out-precision/06_compress_pr.S5X27-PREC.emu.bin.
"""
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'work/upd_tools'))
import lz4_pr

EMU = Path(os.environ.get('EMU_ROOT', Path.home() / 'emu-s5m2x'))
QEMU = EMU / 'build/qemu-system-aarch64'
COMP = HERE / 'out-precision/06_compress_pr.S5X27-PREC.emu.bin'
OUT = EMU / 'runs/prec-smoke'
PA_BASE = 0x41CA36000

READS = [
    ('mov_lock_cave',  0x1B78,   260),
    ('slot_hyst_cave', 0x1D20,   284),
    ('cell_hyst_cave', 0x1E60,   112),
    ('mov_lock_seam',  0x395538, 4),
    ('slot_hyst_seam', 0x3211D4, 4),
    ('cell_hyst_seam', 0x393BB8, 4),
    ('pdaf_f18_site',  0x3745A8, 4),
]


class QMP:
    def __init__(self, path, timeout=30):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(timeout)
        deadline = time.time() + timeout
        while True:
            try:
                self.s.connect(str(path))
                break
            except OSError:
                if time.time() > deadline:
                    raise
                time.sleep(0.1)
        self.f = self.s.makefile('rwb')
        self._read()
        self.cmd('qmp_capabilities')

    def _read(self):
        while True:
            line = self.f.readline()
            if not line:
                raise EOFError('QMP closed')
            msg = json.loads(line)
            if 'event' not in msg:
                return msg

    def cmd(self, name, **args):
        req = {'execute': name}
        if args:
            req['arguments'] = args
        self.f.write(json.dumps(req).encode() + b'\n')
        self.f.flush()
        msg = self._read()
        if 'error' in msg:
            raise RuntimeError(f'QMP {name}: {msg["error"]}')
        return msg.get('return')

    def close(self):
        try:
            self.cmd('quit')
        except Exception:
            pass
        self.s.close()


def main():
    assert QEMU.exists(), f'Missing {QEMU}'
    assert COMP.exists(), f'Missing {COMP}'
    OUT.mkdir(parents=True, exist_ok=True)
    qmp_sock = Path('/tmp/s5m2-prec-smoke.qmp')
    if qmp_sock.exists():
        qmp_sock.unlink()

    expected_img = lz4_pr.decompress(COMP.read_bytes())
    uart_path = OUT / 'uart.log'
    ppm_path = OUT / 'screen.ppm'

    env = os.environ.copy()
    env.update(
        S5M2_RTOS=str(EMU / 'runtime/rtos_x27.bin'),
        S5M2_RTOS_ANY='1',
        S5M2_RTOS_PAYLOAD=str(COMP),
        S5M2_NAND_RAW=str(EMU / 'runtime/s5m2x-pristine.raw'),
        S5M2_NAND_CMD='1',
        S5M2_DISP='1',
        S5M2_GPU_VG='gc355',
        S5M2_MICON='1',
        S5M2_I2C='1',
        S5M2_KEYS='1',
        S5M2_BIS_SPI='1',
        S5M2_SENSOR_SYNC='1',
        S5M2_BOOT_AFF3='1',
        S5M2_EXTRA_MEM='1',
        S5M2_RTOS_DELAY_MS='4000',
        S5M2_RTOS_MPIDR='1',
        S5M2_RTOS_HANDSHAKE='1',
        S5M2_RTOS_NOPSTART='1',
        S5M2_RTOS_HIRAM='1',
        S5M2_RTOS_L2FIX='1',
        S5M2_IPCU_SPI_QUIET='1',
    )

    append = (
        'root=/dev/mtdblock0 '
        'slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 '
        'rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M'
    )
    cmd = [
        str(QEMU), '-M', 's5m2', '-m', '1G', '-smp', '4',
        '-display', 'none', '-monitor', 'none', '-serial', 'stdio',
        '-no-reboot', '-snapshot',
        '-kernel', str(EMU / 'runtime/x27/kernel_x27.img'),
        '-dtb', str(EMU / 'runtime/x27/dtb_x27_cam.dtb'),
        '-append', append,
        '-device', f'loader,file={EMU}/runtime/x27/rfs1_x27.image,addr=0x4012a0000,force-raw=on',
        '-device', f'loader,file={EMU}/runtime/x27/rfs2_x27.image,addr=0x4016a0000,force-raw=on',
        '-qmp', f'unix:{qmp_sock},server=on,wait=off',
    ]

    print(f'Launching local x27 QEMU with {COMP.name} ...', flush=True)
    uart_f = uart_path.open('wb')
    proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=uart_f, stderr=uart_f)
    q = None
    try:
        q = QMP(qmp_sock, timeout=30)
        t0 = time.monotonic()
        booted = False
        while time.monotonic() - t0 < 120:
            if proc.poll() is not None:
                raise RuntimeError(f'QEMU exited early rc={proc.returncode}')
            data = uart_path.read_bytes()
            if b'bootup done' in data:
                booted = True
                print(f'Reached "bootup done" in {time.monotonic() - t0:.1f}s!', flush=True)
                time.sleep(5)
                break
            time.sleep(2)
        if not booted:
            print(f'Warning: "bootup done" not seen in 120s (uart size={uart_path.stat().st_size} B)', flush=True)

        # Screendump
        try:
            q.cmd('screendump', filename=str(ppm_path))
            print(f'Screendump saved: {ppm_path} ({ppm_path.stat().st_size} B)', flush=True)
        except Exception as e:
            print(f'Screendump skipped: {e}', flush=True)

        # PA byte-for-byte readback
        all_ok = True
        for name, off, size in READS:
            pa = PA_BASE + off
            dump = OUT / f'{name}.bin'
            q.cmd('pmemsave', val=pa, size=size, filename=str(dump))
            got = dump.read_bytes()
            exp = expected_img[off:off+size]
            match = (got == exp)
            all_ok &= match
            print(f'  PA 0x{pa:09x} ({name:14s}, {size:3d} B): match={match}  got={got[:8].hex()}  exp={exp[:8].hex()}', flush=True)

        status = q.cmd('query-status')
        print(f'QEMU status: {status}', flush=True)
        assert booted, 'Did not reach bootup done'
        assert all_ok, 'PA readback mismatch!'
        print('LOCAL x27 SMOKE + 7/7 PA READBACK: ALL PASS!', flush=True)
    finally:
        if q:
            q.close()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        uart_f.close()
        if qmp_sock.exists():
            qmp_sock.unlink()


if __name__ == '__main__':
    main()
