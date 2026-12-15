"""Bundle the menu, native menu data, themes, sample photo and overlay core into one file.

Themes are plain CSS files in menu/themes/. Replace a file and rebuild to change a theme;
add a file to add a theme. Each file starts with a header:

    /*!
      name: 卡通
      order: 30
      swatch: #fff1b8,#ffffff,#ff5d8f,#2b2d42
    */
"""
import base64
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent
compiler = os.getenv('WASM_CC', 'clang')
BASE_VARS = {'bg', 'panel', 'panel2', 'line', 'text', 'muted', 'faint', 'accent', 'ink', 'focus', 'sw-off'}


def read_themes():
    themes = []
    for path in sorted((root / 'themes').glob('*.css')):
        text = path.read_text(encoding='utf-8')
        head = re.match(r'/\*!(.*?)\*/', text, re.S)
        meta = dict(re.findall(r'^\s*(\w+):\s*(.+?)\s*$', head.group(1), re.M)) if head else {}
        assert 'name' in meta, f'{path.name}: missing "name" in the header'
        missing = BASE_VARS - {name.lstrip('-') for name in re.findall(r'(--[\w-]+)\s*:', text)}
        assert not missing, f'{path.name}: missing variables {sorted(missing)}'
        assert f'#stage[data-theme="{path.stem}"]' in text, f'{path.name}: selector must use the file name'
        themes.append({'id': path.stem, 'name': meta['name'], 'order': int(meta.get('order', 100)),
                       'swatch': [c for c in meta.get('swatch', '').split(',') if c], 'css': text})
    themes.sort(key=lambda t: (t['order'], t['id']))
    assert len({t['id'] for t in themes}) == len(themes)
    return themes


themes = read_themes()
subprocess.run([sys.executable, 'import_native.py'], cwd=root, check=True)
with tempfile.TemporaryDirectory() as tmp:
    wasm = Path(tmp) / 'core.wasm'
    subprocess.run([compiler, '--target=wasm32', '-std=c11', '-Oz', '-ffreestanding',
                    '-mbulk-memory', '-nostdlib', '-I..', '-Wl,--no-entry',
                    '-Wl,--export=setup,--export=render,--export=layer,--export-memory',
                    'bridge.c', '../core.c', '../plugins/thirds.c', '../plugins/rec_border.c',
                    '-o', wasm], cwd=root, check=True)
    html = (root / 'template.html').read_text(encoding='utf-8')
    parts = [
        ('__NATIVE__', (root / 'native.json').read_text(encoding='utf-8').replace('</', '<\\/')),
        ('__THEMES__', json.dumps([{k: t[k] for k in ('id', 'name', 'swatch')} for t in themes], ensure_ascii=False)),
        ('/*__THEME_CSS__*/', '\n'.join(t['css'] for t in themes)),
        ('__CORE__', base64.b64encode(wasm.read_bytes()).decode('ascii')),
        ('__LAKE__', base64.b64encode((root / 'lake.jpg').read_bytes()).decode('ascii')),
    ]
    for token, value in parts:
        assert html.count(token) == 1, token
        html = html.replace(token, value)
    (root / 'Lumix-Core.html').write_text(html, encoding='utf-8')
print('themes: ' + ', '.join(f"{t['name']}({t['id']})" for t in themes))
