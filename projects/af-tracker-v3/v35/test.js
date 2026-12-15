'use strict';
const A=require('node:assert/strict'),fs=require('node:fs'),L=require('./lab');
const Camera=require('../camera'), I=require('../identity');
const box=(x=100,score=90,cls=1,w=30)=>({x,y:80,w,h:60,score,cls});
const block=(seq,boxes=[box()],frame=seq,mode=2)=>L.encode(boxes,320,180,seq,frame,mode);
const timed=(t,source=t,flags=18)=>[t,source,flags,30,3,350,110,200,160,4,10,180];
function basic(){
  let k=L.kernel();
  const step=(b,t,c=t,flags=18)=>k.step(b,timed(t,c,flags));
  A.equal(step(block(0),0).hits,1);
  A.equal(step(block(0),12,0).hits,1);
  A.equal(step(block(1,undefined,0),16).hits,1);
  A.equal(step(block(2,undefined,1),30,0).hits,1);
  A.equal(step(block(2,undefined,1),34).hits,2);
  A.equal(step(block(3),68).state,'TRACK');
  A.equal(step(L.encode([box()],240,150,3,3),78,68).state,'REACQUIRE');
  A.equal(step(block(3),82,68).state,'COAST');
  let trash=block(4);trash[492]=0;
  let r=step(trash,100);A.deepEqual([r.scanned,r.hits,r.state,r.why],[0,3,'COAST',0]);
  A.equal(step(block(5),230,105).why,5);
  A.equal(step(block(4),250,118).why,3);
  A.equal(step(block(6,[]),418).state,'COAST');
  A.equal(step(block(7,[]),419).state,'REACQUIRE');
  A.equal(step(block(8,[box(280)]),470).chosen,-1);
  A.equal(step(block(9,[box(280)]),830).hits,1);
  A.equal(step(block(10,[box(280)]),845).hits,2);
  A.equal(step(block(11,[box(280)]),860).state,'TRACK');
  r=step(block(12,[box(260),box(100,40)]),880,880,22);
  A.deepEqual([r.why,r.session,r.chosen,r.hits],[13,3,1,1]);
  r=step(block(13,undefined,1,4),900);A.deepEqual([r.reset,r.hits,r.state],[1,1,'REACQUIRE']);
  r=step(L.encode([box()],240,150,14,2,4),920);A.equal(r.reset,1);
  const a=block(17);a[512]=0;
  A.equal(step(a,960,960,1).why,2);A.equal(step(a,961,960,0).fresh,1);
  k=L.kernel();
  A.deepEqual([0xfffffffe,0xffffffff,0,1,0xffffffff].map((i,t)=>step(block(i),t*30).hits),[1,2,3,4,4]);
  k=L.kernel();
  r=step(block(7,[box(100,19),box(104,90,0),box(110,80,1,2),box(140,80,17),box(160,120),box(100,75,18)]),0);
  A.deepEqual([r.scanned,r.valid,r.weak,r.tiny,r.eligible,r.top[0].slot],[6,3,1,1,1,3]);
  const forty=Array.from({length:40},(_,j)=>box(200-j,50+j));
  k=L.kernel();r=step(block(1,forty),0);A.deepEqual(r.top.map(c=>c.slot),[39,38,37]);
  const bad=block(3);bad[492]=41;A.equal(step(bad,1).why,1);
  A.throws(()=>step(bad.slice(1),1));A.throws(()=>L.encode([...forty,box()],320,180,0,0));
  for(const cls of [1,17]){
    k=L.kernel();let c=0;
    const test=(bb)=>{const at=30*c;return step(block(++c,bb),at);};
    for(let i=0;i<9;i++)r=test([box(100,90,cls)]);
    A.equal(r.reliable,8);A.equal(test([box(100,99,cls===1?2:1)]).chosen,-1);
    r=test([box(99,90,cls),box(101,90,cls)]);
    A.deepEqual([r.why,r.state,r.reliable,r.uncertain],[11,'COAST',0,1]);
    A.equal(test([box(100,95,cls)]).uncertain,1);
    A.equal(step(block(++c,[box(100,90,cls)]),500,500,22).uncertain,0);
  }
  A.throws(()=>L.prepare({format:'s5-ai204-v1',frames:[]}),/序列头/);
  const raw=Camera.demo(30,0,1);raw.frames=raw.frames.slice(0,10);
  raw.frames[5].viewport=[0,0,640,360];
  const out=L.run(L.prepare(raw)); A.equal(out[5].reset,1);A.equal(out[6].reset,1);
  A.throws(()=>Camera.fromBinary(new Uint8Array(519),60));
  const bin=Camera.fromBinary(Buffer.concat([block(1),block(2),block(3)]),30);
  A.equal(L.run(L.prepare(bin))[2].state,'TRACK');
  function startup(groups,flags=50){
    const core=L.kernel();
    return groups.map((g,i)=>core.step(block(i,g),timed(i*100+80,i*100,flags)));
  }
  const good=[box()],missing=[],test=[good,good,missing,good];
  const bridge=startup(test);
  A.deepEqual(bridge.map(r=>r.hits),[1,2,2,3]);A.equal(bridge[2].why,16);
  A.equal(bridge[2].chosen,-1);A.equal(bridge[3].state,'TRACK');
  A.equal(startup(test,18)[3].state,'REACQUIRE');
  for(const groups of [[good,[],good,[],good,[],good],[good,good,[],[],good],[good,good,[],[box(175)]],
    [good,good,[],[box(100,90,2)]],[good,good,[],[box(100),box(104)]],Array(15).fill([box(100,25)])]){
    A(startup(groups).every(r=>r.state!=='TRACK'));
  }
  const tagged=I.make(0,30,1),clean=structuredClone(tagged);
  for(const f of clean.frames){for(const b of f.boxes)delete b.look;delete f.truth;delete f.distractors;}
  A.deepEqual(L.run(L.prepare(clean)),L.run(L.prepare(tagged)));
  const same=L.sample(0),flipped=L.sample(9);
  A.deepEqual(same.frames.map(f=>f.block),flipped.frames.map(f=>f.block));
  const a0=L.prepare(same),a9=L.prepare(flipped),r0=L.run(a0),r9=L.run(a9);
  A.deepEqual(r0,r9);A(r0.some(r=>r.uncertain));
  A(L.metrics(a9,r9).wrong>100); A.equal(L.metrics(a0,r0).wrong,0);
  console.log('PASS binary layout, eligibility, gates, wrap, stale, expiry, manual, ambiguous-ID counterexample');
}

