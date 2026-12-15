"""Generate the on-device assets: glyph atlas (font.bin) and native menu data (native.bin).

Run from anywhere:  python3 device/tools/gen_assets.py
Inputs : device/assets/NotoSansSC_*.ttf (SIL OFL 1.1), menu/native.json (from menu/import_native.py)
Outputs: device/build/font.bin, device/build/native.bin
"""
import json
import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DEVICE = Path(__file__).resolve().parents[1]
ASSETS = DEVICE / 'assets'
OUT = DEVICE / 'build'
NATIVE_JSON = DEVICE.parent / 'menu' / 'native.json'
CAST_NAMES = ['sponge', 'patrick', 'squid', 'krabs', 'gary']

# name, font file, pixel size
FACES = [
    ('R13', 'NotoSansSC_400Regular.ttf', 13),
    ('R17', 'NotoSansSC_400Regular.ttf', 17),
    ('B17', 'NotoSansSC_700Bold.ttf', 17),
    ('B22', 'NotoSansSC_700Bold.ttf', 22),
]
PAD = 2


def charset():
    chars = set(chr(c) for c in range(0x20, 0x7F)) | set('…‹›·↑↓←→°')
    data = json.loads(NATIVE_JSON.read_text(encoding='utf-8'))

    def walk(node):
        for key in ('n', 'e'):
            chars.update(node.get(key, ''))
        for kid in node.get('k', []):
            walk(kid)

    for tab in data['tabs']:
        chars.update(tab['name'])
        for item in tab['items']:
            walk(item)
    for path in sorted((DEVICE / 'src').glob('*.[ch]')):
        chars.update(ch for ch in path.read_text(encoding='utf-8') if ord(ch) > 0x7F)
    return sorted(chars), data


def build_font(chars):
    faces, bitmaps, offsets = [], bytearray(), []
    for name, filename, size in FACES:
        font = ImageFont.truetype(str(ASSETS / filename), size)
        ascent, descent = font.getmetrics()
        records = []
        for ch in chars:
            advance = int(round(font.getlength(ch)))
            width, height = advance + 2 * PAD + 2, ascent + descent + 2 * PAD
            image = Image.new('L', (max(width, 1), height), 0)
            ImageDraw.Draw(image).text((PAD, PAD + ascent), ch, font=font, fill=255, anchor='ls')
            box = image.getbbox()
            if box is None:
                records.append((ord(ch), advance, 0, 0, 0, 0, 0))
                continue
            x0, y0, x1, y1 = box
            w, h = x1 - x0, y1 - y0
            pixels = image.crop(box).tobytes()
            nibbles = bytes((p + 8) // 17 for p in pixels)
            packed = bytearray((len(nibbles) + 1) // 2)
            for i, n in enumerate(nibbles):
                packed[i // 2] |= n << (4 if i % 2 == 0 else 0)
            records.append((ord(ch), advance, w, h, x0 - PAD, y0 - (PAD + ascent), len(bitmaps)))
            bitmaps += packed
        faces.append((name, ascent, descent, records))
    out = bytearray(struct.pack('<4sI', b'LXFN', len(faces)))
    for name, ascent, descent, records in faces:
        out += struct.pack('<4sIII', name.encode(), len(records), ascent, descent)
        for cp, advance, w, h, xoff, yoff, offset in records:
            assert max(advance, w, h) <= 255 and -128 <= min(xoff, yoff) and max(xoff, yoff) <= 127
            out += struct.pack('<IBBBbbI', cp, advance, w, h, xoff, yoff, offset)
    out += bitmaps
    return bytes(out)


def build_native(data):
    strings, index = bytearray(), {}

    def sid(text):
        if text not in index:
            index[text] = len(strings)
            strings.extend(text.encode('utf-8') + b'\0')
        return index[text]

    nodes = []

    def add(item):
        start = len(nodes)
        nodes.append(None)
        kids = item.get('k', [])
        first = len(nodes) if kids else 0
        for kid in kids:
            add(kid)
        has_x = 'x' in item
        nodes[start] = (
            sid(item['i']), sid(item['n']) if 'n' in item else 0xFFFF, sid(item['e']),
            sid(item['f']) if 'f' in item else 0xFFFF,
            sid(item['c'][0]) if 'c' in item else 0xFFFF,
            sid(item['c'][1]) if 'c' in item else 0xFFFF,
            sid(item['c2']) if 'c2' in item else 0xFFFF,
            sid(item['v']) if 'v' in item else 0xFFFF,
            1 if has_x else 0, 1 if item.get('x') == 'yes' else 0,
            first, len(kids), len(nodes) - start,
        )

    tabs = []
    for tab in data['tabs']:
        first = len(nodes)
        for item in tab['items']:
            add(item)
        tabs.append((sid(tab['name']), sid(tab['tag']), first, len(tab['items']), tab['count'], tab['captured']))

    header = struct.pack('<4sIIIIIII', b'LXNV', len(index), len(strings), len(nodes), len(tabs), 0, 0, 0)
    out = bytearray(header)
    out += strings
    while len(out) % 4:
        out += b'\0'
    nodes_offset = len(out)
    for rec in nodes:
        out += struct.pack('<8HBB3H', *rec)
    tabs_offset = len(out)
    for name, tag, first, count, total, captured in tabs:
        out += struct.pack('<4HII', name, tag, first, count, total, captured)
    out[20:32] = struct.pack('<III', nodes_offset, tabs_offset, data['stats']['items'])
    return bytes(out)


def build_cast():
    # RGBA bitmaps rendered from the same SVGs as the web header (tools/render_cast.js).
    images = []
    for name in CAST_NAMES:
        im = Image.open(ASSETS / 'cast' / (name + '.png')).convert('RGBA')
        images.append((im.width, im.height, im.tobytes()))
    out = bytearray(struct.pack('<4sI', b'LXCV', len(images)))
    offset = len(out) + 8 * len(images)
    for w, h, pixels in images:
        out += struct.pack('<HHI', w, h, offset)
        offset += len(pixels)
    for _, _, pixels in images:
        out += pixels
    return bytes(out)


def main():
    OUT.mkdir(exist_ok=True)
    chars, data = charset()
    font = build_font(chars)
    (OUT / 'font.bin').write_bytes(font)
    native = build_native(data)
    (OUT / 'native.bin').write_bytes(native)
    cast = build_cast()
    (OUT / 'cast.bin').write_bytes(cast)
    print(f'font.bin   {len(font):>8} bytes  {len(chars)} chars x {len(FACES)} faces')
    print(f'native.bin {len(native):>8} bytes  {data["stats"]["items"]} items, {len(data["tabs"])} tabs')
    print(f'cast.bin   {len(cast):>8} bytes  {len(CAST_NAMES)} characters')


if __name__ == '__main__':
    sys.exit(main())
