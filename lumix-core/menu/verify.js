// Browser check for the offline menu. Usage from the project root:
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core CHROME=/path/to/chrome-headless-shell \
//     node work/lumix-core/menu/verify.js
const fs = require('fs');
const path = require('path');
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const root = __dirname;
const shots = path.join(root, 'shots');
fs.mkdirSync(shots, { recursive: true });
const url = 'file://' + path.join(root, 'Lumix-Core.html');
let failures = 0;
const show = (ok, text, detail) => {
  if (!ok) failures++;
  console.log((ok ? 'PASS ' : 'FAIL ') + text + (ok || detail === undefined ? '' : ' -> ' + detail));
};

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true });
  const page = await browser.newPage({ viewport: { width: 960, height: 640 }, deviceScaleFactor: 2 });
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  await page.goto(url);
  await page.waitForFunction(() => document.querySelector('#stage').dataset.ready === '1');

  const px = (x, y) => page.evaluate(([x, y]) => Array.from(document.querySelector('#view').getContext('2d').getImageData(x * 2, y * 2, 1, 1).data.slice(0, 3)), [x, y]);
  // Same crop as the menu draws, without any overlay: the reference for "plugin off".
  const ref = (x, y) => page.evaluate(([x, y]) => {
    const c = document.createElement('canvas');
    c.width = 1920; c.height = 1080;
    const g = c.getContext('2d');
    g.setTransform(2, 0, 0, 2, 0, 0);
    g.drawImage(img, 0, 66, 1280, 720, 0, 0, 960, 540);
    return Array.from(g.getImageData(x * 2, y * 2, 1, 1).data.slice(0, 3));
  }, [x, y]);
  const state = () => page.evaluate(() => ({
    selected: document.querySelector('.row.sel .label').textContent,
    selectedValue: (document.querySelector('.row.sel .val') || {}).textContent || null,
    current: (document.querySelector('.row.sel .cur') || {}).textContent || null,
    swatches: document.querySelectorAll('.row.sel .swatch i').length,
    title: document.querySelector('#d-title').textContent,
    desc: document.querySelector('#d-desc').textContent,
    src: document.querySelector('#d-src').textContent,
    chip: document.querySelector('#chip').textContent,
    note: document.querySelector('#note').textContent,
    noteShown: document.querySelector('#note').classList.contains('show'),
    fullscreen: document.querySelector('#stage').classList.contains('fs'),
    theme: document.querySelector('#stage').dataset.theme,
    accent: document.querySelector('#stage').dataset.accent,
    count: document.querySelector('#count').textContent,
    scrollTop: document.querySelector('#list').scrollTop,
    rows: document.querySelectorAll('.row').length,
    header: (document.querySelector('#lh-title').textContent || '') + (document.querySelector('#lh-count').textContent ? ' · ' + document.querySelector('#lh-count').textContent : ''),
    back: !!document.querySelector('.row.back'),
    tiles: [1, 2, 3].map(i => document.querySelector('#s' + i + '-k').textContent + '=' + document.querySelector('#s' + i + '-v').textContent).join(' | '),
    tab: document.querySelector('.tab.on span').textContent
  }));
  const shot = name => page.screenshot({ path: path.join(shots, name + '.png') });
  const key = async k => { await page.keyboard.press(k); };
  const focusRow = async label => {
    for (let i = 0; i < 40 && (await state()).selected !== label; i++) await key('ArrowDown');
    return (await state()).selected === label;
  };
  const tab = i => page.click('.tab[data-tab="' + i + '"]');
  const clickRow = async label => {
    const index = await page.evaluate(l => [...document.querySelectorAll('.row .label')].findIndex(e => e.textContent === l), label);
    if (index < 0) throw new Error('row not found: ' + label);
    await page.locator('.row').nth(index).click();
  };

  // ---- Native functions: structure, values, sub-pages
  let s = await state();
  show(await page.evaluate(() => document.querySelector('#stage').getBoundingClientRect().width === 960), 'stage renders at native 960x640');
  show(s.tab === '拍摄菜单' && s.selected === '照片格调' && s.rows === 25, 'menu opens on the native shooting menu with 25 top-level functions', [s.tab, s.selected, s.rows].join(' | '));
  show(s.selectedValue === '标准', 'first function shows the value captured from the camera', String(s.selectedValue));
  show(s.tiles === '原厂条目=610 项 | 已接入=0 | 采集值=46 项', 'status tiles count native items, none connected, captured values', s.tiles);
  show(s.count === '已启用 2 / 2 项插件 · 原厂 1140 项未接入', 'footer states that all 1140 native items are not connected', s.count);
  show(await page.evaluate(() => document.querySelectorAll('.tab').length === 7 && document.querySelectorAll('.rail-label').length === 2), 'rail shows 4 native and 3 extension categories');
  await shot('01-native-home');

  await key('Enter');
  s = await state();
  show(s.back && s.rows === 40 && s.header === '照片格调 · 39 项', 'SET opens the 39 options of the photo style', [s.rows, s.header].join(' | '));
  show(s.selected === '标准' && s.current === '当前', 'sub-page opens on the option that was current on the camera', [s.selected, s.current].join(' | '));
  show(s.desc.includes('setsetting photostyle=standard'), 'option shows its real control command', s.desc);
  const gridBefore = await px(320, 200);
  await key('Enter');
  s = await state();
  show(s.note === '原厂功能未接入，无法修改' && (await px(320, 200)).join() === gridBefore.join(), 'choosing a native option is refused and leaves the preview untouched', s.note);
  await shot('02-native-options');
  await key('Escape');
  s = await state();
  show(!s.back && s.rows === 25 && s.selected === '照片格调' && s.title === '拍摄菜单 · 照片格调', 'MENU returns to the function list with focus restored', [s.rows, s.selected, s.title].join(' | '));

  show(await focusRow('录制质量'), 'arrow keys reach the recording quality function');
  s = await state();
  show(s.selectedValue.startsWith('MP4 3840x2560,29.97p'), 'recording quality shows its captured format', [s.selected, s.selectedValue].join(' | '));
  await key('ArrowRight');
  s = await state();
  show(s.header === '录制质量 · 191 项' && s.rows === 192 && s.selectedValue === null && s.current === '当前', 'right arrow opens all 191 recording formats on the captured one', [s.header, s.rows, s.selected].join(' | '));
  const lastFormat = await page.evaluate(() => { const o = NATIVE.tabs[0].items.find(i => i.i === 'v_quality').k.slice(-1)[0]; return o.n || o.e; });
  await key('ArrowUp');
  await key('ArrowUp');
  s = await state();
  show(s.selected === lastFormat && s.scrollTop > 0, 'long sub-page wraps to the last format and scrolls to it', [s.selected, lastFormat, s.scrollTop].join(' | '));
  await shot('03-native-formats');
  await key('Escape');

  show(await focusRow('AF设置'), 'arrow keys reach the AF settings function');
  s = await state();
  show(s.desc.includes('原厂子页面'), 'AF settings is a native sub-page', [s.selected, s.desc].join(' | '));
  await key('Enter');
  await key('Enter');
  s = await state();
  show(s.header === 'AF 模式 · 8 项' && s.current === '当前', 'sub-pages nest: AF settings > AF mode > 8 options', [s.header, s.selected].join(' | '));
  await shot('04-native-af');
  await key('Escape');
  await key('Escape');
  s = await state();
  show(!s.back && s.selected === 'AF设置' && s.rows === 25, 'two MENU presses return to the function list', [s.selected, s.rows].join(' | '));

  await tab(2);
  s = await state();
  const en = await page.evaluate(() => ({shown: document.querySelectorAll('.row .lang').length, expected: NATIVE.tabs[2].items.filter(i => !i.n).length}));
  show(s.tab === '顶部栏' && s.selected === '光圈/快门速度' && en.shown === en.expected && en.shown > 0,
    'top bar lists 17 functions and marks every one without a Chinese name', [s.tab, s.selected, en.shown, en.expected].join(' | '));
  await shot('05-native-top');
  await tab(3);
  s = await state();
  show(s.tab === '触控标签' && s.rows === 6 && s.tiles === '原厂条目=11 项 | 已接入=0 | 采集值=2 项', 'touch tab merges both native touch sections', [s.rows, s.tiles].join(' | '));
  await tab(0);
  await key('ArrowUp');
  s = await state();
  show(s.selected === '自拍模式' && s.scrollTop > 0, 'up arrow wraps to the last native function and scrolls the list to it', [s.selected, s.scrollTop].join(' | '));

  // ---- Extensions: plugins and host settings
  await tab(4);
  s = await state();
  show(s.tab === '监看辅助' && s.selected === '三分构图线' && s.tiles === '录制状态=待机 | 启用插件=2 / 2 | 叠加指令=4 条', 'extension tab shows plugin status', [s.tab, s.selected, s.tiles].join(' | '));
  const gridOn = await px(320, 200), gridBase = await ref(320, 200);
  show(gridOn.join() !== gridBase.join(), 'thirds line is drawn on the photo', 'on=' + gridOn + ' photo=' + gridBase);
  await key('ArrowRight');
  show((await px(320, 200)).join() === gridBase.join() && (await state()).tiles.includes('启用插件=1 / 2'), 'right arrow turns thirds off and removes the line', (await state()).tiles);
  await key('ArrowLeft');
  show((await px(320, 200)).join() === gridOn.join(), 'left arrow turns thirds back on');
  await key('ArrowDown');
  const cornerBase = await ref(1, 1);
  await key('ArrowRight');
  show((await px(1, 1)).join() === cornerBase.join(), 'right arrow turns the recording border off');
  await key('ArrowLeft');
  show((await px(1, 1)).join() === cornerBase.join(), 'enabled border stays hidden while the camera is idle');
  await key('ArrowDown');
  await key('Enter');
  show((await state()).note === '规划中，尚未实现' && (await state()).noteShown, 'planned item reports that it is not implemented');
  await shot('06-planned');
  await tab(5);
  show((await state()).title === '取景预览 · 录制状态模拟' && !(await state()).noteShown, 'switching category clears the stale note', (await state()).title);
  await key('ArrowRight');
  s = await state();
  const corner = await px(1, 1);
  show(s.chip === '录制中' && corner.join() === '255,57,69', 'recording state draws the red border', 'chip=' + s.chip + ' corner=' + corner);
  show(s.tiles === '录制状态=录制中 | 启用插件=2 / 2 | 叠加指令=8 条', 'status tiles follow the recording state', s.tiles);
  await shot('07-recording');
  await key('ArrowDown');
  await key('Enter');
  show((await state()).fullscreen, 'fullscreen preview hides the menu');
  await shot('08-fullscreen');
  await key('Escape');
  show(!(await state()).fullscreen && (await state()).selected === '全屏预览', 'menu key returns from fullscreen');

  // ---- Themes: every theme file is listed, selectable, readable and fits every description
  await tab(6);
  s = await state();
  show(s.tab === '外观' && s.selected === '主题' && s.selectedValue === '深色', 'appearance tab opens on the theme row with the current theme', [s.tab, s.selected, s.selectedValue].join(' | '));
  await key('Enter');
  const themes = await page.evaluate(() => THEMES.map(t => ({id: t.id, name: t.name, swatch: t.swatch.length})));
  s = await state();
  show(s.back && s.rows === themes.length + 1 && s.header === '主题 · ' + themes.length + ' 项' && s.selected === '深色' && s.current === '当前',
    'theme picker lists every theme file and opens on the current one', [s.rows, s.header, s.selected, s.current].join(' | '));
  show(themes.length >= 5 && themes.some(t => t.id === 'cartoon') && themes.every(t => t.swatch >= 3), 'several themes are available, each with a colour preview', themes.map(t => t.id).join(','));
  await clickRow('卡通');
  s = await state();
  show(s.theme === 'cartoon' && s.current === '当前' && s.swatches === 4, 'picking the cartoon theme applies it and marks it current', [s.theme, s.current, s.swatches].join(' | '));
  await shot('09-theme-picker-cartoon');

  const audit = await page.evaluate(() => {
    const stage = document.querySelector('#stage');
    const fire = key => window.dispatchEvent(new KeyboardEvent('keydown', {key: key, bubbles: true, cancelable: true}));
    const info = document.querySelector('.info-main');
    const tabs = document.querySelectorAll('.tab');
    const parse = color => {
      let m = color.match(/^#([0-9a-f]{6})$/i);
      if (m) return [0, 2, 4].map(i => parseInt(m[1].slice(i, i + 2), 16)).concat([1]);
      m = color.match(/^rgba?\(([^)]+)\)$/);
      if (!m) throw new Error('unsupported colour: ' + color);
      const p = m[1].split(',').map(Number);
      return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
    };
    const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
    const over = (fg, bg) => [0, 1, 2].map(i => fg[i] * fg[3] + bg[i] * (1 - fg[3]));
    const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
    const contrast = () => {
      const cs = getComputedStyle(stage), v = name => cs.getPropertyValue(name).trim();
      const bg = parse(v('--bg')), panel = parse(v('--panel')), panel2 = parse(v('--panel2'));
      const text = parse(v('--text')), muted = parse(v('--muted')), faint = parse(v('--faint')), accent = parse(v('--accent')), ink = parse(v('--ink'));
      const selected = over(parse(v('--focus')), panel);
      return [['text/bg', text, bg, 4.5], ['text/panel', text, panel, 4.5], ['text/panel2', text, panel2, 4.5], ['muted/panel', muted, panel, 4.5],
        ['muted/panel2', muted, panel2, 4.5], ['faint/panel', faint, panel, 3], ['ink/accent', ink, accent, 4.5], ['text/selected', text, selected, 4.5]]
        .map(([name, a, b, min]) => ({name: name, value: Math.round(ratio(a, b) * 100) / 100, min: min}));
    };
    let nodes = 0, pages = 0;
    const count = items => items.forEach(item => { nodes++; if (item.k) { pages++; count(item.k); } });
    NATIVE.tabs.forEach(t => count(t.items));
    // Native items, one "back" row per native sub-page, the extension rows, and the theme picker rows.
    const expected = nodes + pages + EXT_TABS.reduce((sum, t) => sum + t.items.length, 0) + THEMES.length + 1;
    const names = [...document.querySelectorAll('.row .label')].slice(1).map(e => e.textContent);
    const out = [];
    for (const name of names) {
      [...document.querySelectorAll('.row')].find(r => r.querySelector('.label').textContent === name).click();
      const id = stage.dataset.theme;
      const pairs = contrast();
      const accents = ['orange', 'blue', 'green'].map(a => { stage.dataset.accent = a; const p = contrast().find(x => x.name === 'ink/accent'); p.name = 'ink/' + a; return p; });
      delete stage.dataset.accent;
      const bad = [];
      let visited = 0;
      const measure = where => {
        visited++;
        if (info.scrollHeight > info.clientHeight + 1) bad.push(where + ' | ' + document.querySelector('#d-title').textContent + ' | ' + info.scrollHeight + '>' + info.clientHeight);
      };
      const walk = where => {
        const n = document.querySelectorAll('.row').length;
        for (let i = 0; i < n; i++) {
          fire('ArrowDown');
          measure(where);
          if (document.querySelector('.row.sel .chev')) { fire('Enter'); walk(where + ' > ' + document.querySelector('#lh-title').textContent); fire('Escape'); }
        }
      };
      for (let t = 0; t < tabs.length; t++) { tabs[t].click(); walk(tabs[t].textContent); }
      out.push({id: id, visited: visited, bad: bad, pairs: pairs.concat(accents), font: getComputedStyle(stage).fontFamily.split(',')[0]});
      tabs[6].click();
      fire('Enter');
    }
    return {expected: expected, nodes: nodes, themes: out};
  });
  const clipped = audit.themes.filter(t => t.bad.length || t.visited !== audit.expected);
  show(clipped.length === 0 && audit.nodes === 1140, 'every theme shows all 1140 native items and every description without clipping',
    clipped.map(t => t.id + ' visited=' + t.visited + ' ' + t.bad.slice(0, 2).join('/')).join(' ;; ') || audit.themes.map(t => t.visited).join(','));
  const dim = audit.themes.flatMap(t => t.pairs.filter(p => p.value < p.min).map(p => t.id + ' ' + p.name + ' ' + p.value + '<' + p.min));
  show(dim.length === 0, 'every theme keeps text readable, including the three accent overrides', dim.join(' ;; ') ||
    'lowest ' + Math.min(...audit.themes.flatMap(t => t.pairs.map(p => p.value))));
  const hiddenDark = await page.evaluate(() => getComputedStyle(document.querySelector('.cast')).display === 'none');
  show(hiddenDark, 'characters are hidden outside the SpongeBob theme');
  const LAYOUT = {
    dark: '#rail,#listwrap,#preview', light: '#rail,#listwrap,#preview', cartoon: '#rail,#preview,#listwrap',
    spongebob: '#listwrap,#preview,#rail', film: '#preview,#listwrap,#rail',
    neon: '#rail,#listwrap,#preview', mint: '#rail,#listwrap,#preview', mono: '#rail,#listwrap,#preview'
  };
  const seenLayouts = new Set();
  for (const t of themes) {
    await clickRow(t.name);
    const order = await page.evaluate(() => ['#rail', '#listwrap', '#preview']
      .map(s => [s, document.querySelector(s).getBoundingClientRect().left])
      .sort((a, b) => a[1] - b[1]).map(x => x[0]).join(','));
    seenLayouts.add(order);
    show(order === LAYOUT[t.id], t.name + ' uses its own panel layout', order + ' expected ' + LAYOUT[t.id]);
    if (t.id === 'spongebob') {
      const cast = await page.evaluate(() => { const c = document.querySelector('.cast'); return [getComputedStyle(c).display, c.querySelectorAll('svg').length]; });
      show(cast[0] === 'flex' && cast[1] === 5, 'SpongeBob theme shows its five characters in the header', cast.join(' | '));
    }
    await key('Escape');
    await tab(0);
    await shot('theme-' + t.id);
    await tab(6);
    await key('Enter');
  }
  show(seenLayouts.size >= 3, 'themes offer several different panel layouts', seenLayouts.size + ' layouts');
  await clickRow('深色');
  await key('Escape');
  await key('ArrowDown');
  const accents = [];
  for (let i = 0; i < 4; i++) { await key('ArrowRight'); accents.push(await page.evaluate(() => document.querySelector('#stage').dataset.accent || 'theme')); }
  show(accents.join() === 'orange,blue,green,theme', 'accent cycles through orange, blue, green and back to the theme colour', accents.join());

  await tab(4);
  await page.click('.row.plan');
  s = await state();
  show(s.selected === '波形图' && s.noteShown && s.note === '规划中，尚未实现', 'clicking a planned row only shows its status', [s.selected, s.note, s.noteShown].join(' | '));
  const bounds = await page.evaluate(() => {
    const box = document.querySelector('#stage').getBoundingClientRect();
    const inside = el => { const r = el.getBoundingClientRect(); return r.left >= box.left - 0.5 && r.right <= box.right + 0.5 && r.top >= box.top - 0.5 && r.bottom <= box.bottom + 0.5; };
    return ['header', '#rail', '#listwrap', '#preview', 'footer'].every(sel => inside(document.querySelector(sel)));
  });
  show(bounds, 'all panels stay inside the screen');
  const oneLine = await page.evaluate(() => [...document.querySelectorAll('.tab span')].every(el => el.getClientRects().length === 1));
  show(oneLine, 'all category names stay on one line in every theme');
  show(errors.length === 0, 'no page errors' + (errors.length ? ': ' + errors.join(' | ') : ''));

  const resize = async (w, h) => {
    await page.setViewportSize({ width: w, height: h });
    // The resize event is dispatched after the viewport changes, so wait for the laid-out stage.
    await page.waitForFunction(([w, h]) => {
      const r = document.querySelector('#stage').getBoundingClientRect();
      return innerWidth === w && innerHeight === h && Math.abs(r.width - 960 * Math.min(w / 960, h / 640)) < 0.01;
    }, [w, h]).catch(() => {});
    return page.evaluate(() => { const r = document.querySelector('#stage').getBoundingClientRect(); return [r.width, r.height, r.left, r.top].map(v => Math.round(v)); });
  };
  const near = (got, want) => got.every((v, i) => Math.abs(v - want[i]) <= 1);
  const large = await resize(1280, 800);
  show(near(large, [1200, 800, 40, 0]), 'stage fills a wider window at 1.25x and stays centered', large.join());
  const small = await resize(720, 480);
  show(near(small, [720, 480, 0, 0]), 'stage shrinks to 0.75x in a smaller window', small.join());
  const tall = await resize(800, 900);
  show(near(tall, [800, 533, 0, 183]), 'stage keeps its aspect ratio in a tall window', tall.join());
  await resize(960, 640);
  await browser.close();
  console.log(failures ? failures + ' check(s) failed' : 'ALL CHECKS PASSED');
  process.exit(failures ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
