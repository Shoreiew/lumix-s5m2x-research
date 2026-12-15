"""Convert the S5M2X V2.7 native menu definition and one read-only camera capture into menu data.

Sources (both local, read-only):
  work/alldiff/rootfs/v27_r0_x/etc/menuxml/MC8223X_allmenu.xml  static menu, identical to the
      cam.cgi?mode=getinfo&type=allmenu response captured on 2026-11-30
  work/facteth/raw3/curmenu.body.bin                            cam.cgi?mode=getinfo&type=curmenu
      captured 2026-11-30, one SD/MOV shooting state; values are a snapshot, not live
"""
import json
import re
from pathlib import Path
import xml.etree.ElementTree as ET

WORKSPACE = Path(__file__).resolve().parents[3]
XML = WORKSPACE / 'work/alldiff/rootfs/v27_r0_x/etc/menuxml/MC8223X_allmenu.xml'
CAPTURE = WORKSPACE / 'work/facteth/raw3/curmenu.body.bin'
OUT = Path(__file__).resolve().parent / 'native.json'

# Section tags are firmware identifiers; the names are this menu's own labels.
TABS = [
    ('record_menu', '拍摄菜单', ['record_menu']),
    ('record_qmenu', '快捷菜单', ['record_qmenu']),
    ('record_top', '顶部栏', ['record_top']),
    ('record_tab', '触控标签', ['record_tab', 'record_tab2']),
]

root = ET.parse(XML).getroot()
menuset = root.find('menuset')
titles = {lang.get('code'): {t.get('id'): (t.text or '') for t in lang.findall('title')}
          for lang in menuset.find('titlelist')}
EN, ZH = titles['en'], titles['zh-CN']

cap = {}
for item_id, attrs in re.findall(r'<item id="([^"]+)"([^>]*)/>', CAPTURE.read_text(encoding='utf-8', errors='replace')):
    enable = re.search(r'enable="([^"]*)"', attrs)
    value = re.search(r'value="([^"]*)"', attrs)
    cap.setdefault(item_id, (enable.group(1) if enable else None, value.group(1) if value else None))

stats = {'items': 0, 'zh': 0, 'top': 0, 'top_zh': 0, 'captured': 0}


def node(item):
    a = item.attrib
    title_id = a['title_id']
    out = {'i': a['id'].removeprefix('menu_item_id_'), 'e': EN[title_id]}
    if title_id in ZH:
        out['n'] = ZH[title_id]
        stats['zh'] += 1
    if a.get('func_type'):
        out['f'] = a['func_type']
    if a.get('cmd_type'):
        out['c'] = [a['cmd_type'], a.get('cmd_value', '')]
    if a.get('cmd_value2'):
        out['c2'] = a['cmd_value2']
    if a.get('min_val'):
        out['r'] = [a['min_val'], a['max_val'], a['step_val']]
    if a['id'] in cap:
        out['x'] = cap[a['id']][0]
        if cap[a['id']][1] is not None:
            out['v'] = cap[a['id']][1]
            stats['captured'] += 1
    stats['items'] += 1
    # Options are wrapped in <group>; sub-pages are wrapped in <menu>; some are nested directly.
    kids = [node(k) for child in item for k in ([child] if child.tag == 'item' else child.findall('item'))]
    if kids:
        out['k'] = kids
    return out


tabs = []
for tag, name, sections in TABS:
    items = []
    for section in sections:
        items += [node(it) for it in menuset.find(section).find('menu').findall('item')]
    stats['top'] += len(items)
    stats['top_zh'] += sum(1 for it in items if 'n' in it)
    tabs.append({'tag': tag, 'name': name, 'sections': sections, 'count': stats['items'] - sum(t['count'] for t in tabs),
                 'items': items})

def nodes(items):
    for item in items:
        yield item
        yield from nodes(item.get('k', []))


for tab in tabs:
    tab['captured'] = sum(1 for n in nodes(tab['items']) if 'v' in n)
    assert sum(1 for _ in nodes(tab['items'])) == tab['count']

data = {
    'source': {
        'xml': XML.name, 'model': menuset.get('model'), 'date': menuset.get('date'),
        'capture': 'curmenu.body.bin 2026-11-30',
    },
    'stats': stats,
    'tabs': tabs,
}
OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
print(f"wrote {OUT.name}: {OUT.stat().st_size} bytes")
print(f"items={stats['items']} zh={stats['zh']} top={stats['top']} top_zh={stats['top_zh']} captured={stats['captured']}")
for tab in tabs:
    print(f"  {tab['tag']:13} {tab['name']} top={len(tab['items'])} total={tab['count']} captured_top={tab['captured']}")
