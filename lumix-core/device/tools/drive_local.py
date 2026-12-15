#!/usr/bin/env python3
"""On-device menu on the local emulator (macOS host, ~/emu-s5m2x). No camera is involved.

  python3 drive_local.py probe                 # map camera keys to the RTOS key word
  python3 drive_local.py run <tag> [--keys "ddddde"] [--wait 240] [--no-setup] [--vnc :1] [--keep]

Boots the local unified emulator with a rootfs that contains the menu binary and a root shell,
walks the camera's first-run prompts over QMP, starts the menu from the shell, presses keys on
the serial console, takes LCD screenshots before / during / after, then stops the emulator.
With --keep the machine stays up (and --vnc exposes its screen) so the menu can be operated.
Outputs: device/build/run/<tag>/ (screenshots, uart.log, qemu.log, qmp.sock).
"""
import argparse
import importlib.util
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
EMU = Path.home() / 'emu-s5m2x'
REPO = EMU / 'runtime'
CLEAN = REPO / 'components'
QEMU = EMU / 'build/qemu-system-aarch64'
APPEND = ('root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 '
          'rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M rootdelay=2 init=/bin/sh')
KEY_WORD = 0x416D240F0
PROBE_KEYS = ['up', 'down', 'left', 'right', 'ret', 'esc', 'tab', 'spc', 'backspace', 'd', 'f']


