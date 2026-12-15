'use strict';
// The browser adapter and scoring layer are not part of the A53 budget.
const NativeLab=(()=>{
  const node=typeof module!=='undefined';
  const af=node?require('../engine'):AF, camera=node?require('../camera'):CameraAI;
  const stability=node?require('../stability'):Stability;
  const model=node?require('node:fs').readFileSync(__dirname+'/selector.wasm'):
    Uint8Array.from(atob(CORE_DATA),s=>s.charCodeAt(0));
  const mod=new WebAssembly.Module(model);
  const states=['REACQUIRE','TRACK','COAST'];
  const reasons=['空发布','参数或快照异常','暂存块未就绪','重复或乱序发布','重复或乱序图像','检测超龄',
    '没有合格框','类别或位置不符','等待连续确认','完成锁定','连续匹配','候选难以区分','位置突变','手动选中','选点无有效框','源时间未更新','空发布 · 暂存确认次数',
    '短时重捕 · 等待第二个合格框','实验重捕 · 两次确认','未满足重捕条件 · 常规确认','候选预览 · 仍待确认','发布不连续 · 恢复常规确认'];
  const defaults={hold:350,ttl:110,minScore:30,confirm:3,minSide:4,margin:10,maxGap:180,protect:true,shock:true,bridge:true,sparse:false,preview:true};
  const clamp=(x,a,b)=>Math.max(a,Math.min(x,b));
  const hex=bytes=>Array.from(bytes,v=>v.toString(16).padStart(2,'0')).join('');
  const unpack=s=>Uint8Array.from(s.match(/../g),v=>parseInt(v,16));
  const check=(ok,msg)=>{if(!ok)throw Error(msg);};
  function kernel(){
    const e=new WebAssembly.Instance(mod).exports, stateBytes=e.state_bytes(), outBytes=e.out_bytes();
    const base=e.__heap_base.value, block=base+stateBytes, input=block+516, out=input+48;
    const mem=new Uint8Array(e.memory.buffer), args=new Uint32Array(mem.buffer,input,12), result=new Int32Array(mem.buffer,out,28);
    check(outBytes===112&&stateBytes<=256,'内核 ABI 不匹配');
    function step(bytes,words,save=false){
      check(bytes.length===516&&words.length===12,'输入长度异常');
      mem.set(bytes,block); args.set(words); result.fill(-7);
      e.af_step(base,block,input,out);
      const [status,why,fresh,scanned,valid,weak,tiny,other,far,eligible,hits,session,age,cls,x,y,w,h,reset,chosen]=result;
      const top=[];
      for(let j=20;j<26;j+=2)if(result[j]>=0)top.push({slot:result[j],cost:result[j+1]});
      const r={state:states[status],reason:reasons[why],why,fresh,scanned,valid,weak,tiny,other,far,eligible,hits,session,
        age:status?age:null,cls,x:x/256,y:y/256,w,h,reset,chosen,top,reliable:result[26],uncertain:result[27]};
      if(save)r.vector={block:hex(bytes),input:hex(mem.subarray(input,out)),output:hex(mem.subarray(out,out+outBytes)),state:hex(mem.subarray(base,block))};
      return r;
    }
    return {step,stateBytes,outBytes};
  }

  function encode(boxes,width,height,seq,frame,mode=2){
    check(boxes.length<=40,'超过原生 40 条上限，未截断输入');
    const b=new Uint8Array(516),v=new DataView(b.buffer);
    v.setUint32(0,seq,true);v.setUint32(4,frame,true);
    v.setUint16(8,width,true);v.setUint16(10,height,true);
    v.setUint16(492,boxes.length,true);v.setUint32(496,mode,true);b[512]=1;
    boxes.forEach(({x,y,w,h,score,cls},i)=>{
      const k=12+12*i;b[k]=cls??1;b[k+10]=score;
      [x-w/2,y-h/2,x+w/2,y+h/2].forEach((p,j)=>v.setUint16(k+2+2*j,clamp(Math.round(p),0,j%2?height:width),true));
    });
    return b;
  }
  // Adapt legacy JSON without providing an oracle. Frame IDs refer to detector
  // publications. The synthetic class dictionary has no per-person entries.
  function asBlocks(raw){
    if(raw?.format==='s5-ai204-v1')return raw;
    const {frames,width,height}=af.validate(raw);
    const scale=Math.min(320/width,240/height),w=Math.max(1,Math.round(width*scale)),h=Math.max(1,Math.round(height*scale));
    const kinds=new Map();
    for(const f of frames){
      check(f.count<=40,'超过原生 40 条上限，未截断输入');
      check(f.seq<=0xffffffff,'发布序号应为 32 位无符号整数');
      for(const b of f.boxes.slice(0,f.count))kinds.set(b.kind??'',0);
    }
    check(kinds.size<=17,'旧 JSON 的类别超过 17 种');
    [...kinds.keys()].sort().forEach((k,i)=>kinds.set(k,i+1));
    const out=frames.map(f=>{
      const boxes=f.boxes.slice(0,f.count).map(b=>({x:b.x*w/width,y:b.y*h/height,w:b.w*w/width,h:b.h*h/height,score:b.score,cls:kinds.get(b.kind??'')}));
      const {t,captured,frame,manual,truth,distractors,pd}=f;
      return {t,captured,frame,manual,truth,distractors,pd,block:hex(encode(boxes,w,h,f.seq,f.seq))};
    });
    return {format:'s5-ai204-v1',source:'B',width,height,viewport:[0,0,width,height],frames:out,converted:true};
  }
  function prepare(raw){
    const source=asBlocks(raw),data=camera.prepare(source);
    const origin=Math.floor(source.frames.reduce((n,f)=>Math.min(n,f.captured),Infinity));
    // Use recording-relative milliseconds. A new recording gets a new state.
    let previous=null;
    data.frames.forEach((f,i)=>{
      const src=source.frames[i],view=src.viewport??source.viewport;
      check(src.captured>=origin && src.t-origin<=0xffffffff,'时间超出单段回放范围，请拆分序列');
      f.bytes=unpack(src.block); f.viewport=view;
      f.resetView=previous!=null && view.some((v,k)=>v!==previous[k]);previous=view;
      f.now=Math.round(f.t-origin); f.stamp=Math.round(f.captured-origin);
    });
    return {...data,source};
  }
  function slotBox(f,slot){
    const k=12+slot*12, b=f.bytes, u=p=>b[k+p]+256*b[k+p+1];
    return project(f,{x:(u(2)+u(6))/2,y:(u(4)+u(8))/2,w:u(6)-u(2),h:u(8)-u(4),cls:b[k],score:b[k+10]});
  }
  function project(f,b){
    const [left,top,w,h]=f.viewport,sx=w/f.ai.w,sy=h/f.ai.h;
    return {x:left+b.x*sx,y:top+b.y*sy,w:b.w*sx,h:b.h*sy,cls:b.cls,score:b.score};
  }
  function argsFor(f,p){
    const [left,top,w,h]=f.viewport;
    const manual=f.manual, tap=manual&&manual.x>=left&&manual.x<=left+w&&manual.y>=top&&manual.y<=top+h;
    const flags=Number(f.ai.source==='A')+2*Number(p.protect)+4*Number(!!tap)+8*Number(f.resetView)+16*Number(p.shock)+32*Number(p.bridge)+64*Number(!!p.sparse)+128*Number(!!p.preview);
    return [f.now,f.stamp,flags,p.minScore,p.confirm,p.hold,p.ttl,tap?Math.round(2*f.ai.w*(manual.x-left)/w):0,
      tap?Math.round(2*f.ai.h*(manual.y-top)/h):0,p.minSide,p.margin,p.maxGap];
  }
  function run(d,options={}){
    const k=kernel(),p={...defaults,...options};
    return d.frames.map(f=>{
      const r=k.step(f.bytes,argsFor(f,p),!!p.vector);
      const box=r.session?project(f,r):null;
      const row={...r,t:f.t,v3:box,box,observed:r.chosen>=0?slotBox(f,r.chosen):null};
      if(r.why===20)row.preview=slotBox(f,r.top[0].slot);
      row.pd=af.qualify(f,row,d.width,d.height);
      return row;
    });
  }
  function reference(d,p={},mode='off'){
    if(mode==='v34')return run(d,{...p,sparse:false,preview:false});
    if(mode==='fast')return run(d,{...p,sparse:true});
    if(mode==='off')return run(d,{...p,protect:false});
    if(mode==='jump')return run(d,{...p,shock:false});
    if(mode==='bridge')return run(d,{...p,bridge:false});
    // Same quantised detections, no look, eyes or external preferred target.
    const rows=af.run(d,{hold:p.hold??350,confirm:p.confirm??3,minScore:p.minScore??30,ttl:p.ttl??110,
      camera:{preference:()=>undefined,focus:()=>{}},weak:true,stabilizer:stability,useIdentity:false,blocked:0});
    return rows;
  }
  const inside=(p,b)=>Math.abs(p.x-b.x)<=b.w/2&&Math.abs(p.y-b.y)<=b.h/2;
  function metrics(d,rows){
    const m=af.metrics(d,rows,'v3');
    Object.assign(m,{track:0,coast:0,wait:0,fresh:0,repeated:0,guard:0,hiddenTracks:0,hidden:0,visibleMissing:0,
      visibleGood:0,visibleTrack:0,frames:rows.length,withBox:0,sourceHits:0,sourceVisible:0,sourceHidden:0,hiddenAccepted:0,
      pickedRight:0,pickedOther:0,first:null,expired:0,probes:0,previews:0,fast:0,preLock:0,afterLock:0,losses:0});
    const errors=[];
    rows.forEach((r,i)=>{
      const f=d.frames[i],g=f.truth;
      const {sourceTruth:source,sourceSlot:slot}=d.source.frames[i];
      if(r.fresh && f.count)m.withBox++;
      if(source && r.fresh && Number.isInteger(slot)){
        if(source.visible){
          m.sourceVisible++;
          if(slot>=0)m.sourceHits++;
          if(r.chosen>=0){if(r.chosen===slot)m.pickedRight++;else m.pickedOther++;}
        }else{
          m.sourceHidden++;
          if(r.state==='TRACK')m.hiddenAccepted++;
        }
      }
      if(r.fresh)m.fresh++;
      if(r.why===17)m.probes++;
      if(r.preview)m.previews++;
      if(r.why===18)m.fast++;
      if(!r.v3){if(m.first===null)m.preLock++;else m.afterLock++;}
      if(i&&!r.v3&&rows[i-1].v3)m.losses++;
      if(r.why===5)m.expired++;
      if([3,4,15].includes(r.why))m.repeated++;
      if([11,12].includes(r.why))m.guard++;
      if(r.state==='TRACK'){m.track++;m.first??=r.t-d.frames[0].t;}else if(r.v3)m.coast++;else m.wait++;
      if(!g)return;
      if(g.visible===false){m.hidden++;if(r.state==='TRACK')m.hiddenTracks++;return;}
      if(r.state==='TRACK')m.visibleTrack++;
      if(!r.v3){m.visibleMissing++;return;}
      errors.push(Math.hypot(g.x-r.v3.x,g.y-r.v3.y));
      if(inside(r.v3,g))m.visibleGood++;
    });
    errors.sort((a,b)=>a-b);m.visibleP95=errors[Math.ceil(.95*errors.length)-1]??null;
    return m;
  }
  const names=['双人交叉','短暂遮挡','突入与长遮挡','远处小目标','低分与漏检','高速折返','多人同框','旧帧重投','手动换人','重合后折返','短时抢焦'];
  const info=['同类、同尺寸，交叉时两个框可能完全重合。','目标消失 220 ms，另一个人在远处。','目标消失 800 ms，附近出现同类干扰者。','目标短边从约 16 降至 3 像素，间歇漏检。','约三成发布漏检，另有低分和类别波动。','快速运动后转向，检查位置预测滞后。','首锁后加入 39 个干扰框，检查处理上限。','模拟同一图像重新编号、缓存复用和超过时效的结果。','第 3 秒明确指定另一人。','与双人交叉的检测数据完全一样，但两人重合后折返。','目标被挡 100 ms，附近仅剩同类高分干扰框。'];
  names.push('原主体返回','同轨换人');
  info.push('遮挡 300 ms 后原主体返回。紫色点仅供预览，仍需下一份合格检测。',
    '与「原主体返回」的检测流完全相同。这里返回的是另一人，原目标仍不可见。');
  function sample(scene=0,{fps=60,hz=30,delay=33,seed=538}={}){
    check(Number.isInteger(scene)&&names[scene]&&Number.isInteger(fps)&&fps>0&&fps<=120&&hz>0&&hz<=fps&&delay>=0&&delay<=500,'场景参数异常');
    let seedState=seed>>>0;
    const rand=()=>((seedState=(Math.imul(1664525,seedState)+1013904223)>>>0)/4294967296);
    const box=(x,y,w=120,h=212)=>({x,y,w,h});
    const frames=[],width=1280,height=720;
    function sceneAt(t){
      const u=t/6000;
      let a=box(130+1010*u,350+18*Math.sin(u*6)),b=null,visible=true,others=[];
      if(scene===0||scene===9){
        if(scene===9)a.x=130+1010*Math.min(u,1-u);
        if(t>=600)b=box(1270-a.x,a.y);
      }else if(scene===11||scene===12){
        a=box(260+600*u,360);visible=t<2000||t>=2300;
      }else if(scene===10){
        a=box(300+600*u,360);visible=t<2000||t>=2100;
        if(!visible)b=box(552,360);
      }else if(scene===1||scene===2){
        a=box(300+600*u,360); visible=t<2000||t>=(scene===1?2220:2800);
        if(scene===1)b=box(1000-45*u,440);
        else if(t>=2000&&t<3600)b=box(540+.25*Math.max(0,t-2800),360);
      }else if(scene===3){
        const size=12+52*Math.abs(2*u-1);a=box(210+800*u,350,size,size*1.7);
      }else if(scene===5){a=box(180+920*(1-Math.abs(u*4%2-1)),360+40*Math.sin(12*u));}
      else if(scene===6&&t>=650){
        for(let j=0;j<39;j++)others.push(box(75+(j%13)*94,105+Math.floor(j/13)*230,64,110));
      }else if(scene===8){a=box(260+170*u,340);b=box(1040-170*u,375);}
      if(b)others.unshift(b);
      return {a,others,visible};
    }
    const toAI=(v,score,noise=4,cls=1)=>({x:(v.x+(rand()-.5)*2*noise)/4,y:(v.y+(rand()-.5)*2*noise)/4,
      w:v.w*(.98+.04*rand())/4,h:v.h*(.98+.04*rand())/4,score,cls});
    let last=-1,payload,stamp,sourceTruth,sourceSlot,seq=0,tapped=false;
    const map='1'.repeat(779);
    for(let i=0;i<fps*6;i++){
      const t=i*1000/fps+delay, tick=Math.floor(i*hz/fps),publish=tick!==last;
      if(publish){
        last=tick;stamp=tick*1000/hz;
        let source=sceneAt(stamp),boxes=[];
        if(scene===7&&t>=3400&&t<4050){stamp=Math.max(0,stamp-180);source=sceneAt(stamp);}
        // Two physically different explanations of the same set of detections.
        // The detector has no persistent ID. A reversal changes labels only.
        let {a,others,visible}=source;
        if(scene===9 && stamp>3000)[a,others]=[others[0],[a]];
        const miss=(scene===4&&rand()<.30)||(scene===3&&a.w<35&&rand()<.38);
        if(visible&&!miss)boxes.push(toAI(a,scene===4?Math.round(12+60*rand()):Math.round(80+12*rand()),scene===4?13:4,scene===4&&rand()<.07?2:1));
        for(const b of others)boxes.push(toAI(b,scene===1||scene===8?68:Math.round(85+8*rand())));
        const intended=(scene===9&&stamp>3000)||(scene===8&&(tapped||t>=3000))?boxes[1]:visible&&!miss?boxes[0]:null;
        if(rand()<.5)boxes.reverse();
        const reuse=scene===7&&t>=1550&&t<2150;
        if(reuse){
          const bytes=unpack(payload); new DataView(bytes.buffer).setUint32(0,++seq,true); payload=hex(bytes);
        }else{
          payload=hex(encode(boxes,320,180,++seq,tick+5));
          sourceTruth={...(scene===8&&(tapped||t>=3000)?source.others[0]:source.a),visible:source.visible};
          sourceSlot=boxes.indexOf(intended);
          if(scene===12 && stamp>=2300){sourceTruth.visible=false;sourceSlot=-1;}
        }
      }
      const {a,others,visible}=sceneAt(t),change=scene===8&&(tapped||(t>=3000&&publish));
      const f={t,captured:stamp,frame:i,block:payload,sourceTruth,sourceSlot,truth:{...(change?others[0]:a),visible},distractors:change?[a]:others,
        pd:{frame:i,gate:0,supported:true,pas:[0,0,41,19],map}};
      if(scene===12&&t>=2300){f.truth.visible=false;f.distractors=[a];}
      if(change&&!tapped){
        f.manual={x:others[0].x,y:others[0].y}; tapped=true;
      }
      frames.push(f);
    }
    return {format:'s5-ai204-v1',source:'B',width,height,viewport:[0,0,width,height],frames,synthetic:{scene,fps,hz,delay,seed}};
  }
  return {kernel,defaults,names,info,sample,run,reference,metrics,prepare,encode,slotBox,hex,unpack,argsFor};
})();
if(typeof module!=='undefined')module.exports=NativeLab;
