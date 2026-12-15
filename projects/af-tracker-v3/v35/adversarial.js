'use strict';
// Offline, deterministic counterexamples. Run --baseline-only before building v35.
// Only --report writes a file. Differences in selector outcomes are data, not assertions.
const assert = require('node:assert/strict');
const L34 = require('../v34/lab');
const baselineOnly = process.argv.includes('--baseline-only');
const report = process.argv.includes('--report');
if (baselineOnly && report) throw Error('Use --report only for the paired comparison');
const L = baselineOnly ? null : require('./lab');
const fps = 60, seconds = 3;
const rates = [[10, 80], [15, 50], [30, 33], [60, 16]]; // publication Hz, fixed latency in ms

// One entry per NEW publication. Names identify scenarios only in the report.
// a = intended person, b = impostor/false detection. Identical class and size.
// The tick patterns test confirmation counts. Occlusion durations use real time.
const cases = {
  'weak-burst': ({ms, b}) => ms >= 500 && ms < 2000 ? [b(29)] : [],
  'alternate-false': ({j, b}) => j % 2 ? [] : [b(91)],
  'empty-only': () => [],
  'empty-after-one': ({j, b}) => j === 1 ? [] : j < 4 ? [b(88)] : [],
  'empty-after-two': ({j, b}) => j === 2 ? [] : j < 4 ? [b(88)] : [],
  'weak-after-one': ({j, b}) => j < 4 ? [b(j === 1 ? 29 : 88)] : [],
  'weak-after-two': ({j, b}) => j < 4 ? [b(j === 2 ? 29 : 88)] : [],
  'mixed-false': ({j, b}) => [b(j % 2 ? 23 : 92)],
  'mixed-true': ({j, a}) => [a(j % 2 ? 23 : 92)],
  'mixed-slots': ({j, a, b}) => j % 3 === 1 ? [a(26), b(96, 4)] : [a(82), b(28, 4)],
  'short-swap': ({ms, a, b}) => ms < 1000 || ms >= 1200 ? [a(87)] : [b(97, 3)],
  'short-blank': ({ms, a}) => ms < 1000 || ms >= 1200 ? [a(87)] : [],
  'long-return': ({ms, a}) => ms < 1000 || ms >= 2000 ? [a(87)] : [],
  'long-swap': ({ms, a, b}) => ms < 1000 ? [a(87)] : ms < 2000 ? [] : [b(87)],
  'long-weak-bait': ({ms, j, hz, a, b}) => ms < 1000 ? [a(87)] : ms < 2000 ? [] :
    j < 2 * hz + 4 ? [b(j === 2 * hz + 2 ? 27 : 87)] : [a(87)],
  'long-weak-true': ({ms, j, hz, a}) => ms >= 1000 && ms < 2000 ? [] : [a(j === 2 * hz + 2 ? 27 : 87)]
};
const twinOf = {'mixed-true': 'mixed-false', 'long-swap': 'long-return', 'long-weak-true': 'long-weak-bait'};

function sequence(name, hz, delay) {
  const frames = [], labels = [];
  for (let j = 0; j < seconds * hz; ++j) {
    const ms = j * 1000 / hz;
    const box = (score, offset = 0) => ({x: 110 + Math.round(ms / 75) + offset,
      y: 90, w: 30, h: 50, cls: 1, score});
    let intended;
    const a = score => (intended = box(score));
    const boxes = cases[name]({ms, j, hz, a, b: box});
    if (j % 2) boxes.reverse(); // The intended slot must not be inferred from order.
    const block = L34.hex(L34.encode(boxes, 320, 180, j + 1, j + 5));
    const label = {tick: j, slot: boxes.indexOf(intended), count: boxes.length};
    for (let i = 0; i < fps / hz; ++i) {
      const frame = frames.length;
      frames.push({frame, t: frame * 1000 / fps + delay, captured: ms, block});
      labels.push(label);
    }
  }
  // Labels never enter prepare(), the 516 B records, run() or the PD adapter.
  const d = L34.prepare({format: 's5-ai204-v1', source: 'B', width: 1280, height: 720,
    viewport: [0, 0, 1280, 720], frames});
  return {d, labels};
}

