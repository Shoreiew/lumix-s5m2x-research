"""Replay a 960x640 screenshot with a centered 16:9 viewport. Requires Pillow."""
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / 's9port/sim/logs/unified_rec_start.png'


def render(source, state, *plugins):
    commands = subprocess.check_output([HERE / 'demo', state, *plugins], text=True)
    image = source.copy()
    draw = ImageDraw.Draw(image, 'RGBA')
    for line in commands.splitlines():
        x, y, w, h, color = line.split()
        x, y, w, h = map(int, (x, y, w, h))
        assert 0 <= x < x+w <= 960 and 0 <= y < y+h <= 540
        draw.rectangle((x, y+50, x+w-1, y+50+h-1), fill=tuple(bytes.fromhex(color)))
    return image


if __name__ == '__main__':
    base = Image.open(SOURCE).convert('RGB')
    assert base.size == (960, 640)
    grid = render(base, 'idle', 'thirds')
    border = render(base, 'recording', 'rec_border')
    both = render(base, 'recording', 'thirds', 'rec_border')
    assert render(base, 'idle', 'rec_border') == render(base, 'unknown', 'rec_border') == base
    assert render(base, 'recording') == base
    assert render(base, 'idle', 'thirds', 'rec_border') == grid
    assert both.getpixel((0, 50)) == border.getpixel((0, 50)) == (255, 57, 69)
    assert both.getpixel((320, 200)) == grid.getpixel((320, 200)) != base.getpixel((320, 200))
    for name, image in [('thirds', grid), ('rec_border', border), ('both', both)]:
        for region in [(0, 0, 960, 50), (0, 590, 960, 640)]:
            assert image.crop(region) == base.crop(region)
        assert image != base
        image.save(HERE / (name + '.png'))
    print('PASS pixel comparisons for disabled, idle, unknown, recording and both status bars')
