'use strict';
// Offline A/B against the frozen v3.3 engine. No UI scripts or file writes.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const A = require('../engine'), scenes = require('../scenes');
const html = fs.readFileSync(require.resolve('../AF-Lab-v3.3.html'), 'utf8');
const source = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const old = vm.runInNewContext(source + '\nAF');
const baseline = (data, opts) => structuredClone(old.run(data, opts));

const box = (look, x = 150) => ({x, y:120, w:60, h:80, score:90, kind:'person', look});
function sequence(ids, times = []) {
  return {width:300, height:240, frames:ids.map((id, i) => {
    const t = times[i] ?? i * 33;
    const boxes = Array.isArray(id) ? id : [box(id)];
    return {seq:i, t, captured:t, boxes, count:boxes.length};
  })};
}
const gap = sequence(['A','A','A',null,'B','A']);
const before = baseline(gap), after = A.run(gap);
assert.deepEqual(before.slice(0, 4), after.slice(0, 4));
assert.deepEqual([before[4].state, before[4].identity], ['TRACK','B']);
assert.deepEqual([after[3].observed.look, after[3].identity], [null,'A']);
assert.deepEqual([after[4].state, after[4].identity, after[4].observed], ['COAST','A',null]);
assert.deepEqual([after[5].state, after[5].identity, after[5].session], ['TRACK','A',1]);
console.log('A A A - B:', before[4].state, before[4].identity, '->', after[4].state, after[4].identity);

// Conflicting IDs cannot combine their confirmation counts. A missing final
// token still carries the last observation into tracking and reacquisition.
const initial = sequence(['A',null,'B','B','B']);
assert.equal(baseline(initial)[2].identity, 'B');
assert.deepEqual(A.run(initial).map(r => r.identity), [null,null,null,null,'B']);
assert.equal(A.run(sequence([0,undefined,null,'0']))[3].state, 'COAST');
const rejoin = sequence(['A','A','A',null,'B','B','B',null,null,null,'B'],
  [0,33,66,99,480,513,546,579,612,645,678]);
assert.equal(baseline(rejoin)[6].identity, 'B');
const re = A.run(rejoin);
assert(re.slice(4, 9).every(r => r.state === 'REACQUIRE'));
assert.deepEqual([re[9].identity, re[9].session, re[10].state], ['A',2,'COAST']);

// The raw-box hold path and weak continuations must respect the same gate.
const choice = sequence([0,0,0,null,[box('0'),box(0,166)]]);
for (const holdOnPred of [false,true]) {
  const row = A.run(choice, {identityGate:true, blocked:3, holdOnPred}).at(-1);
  assert.deepEqual([row.observed.look, row.observed.x], [0,166]);
}
const weak = structuredClone(gap);
weak.frames[4].boxes[0].score = 20;
assert.equal(A.run(weak, {weak:true})[4].state, 'COAST');
const manual = structuredClone(gap);
manual.frames[4].manual = {x:150, y:120};
const swap = A.run(manual);
assert.deepEqual([swap[4].identity, swap[4].session, swap[5].state], ['B',2,'COAST']);

// The last actual tagged capture defines the deadline. Untagged matches,
// refused detections and stale deliveries cannot extend it.
for (const hold of [350,2000]) {
  const end = hold + 900;
  const times = [0];
  while (times.at(-1) + 100 < end) times.push(times.at(-1) + 100);
  times.push(end, end + 1, end + 2);
  const d = sequence(times.map(t => t === 0 ? 0 : t === end || t === end + 2 ? 'B' : null), times);
  d.frames[0].t = 10; // capture still at 0 ms
  d.frames.at(-4).seq = 0;
  d.frames.at(-4).boxes[0].look = 0;
  const tail = A.run(d, {hold,confirm:1}).slice(-3);
  assert.deepEqual(tail.map(r => [r.state,r.identity]), [['COAST',0],['TRACK',null],['TRACK','B']]);
}

// Neither scoring labels nor input order (even 0 vs '0' ties) may affect a run.
const tied = sequence([[box(0),box('0')],[box('B'),box('A')],null,[box('A'),box(0)]]);
for (const data of [choice,tied]) {
  const labels = structuredClone(data), reverse = structuredClone(data);
  for (const f of labels.frames) { f.truth = box('B'); f.distractors = [box(0)]; }
  for (const f of reverse.frames) { f.boxes.reverse(); f.boxes.push({...box('C'),score:100}); }
  const opts = {confirm:1,identityGate:true,blocked:3};
  assert.deepEqual(A.run(labels, opts), A.run(data, opts));
  assert.deepEqual(A.run(reverse, opts), A.run(data, opts));
  const bare = structuredClone(data);
  for (const f of bare.frames) for (const b of f.boxes) delete b.look;
  const off = {...opts,useIdentity:false};
  assert.deepEqual(A.run(data, off), baseline(bare, off));
  assert.deepEqual(A.observations(data.frames[0], false), A.observations(bare.frames[0]));
}
const direct = A.tracker(300,240,{useIdentity:false,confirm:1});
const offRow = direct(choice.frames[0], choice.frames[0].boxes);
assert.deepEqual([offRow.identity,offRow.box.look,offRow.observed.look], [null,null,null]);

// Compare complete per-frame rows, not just aggregate trajectory metrics.
let rows = 0;
for (const opts of [{}, {useIdentity:false, identityGate:true, blocked:3, weak:true}]) {
  for (let i = 0; i < scenes.names.length; i++) {
    const data = scenes.make(i, 30, 538);
    assert.deepEqual(A.run(data, opts), baseline(data, opts), scenes.names[i]);
    rows += data.frames.length;
  }
}
console.log(`PASS ID gaps, confirmation, reacquisition, hold, manual, expiry, off, labels/order, ${rows} untagged rows vs v3.3`);
