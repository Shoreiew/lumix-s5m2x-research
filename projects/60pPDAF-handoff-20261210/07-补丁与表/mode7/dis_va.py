# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, r'work\modedeep')
import mm

def dva(va, n=60):
    f = va - mm.BASE
    print('=== VA %#x -> file %#x ===' % (va, f))
    mm.dis(f, n)

for va, n in [(0x11D3B2100, 70), (0x11D3B1040, 80), (0x11D3B0AF0, 40),
              (0x11D3B1200, 80)]:
    dva(va, n)
