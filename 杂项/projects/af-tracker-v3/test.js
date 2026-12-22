'use strict';
const assert=require('node:assert/strict'),a=require('./engine'),s=require('./scenes');
const b={x:190,y:150,w:120,h:144,score:90},p={x:160,y:120};
assert.deepEqual(a.b2(p,b,true),{x:178,y:133});
assert.deepEqual(a.b2(p,b,false),{x:178,y:136});
assert.deepEqual(a.b2(p,{...b,score:5}),p);
assert.deepEqual(a.b2(p,b,true,{col:0,row:0,w:24,h:48}),{x:173,y:133});
assert.equal(a.center(0,2,41),0);assert.equal(a.center(39,2,41),40);
for(const n of [19,41])for(let x=0;x<n;x++)for(let w=1;w<=n-x;w++){
  const middle=a.center(x,w,n);assert(middle>=x&&middle<x+w);
}
let total=0;
for(const hz of [24,30,60,120])for(let i=0;i<s.names.length;i++){
  const d=s.make(i,hz),r=a.run(d);
  const noTruth=structuredClone(d);
  for(const f of noTruth.frames){delete f.truth;delete f.distractors;f.boxes=[...f.boxes].reverse();f.boxes.push({...b,score:100});}
  a.run(noTruth).forEach((v,j)=>assert.deepEqual(v,r[j],`${hz} Hz scene ${i}, frame ${j}`));
  for(const v of r){
    if(v.pd.rect) assert(v.pd.idx>=0&&v.pd.idx<779&&v.state==='TRACK');
    if(v.state==='COAST')assert(v.age<=350);
    if(v.state==='REACQUIRE')assert(!v.box);
    if(v.v3)assert(v.v3.x>=0&&v.v3.x<=d.width&&v.v3.y>=0&&v.v3.y<=d.height);
  }
  if(i===0)assert.equal(a.metrics(d,r,'v3').wrong,0);
  if(i===1||i===2){assert(r.some(v=>v.state==='COAST'));assert.equal(a.metrics(d,r,'v3').recovered,1);}
  if(i===2)assert(!r[hz*3].v3);
  if(i===4){assert(!r[Math.floor(hz*2.15)].v3);assert(r.some(v=>v.reason.includes('超龄')));}
  if(i===5){assert.equal(r[hz*3].reason,'手动选点');assert(r.at(-1).v3.x>650);}
  if(i===7)assert.deepEqual([1,2,3,4,5].map(k=>r[hz*k].pd.code),[2,3,null,4,0]);
  total+=r.length;
}
const d=s.make(0);d.frames[10].seq=3;assert.equal(a.run(d)[10].state,'COAST');
d.frames[12].count=100;assert.throws(()=>a.run(d),/count/);
const u=s.make(7);u.frames[5].pd.map='0';assert.throws(()=>a.run(u),/覆盖图/);
console.log(`PASS: 36 sequences, ${total} frames, label/order invariance, B2, PD and invalid input checks`);
for(let i=0;i<s.names.length;i++){
  const d=s.make(i),r=a.run(d);
  console.log(s.names[i],...['b2','v3'].map(k=>{const m=a.metrics(d,r,k);return `${k} p95=${m.p95.toFixed(2)} wrong=${m.wrong} missing=${m.missing} recovery=${m.ms?.toFixed(1)??'-'}`;}));
}
