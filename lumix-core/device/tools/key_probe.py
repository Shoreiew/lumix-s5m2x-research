#!/usr/bin/env python3
"""Verify the S5M2X key state pointer and bit map on the local emulator (offline)."""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from drive_local import Machine, HERE

OSD = 0x4212D9F40
PTR_SLOT = 0x41D1A7A98
KEY_STRUCT = 0x416D29EA0

def q_words(m, pa, n):
    return m.cam.words(pa, n)

def osd(m):
    w = q_words(m, OSD, 8)
    return w[1], w[2]

def key_event(m, key, down):
    m.cam.command('input-send-event', events=[{'type': 'key', 'data': {'key': {'type': 'qcode', 'data': key}, 'down': down}}])

def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else 'keyprobe'
    m = None
    try:
        m = Machine(tag, None, HERE / 'build' / 'rfs1_lxmenu.img', False, 'camera-ui')
        end = time.time() + 90
        while time.time() < end and osd(m) != (0x23C, 0x1001):
            time.sleep(1)
        print('first osd', [hex(x) for x in osd(m)], flush=True)
        print('ptr slot', hex(q_words(m, PTR_SLOT, 1)[0]), 'key struct', hex(q_words(m, KEY_STRUCT, 4)[0]), flush=True)
        for k in ('spc', 'f'):
            key_event(m, k, True); time.sleep(0.1); key_event(m, k, False); time.sleep(1.2)
        print('standby osd', [hex(x) for x in osd(m)], flush=True)
        time.sleep(1.0)
        for k in ('up', 'down', 'left', 'right', 'ret', 'spc', 'f', 'backspace', 'd'):
            key_event(m, k, True)
            time.sleep(0.15)
            val = q_words(m, KEY_STRUCT, 1)[0]
            key_event(m, k, False)
            print(f'key {k:9} held word=0x{val:08x}', flush=True)
            time.sleep(0.4)
        print('released word=0x%08x' % q_words(m, KEY_STRUCT, 1)[0], flush=True)
        m.shot('00-after-keys')
    except Exception as e:
        print('ERROR', repr(e), flush=True)
        if m and m.uart.exists():
            print('uart tail:', m.uart.read_text(errors='replace')[-500:].replace('\n', ' / '), flush=True)
    finally:
        if m:
            m.close()

if __name__ == '__main__':
    main()
