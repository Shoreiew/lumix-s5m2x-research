'use strict';
// AF Lab v3.3 identity / reliability / blocked-response tests. Offline only.
const assert = require('node:assert/strict');
const A = require('./engine'), S = require('./stability'), I = require('./identity'), Scenes = require('./scenes');

const BASE = {smooth: S, stabilizer: S, weak: true};
const SEEDS = 30;

function wrongFrames(d, rows) {
  let n = 0;
  rows.forEach((r, i) => {
    const f = d.frames[i], p = r.v3, g = f.truth;
    if (!p || !g) return;
    const dd = (f.distractors || []).map(b => Math.hypot(p.x - b.x, p.y - b.y));
    const dg = Math.hypot(p.x - g.x, p.y - g.y);
    if ((f.distractors || []).some((b, k) =>
        Math.abs(p.x - b.x) <= b.w / 2 && Math.abs(p.y - b.y) <= b.h / 2 && dd[k] < dg)) n++;
  });
  return n;
}

function runOne(d, extra) {
  const rows = A.run(d, {...BASE, ...extra});
  const m = A.metrics(d, rows, 'v3'), s = S.stats(rows, d.frames);
  return {rows, p95: m.p95, missing: m.missing, wrong: m.wrong, wrongFrames: wrongFrames(d, rows), peak: s.peak};
}

function average(scene, extra) {
  const acc = {p95: [], missing: [], wrong: [], wrongFrames: [], peak: []};
  for (let seed = 1; seed <= SEEDS; seed++) {
    const r = runOne(I.make(scene, 30, seed), extra);
    acc.p95.push(r.p95); acc.missing.push(r.missing);
    acc.wrong.push(r.wrong); acc.wrongFrames.push(r.wrongFrames); acc.peak.push(r.peak);
  }
  const mean = a => a.reduce((x, y) => x + y, 0) / a.length;
  return {p95: mean(acc.p95), missing: mean(acc.missing), wrong: mean(acc.wrong),
    wrongFrames: mean(acc.wrongFrames), peak: mean(acc.peak), maxP95: Math.max(...acc.p95)};
}

function main() {
  // 1. input / look validation
  const valid = I.make(0, 30, 1);
  assert.doesNotThrow(() => A.validate(valid));
  const obs = A.observations(valid.frames[100]);
  assert(obs.every(b => b.look === 'A' || b.look === 'B'), 'observations must carry look');
  const bad = structuredClone(valid);
  bad.frames[0].boxes[0].look = 'x'.repeat(65);
  assert.throws(() => A.validate(bad), /候选框/);
  bad.frames[0].boxes[0].look = {not: 'a token'};
  assert.throws(() => A.validate(bad), /候选框/);
  bad.frames[0].boxes[0].look = null;
  assert.doesNotThrow(() => A.validate(bad));

  const out = [];
  const record = (name, policy, r) => out.push({name, policy,
    p95: r.p95.toFixed(2), missing: r.missing.toFixed(2), wrong: r.wrong.toFixed(2),
    wrongFrames: r.wrongFrames.toFixed(2), peak: r.peak.toFixed(2), maxP95: r.maxP95.toFixed(2)});

  // 2. identity scenes, 30 seeds each
  for (const scene of [0, 1]) {
    const name = I.names[scene];
    const id = average(scene, {identityGate: true, blocked: 3});
    const id0 = average(scene, {identityGate: true, blocked: 0});
    const unsafe = average(scene, {useIdentity: false, identityGate: false, blocked: 3});
    const plain = average(scene, {useIdentity: false, identityGate: false, blocked: 0});
    record(name, 'identity+blocked3', id);
    record(name, 'identity+blocked0', id0);
    record(name, 'noIdentity+blocked3', unsafe);
    record(name, 'v3.2-like', plain);
    console.log(`${name}: identity+blocked3 p95=${id.p95.toFixed(2)} wrong=${id.wrong.toFixed(2)} wrongFrames=${id.wrongFrames.toFixed(2)}; ` +
      `noIdentity+blocked3 p95=${unsafe.p95.toFixed(2)} wrong=${unsafe.wrong.toFixed(2)} wrongFrames=${unsafe.wrongFrames.toFixed(2)}; ` +
      `v3.2-like p95=${plain.p95.toFixed(2)} wrongFrames=${plain.wrongFrames.toFixed(2)}`);
    assert.equal(id.wrong, 0, `${name}: identity must not lock onto mismatch`);
    assert(id.p95 < 10, `${name}: identity p95=${id.p95}`);
    assert(id.p95 <= id0.p95 + 1e-9 && id0.p95 <= id.p95 + 1e-9, `${name}: hold must not change identity result`);
    assert(unsafe.wrongFrames > id.wrongFrames + 5, `${name}: no-identity hold must be worse`);
    assert(unsafe.p95 > id.p95 + 10, `${name}: no-identity hold p95`);
  }

  // 3. blocked levels 1..5 with identity are all safe (one seed each)
  for (let level = 1; level <= 5; level++) {
    const r = runOne(I.make(0, 30, 1), {identityGate: true, blocked: level});
    assert.equal(r.wrong, 0);
    assert.equal(r.wrongFrames, 0);
    assert(r.p95 < 10);
  }

  // 4. no-look scenes: identityGate + blocked must reduce to v3.2 behaviour
  for (const scene of [0, 1, 2, 3, 4, 5, 6, 8]) {
    const d = Scenes.make(scene, 30, 538);
    const a = runOne(d, {});
    const b = runOne(d, {identityGate: true, blocked: 3});
    assert.equal(b.p95, a.p95, `scene ${scene}: no-look p95 changed`);
    assert.equal(b.wrong, a.wrong);
    assert.equal(b.wrongFrames, a.wrongFrames);
    assert.equal(b.missing, a.missing);
  }

  // 5. sticky identity + lock counter
  const tail = {width: valid.width, height: valid.height, frames: valid.frames.slice(0, 12)};
  const r = runOne(tail, {identityGate: true, blocked: 3});
  assert.equal(r.rows.at(-1).identity, 'A');
  assert(r.rows.at(-1).lockCount > 0, 'lockCount should grow while tracking');

  const csv = 'scene,policy,p95,missing,wrong,wrongFrames,peak,maxP95,seeds\n' +
    out.map(r => [r.name, r.policy, r.p95, r.missing, r.wrong, r.wrongFrames, r.peak, r.maxP95, SEEDS].join(',')).join('\n') + '\n';
  require('node:fs').writeFileSync(__dirname + '/v33-id-results.csv', csv);
  console.log(`PASS ${SEEDS} seeds × 2 identity scenes × 4 policies; look validation, identity gate, blocked 1..5, no-look fallback`);
}

main();
