'use strict';
const $=id=>document.getElementById(id),mint='#54ecd1',gold='#ffb761';
let data,raw,rows,index=0,playing=false,clock=0,lastTime=0,manual=false;
const params=[['hold','保持时长',75,800,25,350,' ms'],['minScore','最低置信度',1,80,1,30,''],['confirm','连续确认',1,8,1,3,' 帧'],['ttl','检测时效',10,400,10,110,' ms']];
for(const [id,name,min,max,step,v] of params){
  $('ranges').insertAdjacentHTML('beforeend',`<label for="${id}"><div class="line">${name}<output id="${id}Val"></output></div><input id="${id}" type="range" min="${min}" max="${max}" step="${step}" value="${v}"></label>`);
  $(id).oninput=calculate;
}
const demos=[1,0,2,4,5,6,8];
demos.forEach(i=>$('scene').add(new Option('机内 AI · '+Scenes.names[i],'ai'+i)));
Scenes.names.forEach((n,i)=>$('scene').add(new Option(n,i)));
if(typeof IdentityScenes!=='undefined')IdentityScenes.names.forEach((n,i)=>$('scene').add(new Option('身份 · '+n,'id'+i)));
const builtins=$('scene').length;
function calculate(){
  const opts={};
  params.forEach(([id,,,,,unit])=>{$(id+'Val').value=$(id).value+unit;opts[id]=+$(id).value;});
  opts.identityGate=!!$('identity')?.checked;opts.useIdentity=!!$('identity')?.checked;opts.blocked=+($('blocked')?.value||0);
  if(data.frames[0].ai)opts.camera=$('assist').checked?CameraAI:{preference:()=>null,focus:()=>{}};
  const base=AF.run(data,opts),useOld=$('baseline').value==='old',label=useOld?'v3.1':'B2';
  const oldStats=Stability.stats(base,data.frames);
  rows=AF.run(data,{...opts,weak:$('weak').checked,stabilizer:$('still').checked?Stability:null,smooth:$('blend').checked?Stability:null});
  const current=Stability.stats(rows,data.frames),{peak,at}=current;
  rows.forEach((row,i)=>{
    row.ref=useOld?base[i].v3:row.b2;
    row.refPoint=useOld?(base[i].focus??base[i].v3):row.b2;
    row.refSession=useOld?base[i].session:0;
  });
  $('refLabel').textContent=`＋ ${label} 焦点`;
  $('jump').hidden=peak<0;
  $('jump').textContent=`定位焦点最大步长 ${peak.toFixed(1)} px ↗`;
  $('jump').onclick=()=>seek(at);
  const both=[AF.metrics(data,base,useOld?'v3':'b2'),AF.metrics(data,rows,'v3')];
  Object.assign(both[0],useOld?oldStats:{first:base.find(v=>v.b2)?.t-data.frames[0].t,peak:-1});
  Object.assign(both[1],current);
  const lines=[['P95 / px',m=>m.p95?.toFixed(1)??'—'],['无输出',m=>m.missing],['可见时脱靶',m=>m.visible?m.outside:'—'],['错跟',m=>data.frames.some(f=>f.distractors)?m.wrong:'—'],['重捕 / ms',m=>m.ms==null?(m.returns?'未恢复':'—'):Math.round(m.ms)]];
  if(both[0].seen>both[0].visible&&data.frames.some(f=>f.distractors)){
    both.forEach((m,j)=>m.occluded=rows.filter((r,i)=>{const p=j?r.v3:r.ref,f=data.frames[i];return p&&f.truth?.visible===false&&f.distractors?.some(b=>Math.abs(p.x-b.x)<=b.w/2&&Math.abs(p.y-b.y)<=b.h/2);}).length);
    lines.push(['遮挡时落入他框',m=>m.occluded]);
  }
  if(!both[0].seen)lines.length=0;
  lines.unshift(['首次输出 / ms',m=>Number.isFinite(m.first)?Math.round(m.first):'—'],['焦点峰值 / px',m=>m.peak<0?'—':m.peak.toFixed(1)]);
  $('results').innerHTML=`<tr><th>指标</th><th class="gold">${label}</th><th class="mint">v3.2</th></tr>`+lines.map(([s,fn])=>`<tr><th>${s}</th>${both.map(m=>`<td>${fn(m)}</td>`).join('')}</tr>`).join('');
  $('hint').textContent=`${both[0].seen} 帧有标注，${both[0].visible} 帧可见。`+(manual?'手动换人后仍按原标注评分。':'P95 只计有点帧。');
  const errors=['ref','v3'].map(k=>rows.map((r,i)=>{const g=data.frames[i].truth,p=r[k];return g&&p?Math.hypot(g.x-p.x,g.y-p.y):null;}));
  const max=Math.ceil(Math.max(1,...errors.flat())/10)*10;
  $('scale').textContent=both[0].seen?`0 – ${max} px　·　点击定位`:'未提供 truth';
  const bg=document.createElement('canvas');bg.width=1280;bg.height=120;
  const c=bg.getContext('2d');
  for(let i=1;i<5;i++){c.fillStyle='#27313d';c.fillRect(0,i*24,1280,1);}
  errors.forEach((arr,j)=>{c.beginPath();let on=false;arr.forEach((v,i)=>{if(v==null){on=false;return;}const x=i*1279/Math.max(1,rows.length-1),y=115-108*v/max;on?c.lineTo(x,y):c.moveTo(x,y);on=true;});c.lineWidth=3;c.strokeStyle=j?mint:gold;c.stroke();});
  calculate.plot=bg;draw();
}
function draw(){
  const r=rows[index],f=data.frames[index],{width:W,height:H}=data;
  $('aiBar').style.display=f.ai?'flex':'none';
  $('aiNote').textContent=f.ai?`请求帧 ${f.ai.frameId} · 发布序号 ${f.ai.seq} · ${f.ai.why}`+(r.focusStep!=null?` · 焦点步长 ${r.focusStep.toFixed(1)} px`:''):'';
  if(f.ai){const a=f.ai;$('aiInfo').textContent=`${a.source} · ${a.w}×${a.h} · M${a.mode} · 有效框 ${f.count}/${a.count} · 脸 ${a.faces.length} · 选格 ${a.choice?'有':'无'}`;$('part').textContent='焦点　'+(r.part??'关闭辅助');}
  $('seek').value=index;$('frame').textContent=`${((f.t-rows[0].t)/1000).toFixed(3)} s　${index+1} / ${rows.length}`;
  $('status').textContent=r.state;$('status').style.color=r.state==='TRACK'?mint:gold;
  $('lock').textContent=r.session?`锁定段 ${r.session}`:'等待候选';
  $('reason').textContent=r.reason+(r.transition?' · 部位过渡':'')+(r.age==null?'':`　观测距今 ${Math.round(r.age)} ms`)+(r.identity?`　ID ${r.identity}`:'')+(r.lockCount?`　锁定 ${r.lockCount}`:'');
  $('pd').textContent=`PD 预检 ${r.pd.code??'—'} · ${r.pd.reason}`+(r.pd.rect?` ${Math.round(r.pd.ratio*100)}%`:'');
  const c=$('screen').getContext('2d'),s=Math.min(1280/W,720/H),ox=(1280-W*s)/2,oy=(720-H*s)/2;
  c.clearRect(0,0,1280,720);c.save();c.translate(ox,oy);c.beginPath();c.rect(0,0,W*s,H*s);c.clip();
  const bg=c.createLinearGradient(0,0,0,720);bg.addColorStop(0,'#172b3c');bg.addColorStop(1,'#101b24');c.fillStyle=bg;c.fillRect(0,0,W*s,H*s);
  if($('grid').checked){
    const dx=W*s/41,dy=H*s/19;
    for(let j=0;j<779;j++){
      const valid=f.pd&&f.pd.frame===f.frame;
      c.fillStyle=valid?(f.pd.map[j]==='1'?'#8dbbcd12':'#ff845010'):'#7586970c';
      c.fillRect(j%41*dx,Math.floor(j/41)*dy,Math.max(0,dx-1),Math.max(0,dy-1));
    }
    if(r.pd.rect){const [x,y,w,h]=r.pd.rect;c.fillStyle='#54ecd121';c.fillRect(x*dx,y*dy,w*dx,h*dy);const n=r.pd.idx;c.fillStyle=r.pd.code===0?'#54ecd14a':'#ff885c6a';c.fillRect(n%41*dx,Math.floor(n/41)*dy,dx,dy);}
  }
  c.font='20px monospace';
  function rect(b,color,dash=false){c.strokeStyle=color;c.lineWidth=2;c.setLineDash(dash?[9,7]:[]);c.strokeRect((b.x-b.w/2)*s,(b.y-b.h/2)*s,b.w*s,b.h*s);c.setLineDash([]);}
  for(const b of AF.observations(f)){
    const x=b.x*s,y=b.y*s,w=b.w*s,h=b.h*s;
    c.fillStyle='#9bb5c629';c.beginPath();c.ellipse(x,y-.27*h,.21*w,.13*h,0,0,Math.PI*2);c.fill();c.beginPath();c.roundRect(x-.37*w,y-.11*h,.74*w,.54*h,[.17*w,.17*w,5,5]);c.fill();
    rect(b,'#8aa4ba');c.fillStyle='#bfcede';c.fillText(''+b.score,x-w/2,y-h/2-10);
  }
  if($('truth').checked&&f.truth) rect(f.truth,'#ffffffbd',true);
  if(r.v3)rect(r.v3,mint,r.state==='COAST');
  for(const [k,color] of [['refPoint',gold],['v3',mint]]){
    c.lineWidth=3;c.strokeStyle=color;c.beginPath();let on=false;
    for(let i=index;i>=0&&rows[i].t>=r.t-700&&i>index-240;i--){const p=rows[i][k];if(!p||(k==='v3'?r.session!==rows[i].session:r.refSession!==rows[i].refSession))break;on?c.lineTo(p.x*s,p.y*s):c.moveTo(p.x*s,p.y*s);on=true;}
    c.stroke();if(!r[k])continue;
    const x=r[k].x*s,y=r[k].y*s;c.lineWidth=4;c.beginPath();
    if(k==='v3'){c.arc(x,y,16,0,2*Math.PI);c.fillStyle=mint;c.fillRect(x-3,y-3,6,6);}
    else {c.moveTo(x-14,y);c.lineTo(x+14,y);c.moveTo(x,y-14);c.lineTo(x,y+14);}c.stroke();
  }
  if(f.ai&&$('assist').checked){
    for(const face of f.ai.faces)rect(face,'#cdb3ff9c',true);
    if(r.focus){c.beginPath();c.arc(r.focus.x*s,r.focus.y*s,8,0,Math.PI*2);c.fillStyle='#d2afff';c.fill();c.strokeStyle='#271b42';c.lineWidth=2;c.stroke();}
  }
  c.restore();c.fillStyle='#c2d0df';c.font='20px monospace';c.fillText(`AF-C    ${f.count} BOX   /   SEQ ${f.ai?.seq??f.seq}`,24,40);c.fillText(f.truth?.visible===false&&$('truth').checked?'目标被遮挡':'',24,684);
  const g=$('graph').getContext('2d');g.clearRect(0,0,1280,120);g.drawImage(calculate.plot,0,0);g.fillStyle='#fff';g.fillRect(index*1276/Math.max(1,rows.length-1),0,3,120);
}
function stop(){playing=false;$('play').textContent='播放';}
function seek(i){stop();index=Math.max(0,Math.min(i,rows.length-1));draw();}
function tick(now){
  if(!playing)return;
  clock+=(now-lastTime)*Number($('speed').value);lastTime=now;
  while(index+1<rows.length&&clock>=rows[index+1].t)index++;
  draw();if(index===rows.length-1)stop();else requestAnimationFrame(tick);
}
$('play').onclick=()=>{if(playing){stop();return;}if(index===rows.length-1) index=0;clock=rows[index].t;lastTime=performance.now();playing=true;$('play').textContent='暂停';requestAnimationFrame(tick);};
function load(d,custom=false){
  const prepared=CameraAI.prepare(d);stop();manual=false;raw=d;data=prepared;index=custom?0:Math.floor(d.frames.length*.2);
  $('seek').max=d.frames.length-1;$('fps').disabled=custom;$('notice').textContent=custom?(d.assumedHz?'B 快照 · 等间隔估时，延迟未知':'已载入本地序列'):'本地合成序列 · 不连接相机';$('error').textContent='';calculate();
}
function scenario(){const name=$('scene').value,hz=parseInt($('fps').value);if(name==='custom')return;if($('scene').length>builtins)$('scene').remove(builtins);if(name.startsWith('id')&&typeof IdentityScenes!=='undefined')load(IdentityScenes.make(+name.slice(2),hz));else load(name.startsWith('ai')?CameraAI.demo(hz,+name.slice(2)):Scenes.make(+name,hz));}
for(const id of ['assist','baseline','weak','blend','still','identity','blocked'])$(id).onchange=calculate;
$('scene').onchange=$('fps').onchange=scenario;
$('seek').oninput=e=>seek(+e.target.value);$('back').onclick=()=>seek(index-1);$('next').onclick=()=>seek(index+1);
$('grid').onchange=$('truth').onchange=draw;
$('reset').onclick=()=>{for(const [id] of params)$(id).value=$(id).defaultValue;for(const id of ['assist','weak','blend','still','identity'])$(id).checked=true;$('blocked').value='3';$('baseline').value='old';calculate();};
$('graph').onclick=e=>seek(Math.round(e.offsetX/$('graph').clientWidth*(rows.length-1)));
$('screen').onclick=e=>{
  const {width:W,height:H}=data,s=Math.min(1280/W,720/H),x=(1280*e.offsetX/$('screen').clientWidth-(1280-W*s)/2)/s,y=(720*e.offsetY/$('screen').clientHeight-(720-H*s)/2)/s;
  const f=data.frames[index];if(!AF.observations(f).some(b=>Math.abs(x-b.x)<=b.w/2&&Math.abs(y-b.y)<=b.h/2))return;
  stop();f.manual={x,y};raw.frames[index].manual={x,y};manual=true;calculate();
};
document.onkeydown=e=>{if(['INPUT','SELECT'].includes(e.target.tagName))return;if(e.code==='Space'){e.preventDefault();$('play').click();}if(e.key==='ArrowRight')seek(index+1);if(e.key==='ArrowLeft')seek(index-1);};
$('open').onclick=()=>$('file').click();
$('file').onchange=async e=>{const file=e.target.files[0];if(!file)return;try{
  if(file.size>48000000)throw Error('文件超过 48 MB');load(/\.bin$/i.test(file.name)?CameraAI.fromBinary(new Uint8Array(await file.arrayBuffer()),parseInt($('fps').value)):JSON.parse(await file.text()),true);
  if($('scene').length===builtins)$('scene').add(new Option('导入序列','custom'));$('scene').value='custom';
}catch(err){$('error').textContent='无法导入　'+err.message;}e.target.value='';};
function save(name,str){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([str],{type:'application/octet-stream'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);}
$('save').onclick=()=>save('af-input.json',JSON.stringify(raw));
$('csv').onclick=()=>save('af-output.csv','\ufefft_ms,seq,state,reason,session,age_ms,b2_x,b2_y,v3_x,v3_y,pd_code,pd_reason,pd_index,pd_ratio,ai_frame,ai_mode,ai_status,part,focus_x,focus_y,transition,step_px,reference,ref_x,ref_y,identity,lock_count\r\n'+rows.map((r,i)=>{const f=data.frames[i],a=f.ai,p=r.focus??r.v3;return [r.t,a?.seq??f.seq,r.state,r.reason,r.session,r.age,r.b2?.x,r.b2?.y,r.v3?.x,r.v3?.y,r.pd.code,r.pd.reason,r.pd.idx,r.pd.ratio,a?.frameId,a?.mode,a?.why,r.part,p?.x,p?.y,Number(!!r.transition),r.focusStep,$('baseline').value==='old'?'v3.1':'B2',r.refPoint?.x,r.refPoint?.y,r.identity??'',r.lockCount??0].join(',');}).join('\r\n'));
scenario();
