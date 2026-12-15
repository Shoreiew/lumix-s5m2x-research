'use strict';
// v3.3 experiment: Sony/Nikon-inspired policies on top of the v3.2 tracker.
// The v3.2 baseline options are unchanged; every new option is opt-in.
const assert = require('node:assert/strict');
const A = require('./engine'), S = require('./stability'), C = require('./camera'), D = require('./scenes');

const BASE = {smooth: S, stabilizer: S, weak: true, camera: C};
const POLICIES = {
  v32: {},
  hold2: {switchHold: 2, switchMargin: 0.06},
  hold4: {switchHold: 4, switchMargin: 0.10},
  pred2: {switchHold: 2, switchMargin: 0.06, holdOnPred: true},
  pred4: {switchHold: 4, switchMargin: 0.10, holdOnPred: true},
  robust: {robustVel: true},
  blocked1: {blocked: 1},
  blocked3: {blocked: 3},
  blocked5: {blocked: 5},
  combo: {switchHold: 2, switchMargin: 0.06, robustVel: true}
};

function makeHard(kind, fps = 30, seed = 1, opts = {}) {
  const bKind = kind === 'cross_diff' || kind === 'occl_diff' ? 'animal' : 'person';
  let s = seed >>> 0;
  const rand = () => ((s = (Math.imul(1664525, s) + 1013904223) >>> 0) / 4294967296);
  const frames = [], width = 1280, height = 720, n = fps * 6;
  const map = Array.from({length: 779}, (_, j) => j % 41 < 2 || j % 41 > 38 || j < 41 || j >= 738 ? '0' : '1').join('');
  const box = (x, y, w, h) => ({x, y, w, h});
  for (let i = 0; i < n; i++) {
    const t = 1000 * i / fps;
    let a, b = null, visible = true, distractors = [];
    if (kind === 'cross_equal' || kind === 'cross_diff') {
      const u = t / 6000;
      a = box(120 + 1040 * u, 360 + Math.sin(u * 6) * 20, 120, 214);
      b = box(1160 - 1040 * u, 360 + Math.sin(u * 6) * 20, 120, 214);
      if (t < 600) b = null;                 // lock A first, then B appears and crosses
      distractors = b ? [b] : [];
    } else if (kind === 'occl_distractor' || kind === 'occl_diff') {
      const u = t / 6000;
      a = box(300 + 600 * u, 360, 120, 214);
      if (t >= 2000 && t < 2800) {
        visible = false;
        b = box(300 + 600 * (2400 / 6000), 360, 120, 214);
      } else if (t >= 2800 && t < 3600) {
        b = box(300 + 600 * (2400 / 6000) + (t - 2800) * 0.25, 360, 120, 214);
      }
      if (b) distractors = [b];
    } else if (kind === 'fast_stop') {
      const x = t < 1000 ? 100 + 800 * t / 1000
        : t < 3000 ? 900
        : t < 4000 ? 900 - 800 * (t - 3000) / 1000
        : 100;
      a = box(x, 360, 120, 214);
    } else if (kind === 'pan_bg') {
      // subject drifts in image while background pans; image position is truth
      a = box(640 + 180 * Math.sin(2 * Math.PI * t / 3000), 360, 120, 214);
    }
    const noise = 4;
    const detect = (src, score, cls = 'person') => ({
      x: Math.round(src.x + (rand() - .5) * 2 * noise),
      y: Math.round(src.y + (rand() - .5) * 2 * noise),
      w: Math.round(src.w * (.98 + .04 * rand())),
      h: Math.round(src.h * (.98 + .04 * rand())),
      score: Math.round(score), kind: cls
    });
    const boxes = [];
    if (visible) boxes.push(detect(a, 80 + rand() * 12, 'person'));
    if (b) boxes.push(detect(b, 85 + rand() * 8, bKind));
    if (rand() < .5) boxes.reverse();
    const pd = {frame: i, gate: 0, supported: true, pas: [1, 1, 39, 17], map};
    const truth = {...a, visible};
    frames.push({t, frame: i, seq: i, captured: t, count: boxes.length, boxes, pd,
      video: true, truth, distractors});
  }
  return {width, height, frames};
}