function invariants(){
  let count=0;
  for(const [fps,hz,delay] of [[24,12,16],[30,30,0],[60,15,50],[60,30,33],[120,30,67]]){
    for(let scene=0;scene<L.names.length;scene++){
      const raw=L.sample(scene,{fps,hz,delay}),d=L.prepare(raw),rows=L.run(d);
      for(const [i,r] of rows.entries()){
        A.equal(r.top.length,Math.min(3,r.eligible));
        A(r.scanned<=40&&r.scanned>=r.valid);
        A.equal(r.valid,r.tiny+r.weak+r.other+r.far+r.eligible);
        A(r.top.every((v,k)=>v.slot>=0&&v.slot<r.scanned&&(!k||r.top[k-1].cost<=v.cost)));
        A.equal(r.state==='TRACK',r.chosen!==-1);
        if(r.state==='TRACK'){
          A(r.fresh&&r.chosen===r.top[0].slot&&r.age<=110);
          A.equal(r.observed.cls,r.cls);
        }else A.notEqual(r.pd.code,0);
        if(!r.fresh)A.equal(r.scanned,0);
        if(r.v3)A(r.v3.x>=0&&r.v3.x<=d.width&&r.v3.y>=0&&r.v3.y<=d.height&&r.age<=350);
        if(i&&r.hits>rows[i-1].hits)A(r.fresh);
        count++;
      }
      if(scene===8)A.equal(rows.filter(r=>r.why===13).length,1);
      if(scene===7)A(rows.some(r=>r.why===4)&&rows.some(r=>r.why===5));
      // A simultaneous negative control for label leakage, residual records
      // beyond count and the ordering of identical candidates.
      const altered=structuredClone(raw);
      for(const f of altered.frames){
        delete f.truth; delete f.distractors;delete f.sourceTruth;delete f.sourceSlot;
        const bytes=L.unpack(f.block),n=bytes[492],orig=bytes.slice();
        for(let j=0;j<n;j++)bytes.set(orig.subarray(12*(n-j),12*(n-j+1)),12*(j+1));
        bytes.fill(255,12+12*n,492);f.block=L.hex(bytes);
      }
      const without=L.run(L.prepare(altered));
      const project=r=>[r.v3,r.state,r.reason,r.reliable,r.uncertain,r.top.map(x=>x.cost),r.pd];
      A.deepEqual(without.map(project),rows.map(project));
    }
  }
  console.log('PASS',count,`frames, ${5*L.names.length} sequences, order/labels/tail/PD invariants`);
}

