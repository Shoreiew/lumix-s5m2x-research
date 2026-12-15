'use strict';
const A=require('node:assert/strict'),fs=require('node:fs'),L=require('./lab'),old=require('../v34/lab');
const b=(x=160,score=85,cls=1,w=36)=>({x,y:90,w,h:48,score,cls});
// Minimal streams. Positions and times model detector data only, without labels.
function minimal({flags=178,dt=300,dt2=100,delay=80,hold=350,first=[b()],second=[b()],pre=[b()],reset=false,confirm=3,dup=false}={}){
  const kernel=L.kernel();let s=0;
  function send(t,boxes,mode=2,copy=false){
    if(!copy)++s;
    const bytes=L.encode(boxes,320,180,s,s,mode);
    return kernel.step(bytes,[t+delay,t,flags,30,confirm,hold,110,0,0,4,10,180]);
  }
  for(let i=0;i<6;i++)send(100*i,[b()]);
  if(pre.length>1)send(550,pre);
  send(600,[]);send(700,[]);
  const a=send(500+dt,first);
  if(dup){const repeat=send(500+dt+12,first,2,true);A.equal(repeat.why,3);A.equal(repeat.hits,a.hits);}
  const c=send(500+dt+dt2,second,reset?3:2);
  return [a,c];
}
for(const flags of [50,178,242]){
  const [a,c]=minimal({flags,dup:true});A.equal(a.hits,1);A.equal(a.chosen,-1);
  A.equal(c.why,flags===50?8:flags===178?20:18);
  A.equal(c.chosen,flags===242?0:-1);
}
for(const options of [{dt:451},{dt:450,delay:81},{dt2:121},{second:[]},{second:[b(160,29)]},
  {first:[b(160,29)]},{first:[b(),b(168)]},{second:[b(),b(168)]},{second:[b(160,90,2)]},
  {second:[b(160,90,1,20)]},{pre:[b(160),b(161)]},{dt:760},{reset:true},{confirm:4},{delay:111}]){
  const [a,c]=minimal({flags:242,...options});A.notEqual(c.why,18,JSON.stringify(options));
  if(a.why===17)A.equal(a.state,'REACQUIRE');
}
A.equal(minimal({dt:450,dt2:120,flags:242})[1].why,18);
A.equal(minimal({dt:270,delay:80})[0].state,'TRACK');
A.equal(minimal({dt:271,delay:80})[0].why,17);
function control(r){
  const {preview,...other}=r;
  if([17,19,20,21].includes(r.why)){other.why=8;other.reason='等待连续确认';}
  return other;
}
let checked=0,seen=0;
for(let scene=0;scene<L.names.length;scene++)for(const [hz,delay] of [[60,16],[30,33],[15,50],[10,80]]){
  const d=L.prepare(L.sample(scene,{hz,delay,seed:538})),baseline=old.run(d),safe=L.run(d);
  A.deepEqual(L.run(d,{preview:false,sparse:false}),baseline);
  A.deepEqual(safe.map(control),baseline);
  for(const r of safe)if(r.preview){A(!r.v3&&r.pd.code!==0&&r.chosen===-1&&r.state==='REACQUIRE');seen++;}
  checked+=safe.length;
}
A(seen>0);
for(const hz of [10,15,30,60]){
  const twin=s=>L.prepare(L.sample(s,{hz,delay:80}));
  const real=twin(11),swap=twin(12);A.deepEqual(real.frames.map(f=>f.bytes),swap.frames.map(f=>f.bytes));
  for(const sparse of [false,true])A.deepEqual(L.run(real,{sparse}),L.run(swap,{sparse}));
}
console.log('PASS timing, invalidation, paired identity test and frozen parity:',checked,'frames;',seen,'preview events');

// Disentangle rate and latency with new seeds. Every pair receives the same raw snapshot sequence.
if(process.argv.includes('--report')){
  const table=['hz,delay,variant,seeds,first_ms,visible_missing,pre_lock,after_lock,correct_updates,visible_p95_px,visible_inside,wrong_picks,probes,previews,fast,never_locked'];
  for(const hz of [10,15,30,60])for(const delay of [16,33,50,80]){
    const set=[[],[]];
    for(let seed=901;seed<=930;seed++){
      const d=L.prepare(L.sample(4,{fps:60,hz,delay,seed}));
      for(const [j,sparse] of [false,true].entries()){
        const rows=L.run(d,{sparse}),m=L.metrics(d,rows);
        set[j].push(m);A.equal(m.fresh,6*hz);A.equal(m.wait,m.preLock+m.afterLock);
        if(j)A.equal(m.first,set[0].at(-1).first);
      }
    }
    for(const [j,all] of set.entries()){
      function avg(key){const valid=all.map(m=>m[key]).filter(Number.isFinite);return valid.length?(valid.reduce((a,b)=>a+b,0)/valid.length).toFixed(2):'';}
      table.push([hz,delay,j?'fast':'preview',all.length,...['first','visibleMissing','preLock','afterLock','pickedRight','visibleP95','visibleGood','pickedOther','probes','previews','fast'].map(avg),all.filter(m=>m.first==null).length].join(','));
    }
  }
  fs.writeFileSync(__dirname+'/timing.csv',table.join('\n')+'\n');
  const signature=Object.fromEntries(['timing.csv','sparse.js','lab.js','selector.wasm','../engine.js','../camera.js'].map(file=>[file,
    require('node:crypto').createHash('sha256').update(fs.readFileSync(__dirname+'/'+file)).digest('hex').slice(0,16)]));
  fs.writeFileSync(__dirname+'/timing-meta.json',JSON.stringify(signature,null,2)+'\n');
  console.log('PASS 16 timing pairs × 30 independent seeds × 2 strategies');
}
