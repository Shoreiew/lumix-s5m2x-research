#!/usr/bin/env python3
"""Offline camera-UI coexistence test on the local emulator.

Boots camera-ui mode with an SD image, reaches standby, copies the menu to tmpfs
(the camera UI overwrites the injected low-RAM rootfs in this boot mode), starts
the menu, checks DISP ownership, then drives it once through the RTOS key bitmap
with QMP keys. Saves screenshots under build/run/<tag>/.
"""
import shutil, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from drive_local import Machine, HERE

OSD = 0x4212D9F40
DISP = 0x16484000

def osd(m):
    w = m.cam.words(OSD, 8); return w[1], w[2]

def disp(m):
    a = m.cam.words(DISP + 0x200, 4)
    y = m.cam.words(DISP + 0x210, 2)
    c = m.cam.words(DISP + 0x230, 2)
    k = m.cam.words(DISP + 0x1224, 1)[0]
    return a, y, c, k

def key_event(m, key, down):
    m.cam.command('input-send-event', events=[{'type': 'key', 'data': {'key': {'type': 'qcode', 'data': key}, 'down': down}}])

def press(m, k, hold=0.1):
    key_event(m, k, True); time.sleep(hold); key_event(m, k, False)

def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else 'overlay'
    m = None
    try:
        sd = HERE / 'build' / 'run' / tag / 'sd.raw'
        sd.parent.mkdir(parents=True, exist_ok=True)
        if not sd.exists():
            shutil.copyfile(Path.home() / 'emu-s5m2x/runtime/sd/emusd.pristine.raw', sd)
        m = Machine(tag, None, HERE / 'build' / 'rfs1_lxmenu_emu.img', False, 'camera-ui', sd_image=sd)
        if not m.wait_uart('sh-', 30):
            print('no shell prompt', flush=True)
        # The camera UI overwrites the low-RAM rootfs a few seconds into its boot.
        # Mount rfs2 (for chmod) and tmpfs, copy the binary there immediately.
        m.send('mount -t squashfs /dev/mtdblock1 /mnt/rfs2; mount -t tmpfs tmpfs /tmp; cat /bin/lumix-core > /tmp/lx; chmod 755 /tmp/lx; ls -l /tmp/lx')
        time.sleep(2.0)
        print('tmpfs copy uart:', [l for l in m.uart.read_text(errors='replace').splitlines() if '/tmp/lx' in l][-3:], flush=True)
        end = time.time() + 90
        while time.time() < end and osd(m) != (0x23C, 0x1001):
            time.sleep(1)
        print('first screen osd', [hex(x) for x in osd(m)], flush=True)
        press(m, 'spc'); time.sleep(1.5)
        press(m, 'f'); time.sleep(1.5)
        print('after setup osd', [hex(x) for x in osd(m)], flush=True)
        m.shot('00-standby')
        # start the menu from the Linux shell
        m.send('/tmp/lx')
        if not m.wait_uart('lxmenu: on screen', 30):
            print('menu did not start', flush=True)
        time.sleep(1.5)
        print('disp', [list(map(hex, x)) if isinstance(x, list) else hex(x) for x in disp(m)], flush=True)
        m.shot('01-menu')
        time.sleep(3)
        print('disp after 3s', [list(map(hex, x)) if isinstance(x, list) else hex(x) for x in disp(m)], flush=True)
        m.shot('02-menu-after-3s')
        # Hardware-key path. In the x27 bitmap QMP 'down' is 0x10 (CENTER), QMP 'ret' is 0x2000
        # (Q_MENU) and QMP 'up' is 0x8 (DOWN). The camera UI receives the same keys, so
        # OVERLAY_NAV=up is available for a navigation-only run that avoids opening its menu.
        import os
        nav = os.environ.get('OVERLAY_NAV', 'center')
        if nav == 'up':
            for _ in range(2):
                key_event(m, 'up', True); time.sleep(0.7); key_event(m, 'up', False); time.sleep(1.0)
            m.shot('03-hwkey-nav')
        else:
            key_event(m, 'down', True); time.sleep(0.7); key_event(m, 'down', False); time.sleep(1.5)
            m.shot('03-hwkey-center')
            key_event(m, 'ret', True); time.sleep(0.7); key_event(m, 'ret', False); time.sleep(1.5)
            m.shot('04-hwkey-back')
        uart = m.uart.read_text(errors='replace')
        print('hwkey lines:', [l for l in uart.splitlines() if l.startswith('hwkey')][-4:], flush=True)
        print('states after hw keys:', [l for l in uart.splitlines() if l.startswith('tab=')][-3:], flush=True)
        m.send('dd')
        time.sleep(1.0)
        m.shot('05-menu-key-d')
        m.send('q')
        print('restored:', m.wait_uart('lxmenu: display restored', 30), flush=True)
        time.sleep(1.0)
        m.shot('06-restored')
        print('osd end', [hex(x) for x in osd(m)], flush=True)
    except Exception as e:
        print('ERROR', repr(e), flush=True)
        if m and m.uart.exists():
            print('uart tail:', m.uart.read_text(errors='replace')[-500:].replace('\n', ' / '), flush=True)
    finally:
        if m:
            m.close()

if __name__ == '__main__':
    main()
