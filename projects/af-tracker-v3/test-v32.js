'use strict';
const assert=require('node:assert/strict'),A=require('./engine'),S=require('./stability'),C=require('./camera'),D=require('./scenes');
const full={smooth:S,stabilizer:S,weak:true,camera:C};
for(const hz of [24,30,60,120])for(const scene of [0,1,2,4,5,6,8]){
  const d=C.prepare(C.demo(hz,scene)),old=A.run(d,{camera:C}),rows=A.run(d,full);
  const updated=S.stats(rows,d.frames),baseline=S.stats(old,d.frames);
  if(scene===1)assert(updated.peak<baseline.peak);
  if(scene===5)assert(!rows[hz*3].transition&&rows[hz*3].reason==='手动选点');
  for(const [i,r] of rows.entries()){
    if(r.state!=='TRACK')assert.equal(r.pd.code,null);
    if(r.transition)assert.deepEqual(r.pd,A.qualify(d.frames[i],{state:r.state,box:r.focus},d.width,d.height));
    if(r.focus)assert(Number.isFinite(r.focus.x)&&Number.isFinite(r.focus.y));
  }
  for(const f of d.frames){delete f.truth;delete f.distractors;}
  const repeat=A.run(d,full);S.stats(repeat,d.frames);repeat.forEach((r,i)=>assert.deepEqual(r,rows[i]));
}
const weak=D.make(8);
for(const f of weak.frames)f.boxes[0].score=22;
assert(A.run(weak,full).every(r=>!r.v3));
weak.frames[0].boxes[0].score=65;
assert(A.run(weak,full).every(r=>!r.v3));
weak.frames[2].boxes[0].score=65;
const r=A.run(weak,full);
assert(r[2].v3&&!r.at(-1).v3);
const start=D.make(8);
for(const f of start.frames){const b=f.boxes[0];b.x=640+Math.min(400,Math.max(0,f.t-1500)*.4);b.y=360;}
const move=A.run(start,full);assert(move[44].reason.includes('静止'));assert(!move[48].reason.includes('静止'));
console.log('PASS 28 camera comparisons, no labels, manual change, PD, low scores and motion onset');
const records=['scene,version,mean_p95_px,mean_missing,mean_first_ms,mean_peak_px,mean_wrong,first_failures'];
for(const scene of [0,1,2,3,4,5,6,8]){
  const variants=[['3.1',{}],['transition',{smooth:S}],['still',{stabilizer:S}],['weak',{weak:true}],['3.2',full]];
  const totals=variants.map(()=>[0,0,0,0,0,0]);
  for(let seed=2001;seed<=2100;seed++){
    const d=scene===3?D.make(scene,30,seed):C.prepare(C.demo(30,scene,seed));
    variants.forEach(([,o],j)=>{
      const out=A.run(d,{camera:C,...o}),m=A.metrics(d,out,'v3'),s=S.stats(out,d.frames);
      [m.p95,m.missing,s.first,s.peak,m.wrong,Number(s.first===null)].forEach((v,k)=>totals[j][k]+=v);
    });
  }
  variants.forEach(([name],j)=>{
    const sum=totals[j];assert.equal(sum[5],0);
    const line=[D.names[scene],name,...sum.slice(0,5).map(v=>(v/100).toFixed(2)),sum[5]].join(',');
    records.push(line);if(j===0||j===4)console.log(line);
  });
}
if(process.argv.includes('--report'))require('node:fs').writeFileSync(__dirname+'/v32-results.csv','\ufeff'+records.join('\n')+'\n');
