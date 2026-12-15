'use strict';
const L=require('./lab'), fs=require('node:fs');
const {stateBytes,outBytes}=L.kernel(),runs=[];
function stream(name){
  const k=L.kernel(),frames=[];
  runs.push({name,frames});
  return (bytes,words,tag)=>{
    const r=k.step(bytes,words,true);
    frames.push({...r.vector,tag});
    return r;
  };
}
const box=(x=160,score=90)=>({x,y:90,w:48,h:70,score});
const make=(b,i)=>L.encode(b,320,180,i,i);
const input=(i,flags=178)=>[i*33,i*33,flags,30,3,350,110,320,180,4,10,180];
for(const n of [0,1,5,25,40]){
  const test=stream(`count-${n}`);
  for(let i=1;i<=12;i++){
    const boxes=Array.from({length:n},(_,j)=>box(140+(j*17+i*3)%40,35+(j*7+i*17)%65));
    test(make(boxes,i),input(i),`n${n}`);
  }
}
for(const kind of ['tie','reverse','tap','reject','repeat']){
  const test=stream(kind);
  for(let i=1;i<=10;i++){
    const boxes=Array.from({length:40},(_,j)=>kind==='tie'?box():kind==='reject'?box(160,12):box(160,40+j));
    test(make(boxes,kind==='repeat'?1:i),input(i,kind==='tap'?182:178),kind+'40');
  }
}
for(const scene of [0,7,10]){
  const test=stream('timeline-'+scene);
  const d=L.prepare(L.sample(scene,{fps:30,hz:15,delay:33,seed:117}));
  for(const f of d.frames.slice(0,scene===7?132:108))test(f.bytes,L.argsFor(f,L.defaults),'timeline');
}
for(const target of [160,185,270]){
  const bridge=stream('gap-'+target);
  for(let j=0;j<5;j++){
    const args=input(j);args[0]=args[1]=100*j;
    bridge(make(j===2?[]:[box(j<2?160:target)],j),args,'gap');
  }
}
for(const flags of [50,178,242])for(const pattern of ['return','weak','compete','late','repeat','missed','wrap']){
  const test=stream(`${flags}-${pattern}`);
  const tag=flags===50?'baselineReturn':flags===178?'previewReturn':'fastReturn';
  for(let i=0;i<12;i++){
    const args=input(i,flags);args[1]=100*i;args[0]=args[1]+80;
    let sample=i===6||i===7?[]:[box()];
    if(i===9){
      if(pattern==='weak')sample=[box(160,29)];
      if(pattern==='compete')sample=[box(),box(161)];
      if(pattern==='late')args[0]+=40;
    }
    const seq=pattern==='repeat'&&i===9?8:pattern==='missed'&&i>=9?i+1:pattern==='wrap'?(i+0xfffffff7)>>>0:i;
    const r=test(make(sample,seq),args,tag);
    if(i===9&&pattern==='return'&&r.why!==(flags===50?8:flags===178?20:18))throw Error('missing return branch');
    if(i===9&&pattern==='missed'&&r.why!==(flags===50?8:21))throw Error('missing gap rejection');
    if(i===9&&pattern==='wrap'&&r.why!==(flags===50?8:flags===178?20:18))throw Error('wrap rejection');
  }
}
const edge=stream('edge');
for(let i=1;i<=15;i++){
  const bytes=make([box()],i),args=input(i);
  if(i===4)bytes[492]=41;
  if(i===5){args[2]|=1;bytes[512]=0;}
  if(i===6)bytes[4]=3;
  if(i===7)args[1]=20;
  if(i===8)args[0]+=113;
  if(i===10)bytes[496]=4;
  if(i===12)args[2]|=8;
  if(i===14)bytes[12]=0;
  edge(bytes,args,'edge');
}
const signature=Object.fromEntries(['selector.c','selector.wasm','vectors.js','lab.js'].map(file=>[file,
  require('node:crypto').createHash('sha256').update(fs.readFileSync(__dirname+'/'+file)).digest('hex').slice(0,16)]));
const payload={stateBytes,outBytes,runs,signature};
fs.writeFileSync(process.argv[2]||__dirname+'/vectors.json',JSON.stringify(payload)+'\n');
console.log('WASM traces:',runs.reduce((s,r)=>s+r.frames.length,0),'calls');
