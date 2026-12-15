// Render the five character SVGs from the web menu into device PNG assets.
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core CHROME=/path/to/chrome \
//     node work/lumix-core/device/tools/render_cast.js
const fs = require('fs');
const path = require('path');
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');

const HERE = __dirname;
const DEVICE = path.resolve(HERE, '..');
const TEMPLATE = path.resolve(DEVICE, '..', 'menu', 'template.html');
const OUT = path.join(DEVICE, 'assets', 'cast');
const SIZES = { sponge: 50, patrick: 40, squid: 46, krabs: 40, gary: 32 };

(async () => {
  const html = fs.readFileSync(TEMPLATE, 'utf8');
  const svgs = {};
  for (const m of html.matchAll(/<svg class="(\w+)"[^>]*>[\s\S]*?<\/svg>/g)) svgs[m[1]] = m[0];
  for (const name of Object.keys(SIZES)) if (!svgs[name]) throw new Error('missing svg ' + name);
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch({ executablePath: process.env.CHROME, headless: true });
  const page = await browser.newPage({ viewport: { width: 800, height: 400 }, deviceScaleFactor: 1 });
  await page.setContent('<style>body{margin:0;background:transparent}.item{display:inline-block;margin:4px;vertical-align:bottom}svg{display:block}</style>' +
    Object.keys(SIZES).map(name => `<div class="item" id="${name}">${svgs[name].replace('<svg ', `<svg style="height:${SIZES[name]}px;width:auto" `)}</div>`).join(''));
  for (const [name, h] of Object.entries(SIZES)) {
    const file = path.join(OUT, name + '.png');
    await page.locator('#' + name + ' svg').screenshot({ path: file, omitBackground: true });
    const box = await page.locator('#' + name + ' svg').boundingBox();
    console.log(`${name}: ${Math.round(box.width)}x${Math.round(box.height)} -> ${path.relative(DEVICE, file)}`);
  }
  await browser.close();
})();
