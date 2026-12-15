'use strict';
(()=>{
const $=id=>document.getElementById(id),L=NativeLab;
const mint='#57e6be',amber='#ffbc75',blue='#83befd';
const params=[['hold','预测输出时限',100,750,25,' ms'],['ttl','检测有效期',20,250,5,' ms'],
  ['minScore','最低检测分',1,100,1,''],['minSide','最短边 · 检测画布',1,24,1,' px'],
  ['confirm','锁定所需新观测',1,7,1,' 次'],['margin','首两名代价差门槛',0,32,1,'']];
const text=(id,s)=>$(id).textContent=s;
const value=(n,places=1)=>Number.isFinite(n)?n.toFixed(places):'—';
const tableRow=cells=>'<tr>'+cells.map((s,j)=>`<${j?'td':'th'}>${s}</${j?'td':'th'}>`).join('')+'</tr>';
let d,rows,ref,index=0,plot,custom=false,events=[],playing=false,handle,origin=0,clock=0,undo=[];
const opts=()=>{
  const p={protect:$('protect').checked,shock:$('shock').checked,bridge:$('bridge').checked,sparse:$('fast').checked};
  for(const [id,,,,,unit] of params){p[id]=Number($(id).value);$(id+'Out').value=p[id]+unit;}
  return p;
};
for(const [id,label,min,max,step] of params){
  $('ranges').insertAdjacentHTML('beforeend',`<label><span class="rowend">${label}<output id="${id}Out"></output></span><input id="${id}" type="range" min="${min}" max="${max}" step="${step}" value="${L.defaults[id]}"></label>`);
  $(id).oninput=calculate;
}
L.names.forEach((name,i)=>$('scene').add(new Option(name,i)));
const bench=[['内核映像',BENCH.imageBytes+' B'],['单轨状态',BENCH.stateBytes+' B'],['样本最深栈',BENCH.stackBytes+' B'],['单次最多指令',BENCH.maxInstructions.toLocaleString('en-US')]];
$('budget').innerHTML=bench.map(([s,n])=>`<div><small>${s}</small><span class="number">${n}</span></div>`).join('');
text('tested',`同源 C 编译为 ARM64 和 WebAssembly，${BENCH.frames} 次调用的状态与输出逐字节相同。指令数来自仿真，尚未测量机内时延。`);
text('quick',`固定状态 ${BENCH.stateBytes} B · 样本栈峰值 ${BENCH.stackBytes} B · 无堆分配`);
$('benchTable').innerHTML='<tr><th>压力样本</th><th>次数</th><th>平均指令</th><th>最多指令</th></tr>'+
  [['n0','空发布'],['n1','1 条'],['n5','5 条'],['n25','25 条'],['n40','40 条'],['tie40','40 条完全同分'],['reject40','40 条低分'],['tap40','40 条手动选人']].map(([key,label])=>{
    const g=BENCH.groups[key];return tableRow([label,g.n,Math.round(g.mean),g.max]);
  }).join('');

function stop(){playing=false;cancelAnimationFrame(handle);text('play','▶ 播放');}
function seek(i){stop();index=Math.min(rows.length-1,Math.max(0,i));draw();}
function animate(now){
  if(!playing)return;
  clock+=(now-origin)*Number($('speed').value);origin=now;
  while(index<rows.length-1&&rows[index+1].t<=clock)index++;
  draw();if(index===rows.length-1)stop();else handle=requestAnimationFrame(animate);
}
function calculate(){
  stop();
  const p=opts();
  rows=L.run(d,p);ref=L.reference(d,p,$('ref').value);
  const m=L.metrics(d,rows),base=L.metrics(d,ref);
  events=rows.flatMap((r,i)=>[11,12,18,19,20,21].includes(r.why)?[i]:[]);
  $('event').disabled=!events.length;
  text('event','下个事件 ↗');
  const pair=['11','12'].includes($('scene').value);
  $('twin').hidden=!pair;
  text('twin',$('scene').value==='11'?'切换为同轨换人':'切换为原主体返回');
  text('guide',p.confirm!==3?'短时重捕只在常规确认次数为 3 时启用。':p.sparse?'实验已开启，第二个合格框可触发更新。若换人，错误采纳也会提前。':
    pair?'两段采用同一批检测框。切换身份标注，查看确认提早一次的影响。':'默认显示待确认点，仍按常规条件更新追踪。');
  $('undo').disabled=!undo.length;
  const metrics=[['首次输出 / ms',m=>value(m.first,0)],['新观测更新',m=>m.track],['仅预测',m=>m.coast],['无输出',m=>m.wait]];
  metrics.push(['首锁前 / 后无点',m=>`${m.preLock} / ${m.afterLock}`]);
  if(m.probes||base.probes)metrics.push(['预览 / 提前采纳',m=>`${m.previews} / ${m.fast}`]);
  if(m.visible)metrics.push(['可见 P95 / px',m=>value(m.visibleP95)],['可见无点',m=>m.visibleMissing],['可见脱靶',m=>m.outside]);
  if(m.visible&&d.frames.some(f=>f.distractors?.length))metrics.push(['可见错框',m=>m.wrong]);
  if(m.sourceHidden&&$('ref').value!=='v32')metrics.push(['遮挡时采纳他框',m=>`${m.hiddenAccepted} / ${m.sourceHidden}`]);
  if(m.sourceVisible&&$('ref').value!=='v32')metrics.push(['正确采纳 / 有框',m=>`${m.pickedRight} / ${m.sourceHits}`],['可见时选错记录',m=>m.pickedOther]);
  if(m.returns)metrics.push(['重捕 / ms',m=>m.ms==null?'未恢复':value(m.ms,0)]);
  $('metrics').innerHTML=`<tr><th>指标</th><th class="gold">对照</th><th class="mint">${p.sparse?'实验':'默认'}</th></tr>`+
    metrics.map(([s,fn])=>`<tr><th>${s}</th><td class="gold">${fn(base)}</td><td class="mint">${fn(m)}</td></tr>`).join('');
  text('stats',`可用新发布 ${m.fresh} / ${m.frames}　保护 ${m.guard} 次`);
  text('sample',(m.sourceVisible?`原目标有框 ${m.sourceHits} / ${m.sourceVisible} 次 · `:'')+
    (undo.length?'手动选点后仍用原标注':m.seen?`可见 ${m.visible} 帧`:'未提供评分标注'));
  const errors=[ref,rows].map(list=>list.map((r,i)=>{
    const g=d.frames[i].truth;return r.v3&&g&&g.visible!==false?Math.hypot(r.v3.x-g.x,r.v3.y-g.y):null;
  }));
  const max=Math.ceil(Math.max(1,...errors[0],...errors[1])/10)*10;
  text('scale',m.seen?`0 – ${max} px · 点击定位`:'无标注 · 仅显示保护时段');
  plot=document.createElement('canvas');plot.width=1280;plot.height=108;
  const c=plot.getContext('2d'),x=i=>i*1276/Math.max(1,rows.length-1);
  c.fillStyle='#20303e';for(let j=1;j<=4;j++)c.fillRect(0,j*21,1280,1);
  for(const i of events){c.fillStyle=rows[i].why>=18?'#c391ffae':'#487caa8c';c.fillRect(x(i),0,Math.max(6,x(1)),108);}
  errors.forEach((list,k)=>{
    c.beginPath();let pen=false;list.forEach((v,i)=>{if(v==null){pen=false;return;}
      const y=103-98*v/max; if(pen)c.lineTo(x(i),y);else c.moveTo(x(i),y);pen=true;});
    c.strokeStyle=k?mint:amber;c.lineWidth=k?2.8:4;c.stroke();
  });
  draw();
}
function draw(){
  const f=d.frames[index],r=rows[index],info=f.ai;
  $('seek').value=index;
  text('frame',`${((r.t-rows[0].t)/1000).toFixed(3)} s　${index+1} / ${rows.length}`);
  text('status',r.preview?'PREVIEW':r.state);$('status').className='badge '+(r.preview?'waiting':r.state==='TRACK'?'mint':'gold');
  text('session',r.session?`追踪段 #${r.session}`:'等待重捕');
  text('reason',r.reason+(r.reset?' · 画布或模式重置':''));
  text('why',`发布 ${info.seq} · 图像 ${info.frameId} · ${r.age==null?'暂无轨迹':`观测距今 ${r.age} ms`}`);
  $('why').append(document.createElement('br'),[8,16,17,19,20,21].includes(r.why)?`确认进度 ${r.hits} / ${$('confirm').value} 次`:`稳定观测 ${r.reliable} 次`);
  text('risk',r.preview?'仅供观察，未采纳该框。':r.why===18?'提前采纳，身份仍未证实。':r.uncertain?'本段遇到歧义，无法确认人物身份。':'');
  text('pd',r.state==='TRACK'?`PD 预检 · ${r.pd.reason}`:'无新采纳框，跳过 PD 预检');
  text('count',`扫描 ${r.scanned} · 合格 ${r.eligible}`);
  $('candidates').innerHTML=Array.from({length:3},(_,i)=>{
    const t=r.top[i];if(!t)return '<tr><td>—</td><td>—</td><td>—</td><td>—</td></tr>';
    const b=L.slotBox(f,t.slot),picked=t.slot===r.chosen;
    return `<tr class="${picked?'pick':''}"><td>${picked?'✓ ':''}#${t.slot+1}</td><td>C${b.cls}</td><td>${b.score}</td><td>${t.cost}</td></tr>`;
  }).join('');
  text('cost',r.fresh?`低分 ${r.weak} · 过小 ${r.tiny} · 异类 ${r.other} · 过远 ${r.far} · 无效 ${r.scanned-r.valid}`+
    (r.top.length>1?`　前两名相差 ${r.top[1].cost-r.top[0].cost}`:''):'本帧不扫描候选，不增加确认次数。');
  const c=$('screen').getContext('2d'),W=d.width,H=d.height,scale=Math.min(1280/W,720/H),w=W*scale,h=H*scale;
  const ox=(1280-w)/2,oy=(720-h)/2;
  c.clearRect(0,0,1280,720);c.save();c.translate(ox,oy);c.beginPath();c.rect(0,0,w,h);c.clip();
  const bg=c.createLinearGradient(0,0,0,h);bg.addColorStop(0,'#192c3f');bg.addColorStop(.58,'#122332');bg.addColorStop(1,'#0f1b28');c.fillStyle=bg;c.fillRect(0,0,w,h);
  c.strokeStyle='#7891ac25';c.lineWidth=1.5;c.beginPath();
  for(let i=1;i<3;i++){c.moveTo(i*w/3,0);c.lineTo(i*w/3,h);c.moveTo(0,i*h/3);c.lineTo(w,i*h/3);}c.stroke();
  if($('grid').checked&&f.pd&&f.pd.frame===f.frame){
    const dx=w/41,dy=h/19;
    for(let i=0;i<779;i++){c.fillStyle=f.pd.map[i]==='1'?'#78a8c214':'#fc92722e';c.fillRect(i%41*dx,Math.floor(i/41)*dy,dx-1,dy-1);}
    if(r.pd.idx!=null){c.fillStyle=r.pd.code===0?'#57e6be77':'#ff8b6e77';c.fillRect(r.pd.idx%41*dx,Math.floor(r.pd.idx/41)*dy,dx,dy);}
  }
  function rect(b,color,dash=[],weight=2){c.strokeStyle=color;c.lineWidth=weight;c.setLineDash(dash);c.strokeRect((b.x-b.w/2)*scale,(b.y-b.h/2)*scale,b.w*scale,b.h*scale);c.setLineDash([]);}
  // Ghost the last genuine snapshot while the consumer waits. It never votes.
  let old=index;while(old>0&&rows[old].why===3&&r.t-rows[old].t<200)old--;
  const boxes=r.fresh?f.boxes:rows[old].fresh?d.frames[old].boxes:[];
  c.save();if(!r.fresh)c.globalAlpha=.36;
  for(const b of boxes){
    const x=b.x*scale,y=b.y*scale,bw=b.w*scale,bh=b.h*scale;
    const grad=c.createLinearGradient(x,y-bh/2,x,y+bh/2);grad.addColorStop(0,'#92bbdc74');grad.addColorStop(1,'#83befd0b');c.fillStyle=grad;
    c.beginPath();c.ellipse(x,y-.28*bh,.2*bw,.125*bh,0,0,Math.PI*2);c.fill();
    c.beginPath();c.roundRect(x-.38*bw,y-.135*bh,.76*bw,.57*bh,[.22*bw,.22*bw,3,3]);c.fill();
    rect(b,'#7baad49e');
  }
  c.restore();
  for(const [i,t] of r.top.entries()){
    const b=L.slotBox(f,t.slot),x=(b.x-b.w/2)*scale,y=(b.y-b.h/2)*scale;
    const color=r.chosen===t.slot?mint:blue;
    rect(b,color,[],2.6);c.font='bold 19px monospace';
    const label=`#${t.slot+1}  ${b.score}`,ty=Math.max(22,y-10-i*32),tw=c.measureText(label).width;
    c.fillStyle='#101c2b';c.fillRect(x,ty-21,tw+14,27);c.fillStyle=color;c.fillText(label,x+7,ty);
  }
  if($('truth').checked&&f.truth&&f.truth.visible!==false)rect(f.truth,'#fff9',[8,10],2);
  if(r.preview){
    const x=r.preview.x*scale,y=r.preview.y*scale;
    c.save();c.translate(x,y);c.rotate(Math.PI/4);c.lineWidth=4;c.strokeStyle='#d5adff';c.strokeRect(-15,-15,30,30);c.restore();
    c.fillStyle='#d5adff';c.font='bold 20px system-ui';c.fillText('待确认',Math.min(w-76,x+32),Math.max(25,y+7));
  }
  for(const [list,color] of [[ref,amber],[rows,mint]]){
    const cur=list[index];if(!cur.v3)continue;
    const x=cur.v3.x*scale,y=cur.v3.y*scale;
    c.beginPath();c.moveTo(x,y);
    for(let i=index-1;i>=0&&i>index-250&&cur.t-list[i].t<720;i--){
      const p=list[i];if(!p.v3||p.session!==cur.session)break;c.lineTo(p.v3.x*scale,p.v3.y*scale);
    }
    c.lineWidth=list===rows?3:5;c.strokeStyle=color;c.stroke();c.beginPath();
    if(list===rows){c.arc(x,y,16,0,Math.PI*2);c.fillStyle=color;c.fillRect(x-3,y-3,6,6);if(cur.state==='COAST')rect(cur.v3,color,[10,6]);}
    else{c.moveTo(x-12,y);c.lineTo(x+12,y);c.moveTo(x,y-12);c.lineTo(x,y+12);}c.stroke();
  }
  c.restore();c.font='20px monospace';c.fillStyle='#bad1e5';
  c.fillText(`${info.source}   ${info.w} × ${info.h}   /   ${info.count} BOX   /   ${r.fresh?'NEW':'SKIP'}`,26,43);
  c.textAlign='right';c.fillText(`M${info.mode}    SEQ ${info.seq}`,1254,43);c.textAlign='left';
  if($('truth').checked&&f.truth?.visible===false){c.fillStyle=amber;c.fillText('标注 · 主体被遮挡',26,688);}
  const g=$('graph').getContext('2d');g.clearRect(0,0,1280,108);g.drawImage(plot,0,0);g.fillStyle='#fff';g.fillRect(index*1276/Math.max(1,rows.length-1),0,3,108);
}
function load(raw,imported=false){
  const next=L.prepare(raw);d=next;custom=imported;undo=[];index=0;
  for(const id of ['fps','hz','delay'])$(id).disabled=custom;
  if(imported){
    if(!$('scene').querySelector('[value="local"]'))$('scene').add(new Option('导入的序列','local'));
    $('scene').value='local';
  }else $('scene').querySelector('[value="local"]')?.remove();
  $('seek').max=d.frames.length-1;
  text('notice',custom?raw.assumedHz?'BIN · 时间为估算值':'本地导入 · 仅使用框':'离线 · 合成输入');
  text('info',custom?d.source.converted?'已将旧版框量化到检测画布，忽略外部身份标记。':'保留输入中的发布序号、请求帧号、数量与尺寸。':L.info[+$('scene').value]);
  text('error','');calculate();
  if(!custom){
    const scene=+$('scene').value;
    const target=[.405,.34,.34,.46,.39,.24,.28,.33,.50,.65,.34,.40,.40][scene];
    const start=Math.floor(target*rows.length);
    const hit=rows.findIndex((r,i)=>i>=start&&r.fresh&&(r.top.length||r.why===0));
    const preview=rows.findIndex(r=>r.preview||r.why===18);
    seek(preview>=0&&(scene===4||scene>=11)?preview:hit<0?start:hit);
  }
}
function scenario(){
  const fps=+$('fps').value;for(const opt of $('hz').options)opt.disabled=+opt.value>fps;
  if(+$('hz').value>fps)$('hz').value=String(Math.min(60,fps));
  if($('scene').value==='local')return;
  const s=+$('scene').value;
  $('ref').value=s===10?'jump':s===4||s>=11?($('fast').checked?'v34':'fast'):s===3?'bridge':'off';
  load(L.sample(s,{fps,hz:+$('hz').value,delay:+$('delay').value}));
}
for(const id of ['scene','fps','hz','delay'])$(id).onchange=scenario;
for(const id of ['protect','shock','bridge','ref'])$(id).onchange=calculate;
$('fast').onchange=()=>{$('ref').value=$('fast').checked?'v34':'fast';calculate();};
$('twin').onclick=()=>{
  const current=index,s=$('scene').value==='11'?12:11;
  const other=L.sample(s,d.source.synthetic);
  d.source.frames.forEach((f,i)=>{
    const o=other.frames[i];
    if(o.block!==f.block)throw Error('配对检测数据不同');
    for(const field of ['truth','distractors','sourceTruth','sourceSlot'])f[field]=o[field];
    d.frames[i].truth=o.truth;d.frames[i].distractors=o.distractors;
  });
  d.source.synthetic.scene=s;$('scene').value=String(s);text('info',L.info[s]);calculate();seek(current);
};
for(const id of ['truth','grid'])$(id).onchange=draw;
$('reset').onclick=()=>{for(const [id] of params)$(id).value=L.defaults[id];$('protect').checked=$('shock').checked=$('bridge').checked=true;$('fast').checked=false;$('ref').value='fast';calculate();};
$('play').onclick=()=>{if(playing){stop();return;}if(index===rows.length-1)index=0;
  playing=true;origin=performance.now();clock=rows[index].t;text('play','Ⅱ 暂停');handle=requestAnimationFrame(animate);};
$('seek').oninput=()=>seek(+$('seek').value);$('back').onclick=()=>seek(index-1);$('next').onclick=()=>seek(index+1);
$('event').onclick=()=>seek(events.find(i=>i>index)??events[0]);
$('graph').onclick=e=>seek(Math.round(e.offsetX/$('graph').clientWidth*(rows.length-1)));
$('screen').onclick=e=>{
  stop();const f=d.frames[index];
  if(!rows[index].fresh){text('error','没有可用的新检测。请切到有新框的帧再选人。');return;}
  const s=Math.min(1280/d.width,720/d.height);
  const x=(1280*e.offsetX/$('screen').clientWidth-(1280-s*d.width)/2)/s,y=(720*e.offsetY/$('screen').clientHeight-(720-s*d.height)/2)/s;
  if(!f.boxes.some(b=>Math.abs(x-b.x)<=b.w/2&&Math.abs(y-b.y)<=b.h/2)){text('error','选点没有命中当前检测框。');return;}
  text('error','');undo.push([index,f.manual]);f.manual=d.source.frames[index].manual={x,y};calculate();
};
$('undo').onclick=()=>{const [i,old]=undo.pop();d.frames[i].manual=d.source.frames[i].manual=old;index=i;text('error','');calculate();};
document.onkeydown=e=>{
  if(['SELECT','INPUT','BUTTON','SUMMARY'].includes(e.target.tagName))return;
  if(e.code==='Space'){e.preventDefault();$('play').click();}if(e.key==='ArrowRight')seek(index+1);if(e.key==='ArrowLeft')seek(index-1);
};
$('open').onclick=()=>$('file').click();
$('file').onchange=async e=>{
  const file=e.target.files[0];if(!file)return;
  try{if(file.size>48000000)throw Error('文件超过 48 MB');
    load(/\.bin$/i.test(file.name)?CameraAI.fromBinary(new Uint8Array(await file.arrayBuffer()),+$('fps').value):JSON.parse(await file.text()),true);
  }catch(err){text('error','导入失败　'+err.message);}e.target.value='';
};
function save(name,content,type){
  const a=document.createElement('a');a.download=name;a.href=URL.createObjectURL(new Blob([content],{type}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2500);
}
$('save').onclick=()=>save('af-lab-35-input.json',JSON.stringify(d.source),'application/json');
$('csv').onclick=()=>{
  const head='t_ms,captured_ms,seq,frame_id,state,reason,fresh,scanned,valid,weak,tiny,other,far,eligible,chosen_slot_1based,reliable,uncertain,session,age_ms,x,y,pd_code,ref,ref_x,ref_y,rank1,cost1,rank2,cost2,rank3,cost3,preview_x,preview_y,fast_enabled,early_accept';
  const lines=rows.map((r,i)=>{
    const f=d.frames[i];return [r.t,f.captured,f.ai.seq,f.ai.frameId,r.state,r.reason,r.fresh,r.scanned,r.valid,r.weak,r.tiny,r.other,r.far,r.eligible,
      r.chosen<0?'':r.chosen+1,r.reliable,r.uncertain,r.session,r.age,r.v3?.x,r.v3?.y,r.pd.code,$('ref').value,ref[i].v3?.x,ref[i].v3?.y,
      ...[0,1,2].flatMap(j=>r.top[j]?[r.top[j].slot+1,r.top[j].cost]:['','']),r.preview?.x,r.preview?.y,Number($('fast').checked),Number(r.why===18)].join(',');});
  save('af-lab-35-output.csv','\ufeff'+[head,...lines].join('\r\n'),'text/csv;charset=utf-8');
};
let chosenHz=10,chosenDelay=80;
const cell=(hz,delay,variant)=>TIMING.find(r=>r.hz===hz&&r.delay===delay&&r.variant===variant);
function detail(){
  const selected=cell(chosenHz,chosenDelay,'preview'),fast=cell(chosenHz,chosenDelay,'fast');
  text('timingTitle',`${chosenHz} Hz 检测 · ${chosenDelay} ms 延迟`);
  $('detail').innerHTML='<tr><th>每 360 帧</th><th class="mint">默认</th><th class="gold">实验</th></tr>'+
    [['首锁前无点','pre_lock'],['首锁后无点','after_lock'],['正确采纳','correct_updates'],['中心 P95 / px','visible_p95_px'],['整段未锁定','never_locked']]
      .map(([label,key])=>tableRow([label,...[selected,fast].map(r=>key==='never_locked'?`${r[key]} / 30`:value(r[key],2))])).join('');
  text('timingNote','P95 仅统计有点且可见的帧。无点帧另列，提前重捕仍有换人风险。');
  for(const button of $('heat').querySelectorAll('button'))button.setAttribute('aria-pressed',String(+button.dataset.hz===chosenHz&&+button.dataset.delay===chosenDelay));
}
function heat(){
  const key=$('measure').value,variant=$('series').value,delays=[16,33,50,80];
  const max=Math.max(...TIMING.map(r=>r[key]));
  const good=key==='correct_updates';
  $('heat').innerHTML='<tr><th>检测</th>'+delays.map(ms=>`<th>${ms} ms</th>`).join('')+'</tr>'+
    [10,15,30,60].map(hz=>`<tr><th>${hz} Hz</th>`+delays.map(ms=>{
      const v=cell(hz,ms,variant)[key],alpha=(.09+.42*v/max).toFixed(3);
      return `<td><button data-hz="${hz}" data-delay="${ms}" style="background:rgba(${good?'31,174,148':'202,111,51'},${alpha})" aria-label="${hz} Hz，${ms} ms，${value(v,2)}">${value(v)}</button></td>`;
    }).join('')+'</tr>').join('');
  text('studyKey',`点选格子查看两组结果。颜色越深，${good?'正确采纳越多。':key==='visible_missing'?'无输出帧越多。':'中心误差越大。'}`);
  detail();
}
$('heat').onclick=e=>{const b=e.target.closest('button');if(!b)return;chosenHz=+b.dataset.hz;chosenDelay=+b.dataset.delay;detail();};
$('series').onchange=$('measure').onchange=heat;
heat();
$('scene').value='11';
scenario();
})();