function matrix(){
  const rows=[];
  const fields=['visibleP95','visibleMissing','wrong','hiddenAccepted','sourceHidden','sourceHits','sourceVisible',
    'pickedRight','pickedOther','guard','track','coast','wait','fresh','first','ms','recovered',
    'preLock','afterLock','losses','probes','previews','fast','visibleGood'];
  const variants={'v34':{preview:false},'preview':{},'fast':{sparse:true}};
  for(const [hz,delay] of [[60,16],[30,33],[15,50],[10,80]])for(let scene=0;scene<L.names.length;scene++){
    const stats=Object.fromEntries(Object.keys(variants).map(k=>[k,[]]));
    for(let seed=101;seed<=130;seed++){
      const d=L.prepare(L.sample(scene,{fps:60,hz,delay,seed}));
      for(const [label,policy] of Object.entries(variants)){
        const traces=L.run(d,policy),summary=L.metrics(d,traces);stats[label].push(summary);
        A.equal(summary.preLock+summary.afterLock,summary.wait);
        for(const r of traces){
          if(r.preview)A(!r.v3&&r.chosen===-1&&r.pd.code!==0&&r.state==='REACQUIRE');
          if(r.why===18)A(r.fresh&&r.hits===2&&r.state==='TRACK'&&r.observed.score>=30);
        }
        if(label==='preview')for(const key of fields.filter(k=>!['probes','previews'].includes(k)))A.equal(summary[key],stats.v34.at(-1)[key]);
        A.equal(summary.frames,summary.track+summary.coast+summary.wait);
        A(summary.fresh<=hz*6);
      }
    }
    for(const [label,ms] of Object.entries(stats)){
      const mean=field=>{
        const values=ms.map(x=>x[field]).filter(Number.isFinite);
        return values.length?(values.reduce((a,b)=>a+b,0)/values.length).toFixed(2):'';
      };
      rows.push([scene,L.names[scene],60,hz,delay,label,ms.length,...fields.map(mean),ms.filter(m=>m.first==null).length,ms.filter(m=>m.wrong>0).length].join(','));
    }
  }
  fs.writeFileSync(__dirname+'/matrix.csv',['scene,name,fps,hz,delay,variant,seeds,'+fields.join(',')+',neverLocked,anyWrong',...rows,''].join('\n'));
  console.log(`PASS ${L.names.length} scenes × 4 rates × 30 seeds × 3 variants =`,rows.length*30,'runs');
}
basic();invariants();if(process.argv.includes('--matrix'))matrix();
