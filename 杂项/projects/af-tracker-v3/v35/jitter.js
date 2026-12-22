'use strict';
// Paired per-publication probes. Delays are measured from the captured image.
const A=require('node:assert/strict'),fs=require('node:fs');
const L=require('./lab'), old=require('../v34/lab');
const report=process.argv.includes('--report'),before=process.argv.includes('--before');
const b=(x=160,score=90)=>({x,y:90,w:36,h:48,score,cls:1});
const scenarios=['clean','wrap','source-skip','publication-skip','cache','two-first','two-second','weak-second','weak-neighbor'];
const delays=[0,16,33,50,51,80,109,110,111,140];
function capture(kind,d1,d2){
  const frames=[];
  for(let i=0;i<=9;i++){
    const seq=(i+(kind==='wrap'?0xfffffff7:0)+Number(i===9&&kind==='publication-skip'))>>>0;
    const image=i*3+Number(i===9&&kind==='source-skip')*2;
    const boxes=[6,7].includes(i)?[]:[b()];
    if((kind==='two-first'&&i===8)||(kind==='two-second'&&i===9))boxes.push(b(162));
    if(i===9&&kind==='weak-second')boxes[0]=b(160,29);
    if(i===9&&kind==='weak-neighbor')boxes.push(b(162,18));
    const captured=100*i,t=captured+(i===8?d1:i===9?d2:80);
    const f={t,captured,frame:i,block:L.hex(L.encode(boxes,320,180,seq,image)),
      pd:{frame:i,gate:0,supported:true,pas:[0,0,41,19],map:'1'.repeat(779)}};
    frames.push(f);
    if(kind==='cache'&&i===8)frames.push({...f,t:t+1});
  }
  return L.prepare({format:'s5-ai204-v1',source:'B',width:320,height:180,viewport:[0,0,320,180],frames});
}
const lines=['case,ordered_pairs,prior_eligible,preview,early,preview_pd_pass,stale_accept,control_diff'];
for(const kind of scenarios){
  let pairs=0,ready=0,preview=0,fast=0,pd=0,stale=0,diff=0;
  for(const d1 of delays)for(const d2 of delays){
    if(800+d1+1>=900+d2)continue; // The two deliveries must arrive in order, even with the extra cache poll.
    const data=capture(kind,d1,d2),baseline=old.run(data),a=L.run(data),e=L.run(data,{sparse:true});
    ++pairs;
    const normal=d1>50&&d1<=110&&d2<=110;
    const expect=normal&&(['clean','wrap','source-skip','cache'].includes(kind)||(before&&kind==='publication-skip'));
    ready+=Number(normal);
    preview+=Number(!!a.at(-1).preview);fast+=Number(e.at(-1).why===18);
    A.equal(!!a.at(-1).preview,expect,`${kind} ${d1} ${d2} preview`);
    A.equal(e.at(-1).why===18,expect,`${kind} ${d1} ${d2} early`);
    if(normal&&kind==='publication-skip'&&!before)for(const r of [a.at(-1),e.at(-1)]){
      A.equal(r.why,21);A.equal(r.chosen,-1);A.equal(r.hits,2);A.equal(r.state,'REACQUIRE');
    }
    for(let i=0;i<a.length;i++){
      const r=a[i],ref=baseline[i];
      if(r.preview){pd+=Number(r.pd.code===0);A.equal(r.chosen,-1);A.equal(r.v3,null);}
      for(const row of [r,e[i]])if(!row.fresh&&row.chosen>=0)stale++;
      if(r.chosen!==ref.chosen||r.session!==ref.session||r.state!==ref.state||r.hits!==ref.hits)diff++;
      A.deepEqual(r.v3,ref.v3);A.deepEqual(r.pd,ref.pd);
    }
  }
  A.equal(pd+stale+diff,0);
  lines.push([kind,pairs,ready,preview,fast,pd,stale,diff].join(','));
}
console.log(lines.join('\n'));
if(report)fs.writeFileSync(__dirname+(before?'/jitter-before.csv':'/jitter.csv'),lines.join('\n')+'\n');