const datasets = [];
for (const scene of [0, 1, 2, 3, 4, 5, 6, 8]) {
  for (let seed = 2001; seed <= 2030; seed++) {
    const d = scene === 3 ? D.make(scene, 30, seed) : C.prepare(C.demo(30, scene, seed));
    datasets.push({name: D.names[scene], kind: 'std', data: d});
  }
}
for (const kind of ['cross_equal', 'cross_diff', 'occl_distractor', 'occl_diff', 'fast_stop', 'pan_bg']) {
  for (let seed = 1; seed <= 30; seed++) datasets.push({name: kind, kind: 'hard', data: makeHard(kind, 30, seed)});
}

function runOne(d, extra) {
  const opts = {...BASE, ...extra};
  const rows = A.run(d, opts);
  const m = A.metrics(d, rows, 'v3');
  const s = S.stats(rows, d.frames);
  let wrongFrames = 0;
  if (d.frames.some(f => f.distractors?.length)) {
    rows.forEach((r, i) => {
      const f = d.frames[i], g = f.truth, p = r.v3;
      if (!p || !g) return;
      const dd = f.distractors?.map(b => Math.hypot(p.x - b.x, p.y - b.y));
      const dg = Math.hypot(p.x - g.x, p.y - g.y);
      if (f.distractors?.length && dd.some((v, k) =>
          Math.abs(p.x - f.distractors[k].x) <= f.distractors[k].w / 2 &&
          Math.abs(p.y - f.distractors[k].y) <= f.distractors[k].h / 2 &&
          v < dg)) wrongFrames++;
    });
  }
  return {p95: m.p95, missing: m.missing, ms: m.ms, wrong: m.wrong, wrongFrames,
    peak: s.peak, first: s.first};
}

const rowsOut = [];
for (const [pname, extra] of Object.entries(POLICIES)) {
  for (const ds of datasets) {
    const r = runOne(ds.data, extra);
    rowsOut.push({name: ds.name, policy: pname, ...r});
  }
}

function agg(filter) {
  const list = rowsOut.filter(filter);
  const avg = k => {
    const v = list.map(x => x[k]).filter(x => Number.isFinite(x));
    return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
  };
  return {n: list.length, p95: avg('p95'), missing: avg('missing'), ms: avg('ms'),
    wrong: avg('wrong'), wrongFrames: avg('wrongFrames'), peak: avg('peak'), first: avg('first')};
}

const names = [...new Set(datasets.map(d => d.name))];
for (const pname of Object.keys(POLICIES)) {
  console.log('==', pname);
  for (const n of names) {
    const a = agg(r => r.name === n && r.policy === pname);
    console.log(`  ${n.padEnd(18)} p95=${a.p95.toFixed(2)} miss=${a.missing.toFixed(2)} ` +
      `peak=${a.peak.toFixed(2)} wrongFrames=${a.wrongFrames.toFixed(2)} ms=${a.ms == null ? '-' : a.ms.toFixed(1)}`);
  }
  const hard = agg(r => r.policy === pname && datasets.find(d => d.name === r.name)?.kind === 'hard');
  const std = agg(r => r.policy === pname && datasets.find(d => d.name === r.name)?.kind === 'std');
  console.log(`  STD  p95=${std.p95.toFixed(2)} miss=${std.missing.toFixed(2)} peak=${std.peak.toFixed(2)} wrongFrames=${std.wrongFrames.toFixed(2)}`);
  console.log(`  HARD p95=${hard.p95.toFixed(2)} miss=${hard.missing.toFixed(2)} peak=${hard.peak.toFixed(2)} wrongFrames=${hard.wrongFrames.toFixed(2)}`);
}
require('node:fs').writeFileSync(__dirname + '/v33-results.csv',
  'scene,kind,policy,p95,missing,ms,wrong,wrongFrames,peak,first\n' +
  rowsOut.map(r => [r.name, datasets.find(d => d.name === r.name).kind, r.policy,
    r.p95?.toFixed(2), r.missing?.toFixed(2), r.ms == null ? '' : r.ms.toFixed(1),
    r.wrong?.toFixed(2), r.wrongFrames?.toFixed(2), r.peak?.toFixed(2), r.first?.toFixed(2)].join(',')).join('\n') + '\n');