def load_cui():
    spec = importlib.util.spec_from_file_location('cui', REPO / 'emulator/tests/camera-ui.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Machine:
    def __init__(self, tag, vnc=None, rootfs1=None, normal_init=False, launcher_mode='camera-ui', sd_image=None):
        self.out = HERE / 'build' / 'run' / tag
        self.out.mkdir(parents=True, exist_ok=True)
        self.sock_path = self.out / 'qmp.sock'
        if self.sock_path.exists():
            self.sock_path.unlink()
        self.uart = self.out / 'uart.log'
        self.qlog = self.out / 'qemu.log'
        env = dict(os.environ, QEMU=str(QEMU), S5M2_LOG=str(self.uart), S5M2_TIMEOUT='0', S5M2_RTOS_ANY='1',
                   S5M2_DISP='1', S5M2_GPU_VG='gc355', S5M2_KEYS='1', S5M2_MICON='1', S5M2_I2C='1')
        extra = ['-monitor', 'none', '-qmp', f'unix:{self.sock_path},server=on,wait=off']
        if vnc:
            extra += ['-vnc', vnc]
        head = [str(REPO / 'emulator/run.sh')] + (['--sd-image', str(sd_image)] if sd_image else ['--no-card']) + ['--display', 'none', '--serial', 'stdio',
                '--rtos', str(CLEAN / 'rtos.bin'), '--rtos-payload', str(CLEAN / 'compress_pr.bin')]
        if launcher_mode == 'camera-ui':
            # --kernel resets the launcher's mode, so --camera-ui has to come after it.
            head += ['--nand-raw', str(CLEAN / 'nand.raw'), '--kernel', str(CLEAN / 'kernel.img'),
                     '--dtb', str(CLEAN / 'dtb.bin'), '--camera-ui']
        else:
            # kernel mode: no NAND, the camera UI does not run; --camera-ui first, then --kernel
            head += ['--camera-ui', '--kernel', str(CLEAN / 'kernel.img'), '--dtb', str(CLEAN / 'dtb.bin')]
        cmd = head + [
               '--rootfs1', str((rootfs1 or HERE / 'build/rfs1_lxmenu.img').resolve()), '--rootfs2', str(CLEAN / 'rfs2.image'),
               '--ram', '4041M', '--args', APPEND.replace(' init=/bin/sh', '') if normal_init else APPEND,
               '--qemu-args'] + extra
        (self.out / 'cmdline.txt').write_text(' '.join(cmd) + '\n')
        self.log = open(self.qlog, 'wb')
        self.proc = subprocess.Popen(cmd, cwd=str(REPO), env=env, stdin=subprocess.PIPE, stdout=self.log,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + 60
        while True:
            try:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(30)
                sock.connect(str(self.sock_path))
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        self.stream = sock.makefile('rwb', buffering=0)
        if 'QMP' not in json.loads(self.stream.readline()):
            raise RuntimeError('bad QMP greeting')
        self.cui = load_cui()
        self.cam = self.cui.Camera(self.stream, self.out, 60)
        self.cam.command('qmp_capabilities')

    def shot(self, name):
        self.cam.command('screendump', filename=str(self.out / f'{name}.ppm'), format='ppm')
        print(f'shot {name}', flush=True)

    def send(self, line):
        self.proc.stdin.write(line.encode() + b'\n')
        self.proc.stdin.flush()

    def wait_uart(self, text, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if text in self.uart.read_text(errors='replace'):
                return True
            time.sleep(0.3)
        return False

    def key(self, qcode, down):
        self.cam.command('input-send-event', events=[{'type': 'key', 'data': {'key': {'type': 'qcode', 'data': qcode}, 'down': down}}])

    def word(self):
        return self.cam.words(KEY_WORD, 1)[0]

    def probe(self):
        for qcode in PROBE_KEYS:
            end = time.monotonic() + 5
            while self.word() and time.monotonic() < end:
                time.sleep(0.05)
            base = self.word()
            self.key(qcode, True)
            seen, end = base, time.monotonic() + 4
            while time.monotonic() < end:
                seen = self.word()
                if seen != base:
                    break
                time.sleep(0.04)
            self.key(qcode, False)
            print(f'key {qcode:10} base=0x{base:08x} pressed=0x{seen:08x} new=0x{seen & ~base:08x}', flush=True)
            time.sleep(0.5)

    def close(self):
        try:
            os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
            self.proc.wait(timeout=10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.log.close()


def serve_control(machine, port):
    """Local control channel for the viewer: "key <chars>", "shot", "quit" (one per line)."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(('127.0.0.1', port))
    server.listen(4)
    server.settimeout(0.5)
    print(f'control: 127.0.0.1:{port}  lcd={machine.out / "lcd.ppm"}', flush=True)
    machine.stop = False
    try:
        while not machine.stop:
            try:
                conn, _ = server.accept()
            except socket.timeout:
                continue
            with conn:
                stream = conn.makefile('rwb')
                try:
                    for line in stream:
                        command = line.decode(errors='replace').strip()
                        if command.startswith('key '):
                            machine.send(command[4:])
                            stream.write(b'ok\n')
                        elif command == 'shot':
                            tmp, final = machine.out / 'lcd.tmp.ppm', machine.out / 'lcd.ppm'
                            machine.cam.command('screendump', filename=str(tmp), format='ppm')
                            tmp.replace(final)
                            stream.write(b'ok\n')
                        elif command == 'quit':
                            stream.write(b'ok\n')
                            machine.stop = True
                            break
                        else:
                            stream.write(b'err\n')
                        stream.flush()
                except ConnectionError:
                    # A viewer that is closed or killed must not take the emulator down with it.
                    print('control: client disconnected', flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        server.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['probe', 'run', 'boot', 'inspect'])
    ap.add_argument('--rootfs1', type=Path)
    ap.add_argument('--normal-init', action='store_true', help='boot the stock init instead of a root shell')
    ap.add_argument('--boot-wait', type=float, default=25, help='boot mode: seconds to wait before the first screenshot')
    ap.add_argument('tag', nargs='?', default='lx1')
    ap.add_argument('--keys', default='ddddde')
    ap.add_argument('--wait', type=float, default=240, help='seconds allowed for the first-run prompts')
    ap.add_argument('--no-setup', action='store_true')
    ap.add_argument('--vnc')
    ap.add_argument('--keep', action='store_true', help='leave the machine and the menu running')
    ap.add_argument('--launcher-mode', choices=['camera-ui', 'kernel'], default='camera-ui')
    ap.add_argument('--control-port', type=int, default=59701, help='keep mode: local port for keys and screenshots')
    a = ap.parse_args()
    if a.mode == 'probe':
        a.tag = 'probe'
    rc = 0
    machine = None
    try:
        machine = Machine(a.tag, a.vnc, a.rootfs1, a.normal_init, a.launcher_mode)
        if not a.no_setup:
            print('setup: walking the first-run prompts', flush=True)
            try:
                machine.cui.complete_first_setup(machine.cam, a.wait)
            except Exception as e:  # noqa: BLE001 - keep going: the console check still tells us something
                print(f'setup failed: {e!r}', flush=True)
        machine.shot('00-standby')
        if a.mode == 'inspect':
            # Show which display-related variables the emulator process really got.
            pid = subprocess.run(['pgrep', '-f', 'qemu-system-aarch64'], capture_output=True, text=True).stdout.split()
            for one in pid:
                env = subprocess.run(['ps', 'eww', '-p', one], capture_output=True, text=True).stdout
                print('qemu env: ' + ' '.join(sorted(x for x in env.split() if x.startswith('S5M2_'))), flush=True)
            # Start the menu, then read back what the guest wrote: OSD descriptor, DISP registers, frame.
            if not machine.wait_uart('sh-', 180):
                raise RuntimeError('no root shell prompt')
            machine.send('/bin/lumix-core')
            if not machine.wait_uart('lxmenu: on screen', 60):
                raise RuntimeError('menu did not start')
            time.sleep(1.0)
            machine.cam.command('pmemsave', val=0x415CF2000, size=0x1000, filename=str(machine.out / 'osd-desc.bin'))
            machine.cam.command('pmemsave', val=0x16484000, size=0x100, filename=str(machine.out / 'disp-ch1.bin'))
            machine.cam.command('pmemsave', val=0x16484200, size=0x100, filename=str(machine.out / 'disp-ch1-200.bin'))
            machine.cam.command('pmemsave', val=0x16485200, size=0x40, filename=str(machine.out / 'disp-ch1-1200.bin'))
            machine.cam.command('pmemsave', val=0x414000000, size=640 * 1536, filename=str(machine.out / 'plane-y.bin'))
            machine.cam.command('pmemsave', val=0x414100000, size=640 * 1536, filename=str(machine.out / 'plane-c.bin'))
            machine.send('q')
            machine.wait_uart('lxmenu: display restored', 30)
            return 0
        if a.mode == 'boot':
            time.sleep(a.boot_wait)
            print('osd: ' + ' '.join(hex(w) for w in machine.cam.osd()) + ' app: ' + hex(machine.cam.words(0x415D9B100, 1)[0]), flush=True)
            machine.shot('01-after-wait')
            machine.send('')
            time.sleep(3)
            machine.shot('02-console')
            return 0
        if a.mode == 'probe':
            machine.probe()
            return 0
        if not machine.wait_uart('sh-', 180):  # busybox prints "sh-3.2# " when /bin/sh runs as init
            raise RuntimeError('no root shell prompt')
        machine.send('/bin/lumix-core')
        if not machine.wait_uart('lxmenu: on screen', 60):
            raise RuntimeError('menu did not start')
        time.sleep(1.5)
        machine.shot('01-menu')
        machine.send(a.keys)
        time.sleep(2.5)
        machine.shot('02-keys')
        if a.keep:
            print(f'running: qmp={machine.sock_path}' + (f' vnc={a.vnc}' if a.vnc else ''), flush=True)
            serve_control(machine, a.control_port)
            machine.send('q')
        else:
            machine.send('q')
        if not machine.wait_uart('lxmenu: display restored', 30):
            raise RuntimeError('menu did not exit')
        time.sleep(1.5)
        machine.shot('03-restored')
        states = [l for l in machine.uart.read_text(errors='replace').splitlines() if l.startswith('tab=')]
        print('STATES ' + ' || '.join(states), flush=True)
    except Exception as e:  # noqa: BLE001 - lab script: report and stop the machine
        print(f'ERROR {e!r}', flush=True)
        rc = 1
    finally:
        if machine:
            if machine.uart.exists():
                print('uart tail: ' + machine.uart.read_text(errors='replace')[-500:].replace('\n', ' / '), flush=True)
            machine.close()
    return rc


if __name__ == '__main__':
    sys.exit(main())
