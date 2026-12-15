#!/usr/bin/env python3
"""Scripted emulator run for the on-device menu. No camera is involved.

  python3 drive.py <tag> [--keys "ddddde"] [--wait 240] [--no-setup]

Boots the unified emulator with a rootfs that contains the menu binary and a root shell,
walks the camera's first-run prompts over QMP, starts the menu from the shell, presses keys,
takes LCD screenshots before / during / after, then stops the emulator.
Screenshots: ~/emu-lxmenu/shots/<tag>/, logs: ~/emu-lxmenu/logs/<tag>-{uart,qemu}.log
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

HOME = Path.home()
ROOT = HOME / 'emu-lxmenu'
REPO = HOME / 's5m2-emulator'
CLEAN = HOME / 'emu-clean-1209/components'
QEMU = HOME / 'emu-unified/qemu-s5m2/build/qemu-system-aarch64'
APPEND = ('root=/dev/mtdblock0 slram=slram0,0x4012A0000,+0x00400000,slram1,0x4016A0000,+0x02060000 '
          'rootwait nr_cpu=1 nokaslr loglevel=7 console=ttyUSI0,115200n8 mem=160M rootdelay=2 init=/bin/sh')


def load_cui():
    spec = importlib.util.spec_from_file_location('cui', REPO / 'emulator/tests/camera-ui.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('tag')
    ap.add_argument('--keys', default='ddddde')
    ap.add_argument('--wait', type=float, default=240, help='seconds allowed for the first-run prompts')
    ap.add_argument('--no-setup', action='store_true')
    a = ap.parse_args()

    run, out, logs = ROOT / 'run' / a.tag, ROOT / 'shots' / a.tag, ROOT / 'logs'
    for d in (run, out, logs):
        d.mkdir(parents=True, exist_ok=True)
    sock_path = run / 'qmp.sock'
    if sock_path.exists():
        sock_path.unlink()
    uart = logs / f'{a.tag}-uart.log'
    qlog_path = logs / f'{a.tag}-qemu.log'
    for f in (uart, qlog_path):
        if f.exists():
            f.unlink()

    env = dict(os.environ, QEMU=str(QEMU), S5M2_LOG=str(uart), S5M2_TIMEOUT='0', S5M2_RTOS_ANY='1')
    cmd = [str(REPO / 'emulator/run.sh'), '--camera-ui', '--display', 'none', '--serial', 'stdio',
           '--nand-raw', str(CLEAN / 'nand.raw'), '--rtos', str(CLEAN / 'rtos.bin'),
           '--rtos-payload', str(CLEAN / 'compress_pr.bin'),
           '--kernel', str(CLEAN / 'kernel.img'), '--dtb', str(CLEAN / 'dtb.bin'),
           '--rootfs1', str(ROOT / 'rootfs/rfs1_lxmenu.img'), '--rootfs2', str(CLEAN / 'rfs2.image'),
           '--ram', '4041M', '--args', APPEND,
           '--qemu-args', '-monitor', 'none', '-qmp', f'unix:{sock_path},server=on,wait=off']
    qlog = open(qlog_path, 'wb')
    proc = subprocess.Popen(cmd, cwd=str(REPO), env=env, stdin=subprocess.PIPE, stdout=qlog,
                            stderr=subprocess.STDOUT, start_new_session=True)
    rc = 0
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(30)
                sock.connect(str(sock_path))
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        stream = sock.makefile('rwb', buffering=0)
        if 'QMP' not in json.loads(stream.readline()):
            raise RuntimeError('bad QMP greeting')
        cui = load_cui()
        cam = cui.Camera(stream, out, 60)
        cam.command('qmp_capabilities')

        def shot(name):
            cam.command('screendump', filename=str(out / f'{name}.ppm'), format='ppm')
            print(f'shot {name}', flush=True)

        def send(line):
            proc.stdin.write(line.encode() + b'\n')
            proc.stdin.flush()

        def wait_uart(text, timeout):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if text in uart.read_text(errors='replace'):
                    return True
                time.sleep(0.5)
            return False

        if not a.no_setup:
            print('setup: walking the first-run prompts', flush=True)
            cui.complete_first_setup(cam, a.wait)
        shot('00-standby')

        if not wait_uart('/ #', 180):
            raise RuntimeError('no root shell prompt')
        send('/bin/lumix-core')
        if not wait_uart('lxmenu: on screen', 60):
            raise RuntimeError('menu did not start')
        time.sleep(1.5)
        shot('01-menu')
        send(a.keys)
        time.sleep(2.5)
        shot('02-keys')
        send('q')
        if not wait_uart('lxmenu: display restored', 30):
            raise RuntimeError('menu did not exit')
        time.sleep(1.5)
        shot('03-restored')
        states = [l for l in uart.read_text(errors='replace').splitlines() if l.startswith('tab=')]
        print('STATES ' + ' || '.join(states), flush=True)
    except Exception as e:  # noqa: BLE001 - lab script: report and stop the machine
        print(f'ERROR {e!r}', flush=True)
        rc = 1
    finally:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            proc.wait(timeout=10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
        qlog.close()
        if uart.exists():
            print('uart tail: ' + uart.read_text(errors='replace')[-500:].replace('\n', ' / '), flush=True)
    sys.exit(rc)


if __name__ == '__main__':
    main()
