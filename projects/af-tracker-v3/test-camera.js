'use strict';
const assert=require('node:assert/strict'),a=require('./engine'),c=require('./camera');
const run=raw=>a.run(c.prepare(raw),{camera:c});
const buf=Buffer.alloc(516);
buf.writeUInt32LE(0xffffffff);buf.writeUInt32LE(12,4);buf.writeUInt16LE(320,8);buf.writeUInt16LE(240,10);
buf.writeUInt16LE(1,492);buf.writeUInt32LE(2,496);buf[12]=5;buf[22]=85;
[10,20,110,180].forEach((v,j)=>buf.writeUInt16LE(v,14+j*2));
assert.deepEqual(c.decode(buf).boxes,[{x:60,y:100,w:100,h:160,score:85,kind:'M2/C5'}]);
assert.equal(c.decode(buf,'A').boxes.length,0);
const raw=c.fromBinary(buf,30);raw.width=1280;raw.height=720;raw.viewport=[100,30,640,480];
assert.equal(c.prepare(raw).frames[0].boxes[0].x,220);
const second=Buffer.from(buf);second.writeUInt32LE(0);second.writeUInt32LE(13,4);
const roll=c.prepare(c.fromBinary(Buffer.concat([buf,second,buf,second]),30));
assert.deepEqual(roll.frames.map(f=>f.count),[1,1,0,0]);
buf.writeUInt16LE(0,492);assert.equal(c.decode(buf).boxes.length,0);
buf.writeUInt16LE(41,492);assert.throws(()=>c.decode(buf),/count/);
assert.throws(()=>c.fromBinary(buf.subarray(0,515),30));
const d=c.demo();const results=run(d);
assert.equal(results[36].part,'眼位');assert.equal(results[45].part,'人脸');assert.equal(results[132].part,'主体');
assert(results.some(r=>r.part.includes('归属不明')));
d.frames[36].parts.frameId++;assert.equal(run(d)[36].part,'主体');
d.frames[37].parts.seq++;assert.equal(run(d)[37].part,'主体');
const changed=Buffer.from(d.frames[40].block,'hex');changed.writeUInt32LE(4,496);d.frames[40].block=changed.toString('hex');
assert.equal(run(d)[40].state,'REACQUIRE');
const prefer=c.demo();prefer.frames.length=3;
for(const f of prefer.frames){f.selection.col=11;f.selection.row=2;}
assert(run(prefer)[2].v3.x>900);assert(a.run(c.prepare(prefer))[2].v3.x<400);
for(const f of prefer.frames)f.selection.frameId++;
assert(run(prefer)[2].v3.x<400);
for(const hz of [24,30,60,120])for(const scene of [0,1,2,4,5]){
  const sample=c.demo(hz,scene),res=run(sample);
  for(const f of sample.frames){delete f.truth;delete f.distractors;}
  run(sample).forEach((r,i)=>{assert.deepEqual(r,res[i]);if(r.state!=='TRACK')assert.equal(r.focus,r.v3);});
  if(hz===30)console.log(scene,res.reduce((o,v)=>(o[v.part]=(o[v.part]||0)+1,o),{}));
}
console.log('PASS 20 AI sequences, binary, viewport, count, wrap, stale, selection, eye, fallback, reset');
