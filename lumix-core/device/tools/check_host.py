#!/usr/bin/env python3
"""Host-side checks for the device menu: navigation, themes, layouts and characters.

Run from device/:  python3 tools/check_host.py   (after `make`)
Requires no Pillow; reads the tab-separated state lines printed by build/lxhost.
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
LXHOST = HERE / 'build' / 'lxhost'
failures = 0


def state(keys, safe=False):
    cmd = [str(LXHOST)] + (['--safe'] if safe else []) + ['--keys', keys]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True)
    line = [l for l in out.stdout.splitlines() if l.startswith('tab=')][-1]
    return dict(field.split('=', 1) for field in line.split('\t') if '=' in field)


def check(ok, text):
    global failures
    failures += 0 if ok else 1
    print(('PASS ' if ok else 'FAIL ') + text)


def main():
    if not LXHOST.exists():
        print('build/lxhost missing; run make first')
        return 2
    s = state('')
    check(s['tab'] == '拍摄菜单' and s['sel'] == '照片格调' and s['rows'] == '25' and s['val'] == '标准' and s['theme'] == 'dark',
          'starts on the native shooting menu, dark theme')
    s = state('e')
    check(s['sub'] == '1' and s['rows'] == '40' and s['sel'] == '标准' and s['cur'] == '1', 'photo style opens with all 39 options')
    s = state('e' + 'r')
    check(s['note'] == '原厂功能未接入，无法修改', 'native options refuse changes')
    s = state('b')
    check(s['sub'] == '0' and s['sel'] == '照片格调', 'back returns to the function list')
    s = state('ddddddddde')
    check(s['sub'] == '1' and s['rows'] == '4' and s['sel'] == 'AF 模式', 'AF settings opens as a nested native sub-page')
    s = state('tttttt')
    check(s['tab'] == '外观' and s['sel'] == '主题', 'Tab-style key cycles to the appearance tab')
    s = state('ttttttedddet')
    check(s['theme'] == 'spongebob' and s['layout'] == '3' and s['cast'] == '1' and s['tab'] == '拍摄菜单',
          'SpongeBob theme: own layout, characters enabled, returns to the menu')
    s = state('ttttttedddetb' + 'tttttt')  # not used further; keeps navigation exercised
    for i, name in enumerate(['dark', 'light', 'cartoon', 'spongebob', 'film', 'neon', 'mint', 'mono']):
        keys = 'tttttte' + 'd' * i + 'et'
        s = state(keys)
        layout = {'cartoon': '1', 'spongebob': '3', 'film': '2'}.get(name, '0')
        cast = '1' if name == 'spongebob' else '0'
        check(s['theme'] == name and s['layout'] == layout and s['cast'] == cast,
              f' theme {name}: layout {layout}, cast {cast}')
    s = state('ttttttdrrrr')
    check(s['accent'] == 'theme', 'accent cycles back to the theme colour')
    s = state('', safe=True)
    check(s.get('safe') == '1' and s['rows'] == '25' and s['tab'] == '拍摄菜单',
          'OSD-safe layout starts on the menu and reports safe=1')
    s = state('e', safe=True)
    check(s.get('safe') == '1' and s['sub'] == '1' and s['rows'] == '40', 'OSD-safe layout keeps sub-page navigation')
    s = state('ttttttedddet', safe=True)
    check(s.get('safe') == '1' and s['theme'] == 'spongebob' and s['layout'] == '3',
          'OSD-safe layout keeps SpongeBob theme/layout')
    print('ALL HOST CHECKS PASSED' if not failures else f'{failures} host check(s) failed')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