// Selection metrics count accepted records, never cached reads or predictions.
// NoPoint counts every 60 Hz output without a point. WithTarget means the source
// snapshot contains the intended slot (including a weak detection), not visibility.
// Recovery requires an earlier correct pick, a missing target, then its return.
// Empty fields mean no first lock / no recovery opportunity / no successful recovery.
function score(rows, labels, hz) {
  assert.equal(rows.length, labels.length);
  const m = {frames: rows.length, fresh: 0, right: 0, wrong: 0, weakPicked: 0, stalePicked: 0,
    firstTick: null, wrongFirst: null, firstWrongTick: null, firstWrongSlot: null,
    returnTick: null, recovered: null, recoveryMs: null, noPoint: 0, noPointWithTarget: 0};
  let lost = false;
  for (const [i, r] of rows.entries()) {
    const {tick, slot, count} = labels[i];
    if (!r.v3) { ++m.noPoint; if (slot >= 0) ++m.noPointWithTarget; }
    if (r.fresh) ++m.fresh;
    const newBlock = i === 0 || labels[i - 1].tick !== tick;
    if ((!newBlock || !r.fresh) && r.chosen >= 0) ++m.stalePicked;
    if (!newBlock) continue;
    if (slot < 0 && m.right) lost = true;
    if (lost && slot >= 0 && m.returnTick == null) { m.returnTick = tick; m.recovered = 0; }
    if (r.chosen < 0) continue;
    assert(r.chosen < count);
    const wrong = r.chosen !== slot;
    if (m.firstTick == null) { m.firstTick = tick; m.wrongFirst = Number(wrong); }
    if (r.observed.score < 30) ++m.weakPicked;
    if (wrong) {
      ++m.wrong;
      m.firstWrongTick ??= tick;
      m.firstWrongSlot ??= r.chosen;
    } else {
      ++m.right;
      if (m.recovered === 0) {
        m.recovered = 1;
        m.recoveryMs = Math.round((tick - m.returnTick) * 1000 / hz);
      }
    }
  }
  return m;
}

const results = [];
for (const [hz, delay] of rates) {
  const twins = new Map();
  for (const name of Object.keys(cases)) {
    const {d, labels} = sequence(name, hz, delay);
    const runs = [['v34', L34.run(d)]];
    if (L) runs.push(['v35-sparse', L.run(d, {sparse: true})]);
    for (const [variant, rows] of runs) {
      const m = score(rows, labels, hz);
      results.push({name, hz, delay, variant, ...m});
      // Opposite annotations of exactly the same observation history. Check
      // each implementation separately. Never require v35 to match v34 scores.
      const twin = twinOf[name];
      if (Object.values(twinOf).includes(name)) twins.set(name + variant, {d, rows});
      if (twin) {
        const other = twins.get(twin + variant);
        assert.deepEqual(d.source.frames, other.d.source.frames);
        assert.deepEqual(rows, other.rows);
      }
    }
  }
}

const fields = Object.keys(results[0]);
const csv = [fields, ...results.map(r => fields.map(k => r[k]))].map(row => row.join(',')).join('\n') + '\n';
if (report) require('node:fs').writeFileSync(__dirname + '/adversarial.csv', csv);
// Compact console: each group lists 10/15/30/60 Hz in that order. '-' = N/A.
console.log('10/15/30/60 Hz  wrong picks | wrong first | recovered | no point (frames)');
for (const name of Object.keys(cases)) {
  for (const variant of baselineOnly ? ['v34'] : ['v34', 'v35-sparse']) {
    const group = results.filter(r => r.name === name && r.variant === variant);
    const format = key => group.map(r => r[key] ?? '-').join('/');
    console.log(name.padEnd(17), variant.padEnd(10), ['wrong', 'wrongFirst', 'recovered', 'noPoint'].map(format).join(' | '));
  }
}
console.log(`${results.length} runs, ${results.length * fps * seconds} frames, twin inputs and outputs verified`);
