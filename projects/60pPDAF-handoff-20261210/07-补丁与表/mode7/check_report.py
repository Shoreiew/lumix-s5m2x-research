# -*- coding: utf-8 -*-
import re
p = r'analysis\354-七件套_借空闲id造16比9h1模式.md'
txt = open(p, encoding='utf-8').read()

# extract 192B block
m = re.search(r'\*\*192 B 新字节（hex）\*\*：\s*```\n(.*?)```', txt, re.S)
hexstr = ''.join(m.group(1).split())
b = bytes.fromhex(hexstr)
pay = open(r'work/mode7/m7_payload.bin', 'rb').read()[:192]
print('192B block len', len(b), 'matches payload:', b == pay)

# extract bigcfg head block
m2 = re.search(r'预期 bigcfg10 的前 0x40 B.*?```\n(.*?)```', txt, re.S)
h = bytes.fromhex(''.join(m2.group(1).split()))
print('bigcfg head len', len(h), '0x0A', int.from_bytes(h[0x0A:0x0C], 'little'),
      '0x2D', int.from_bytes(h[0x2D:0x2F], 'little'))

# sanity numbers in text
for token in ['6084', '6104', '1138', '1370', '232', '1136', '0x20C3F60', '0x20C47A8',
              '0x10FA6E340', '0x20BADD2', '0x20BDB4C', '0x20BB438', '0x209E8C8']:
    print(token, txt.count(token))
print('lines', txt.count('\n') + 1)
