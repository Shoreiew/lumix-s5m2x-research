// Detector coordinates are pixels, measured at box centers. No file or device I/O.
'use strict';
const AF = (() => {
  const clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
  const dist=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
  const inside=(p,b)=>Math.abs(p.x-b.x)<=b.w/2 && Math.abs(p.y-b.y)<=b.h/2;
  function check(ok,msg){ if(!ok) throw new Error(msg); }
  const int=(n,lo,hi)=>Number.isSafeInteger(n)&&n>=lo&&n<=hi;
  function validate(d){
    check(d&&int(d.width,1,32767)&&int(d.height,1,32767),'画布尺寸应为 1–32767 的整数');
    check(Array.isArray(d.frames)&&int(d.frames.length,1,30000),'需要 1–30000 帧');
    const pt=b=>b&&Number.isFinite(b.x)&&Number.isFinite(b.y)&&b.x>=0&&b.x<=d.width&&b.y>=0&&b.y<=d.height;
    const box=b=>pt(b)&&b.w>0&&b.h>0&&Number.isFinite(b.w)&&Number.isFinite(b.h)&&b.w<=d.width&&b.h<=d.height;
    let t=-1;
    d.frames.forEach((f,i)=>{
      const ok=(v,k)=>check(v,`第 ${i+1} 帧的 ${k} 无效`);
      ok(f&&Number.isFinite(f.t)&&f.t>=0&&f.t>t&&f.t<1e12,'t 时间顺序'); t=f.t;
      ok(int(f.seq,0,Number.MAX_SAFE_INTEGER)&&Number.isFinite(f.captured)&&f.captured>=0&&f.captured<=t,'seq / captured');
      ok(Array.isArray(f.boxes)&&int(f.count,0,Math.min(128,f.boxes.length)),'count / boxes');
      for(const b of f.boxes.slice(0,f.count)) ok(box(b)&&int(b.score,0,100)&&(b.kind==null||typeof b.kind==='string')&&(b.look==null||(typeof b.look==='string'&&b.look.length>0&&b.look.length<=64)||Number.isSafeInteger(b.look)),'候选框');
      if(f.manual!=null) ok(pt(f.manual),'manual');
      if(f.truth!=null) ok(box(f.truth)&&(f.truth.visible==null||typeof f.truth.visible==='boolean'),'truth');
      if(f.distractors!=null) ok(Array.isArray(f.distractors)&&f.distractors.length<=128&&f.distractors.every(box),'distractors');
      if(f.video!=null) ok(typeof f.video==='boolean','video');
      if(f.cell!=null) ok(int(f.cell.col,0,12)&&int(f.cell.row,0,4)&&int(f.cell.w,1,32767)&&int(f.cell.h,1,32767),'cell');
      if(f.pd!=null){
        const p=f.pd;
        ok(int(f.frame,0,Number.MAX_SAFE_INTEGER)&&int(p.frame,0,Number.MAX_SAFE_INTEGER),'PD 帧号');
        ok(int(p.gate,0,2)&&typeof p.supported==='boolean','gate / supported');
        ok(typeof p.map==='string'&&/^[01]{779}$/.test(p.map),'PD 覆盖图');
        ok(Array.isArray(p.pas)&&p.pas.length===4&&p.pas.every(Number.isInteger),'PAS');
        const [x,y,w,h]=p.pas; ok(x>=0&&y>=0&&w>0&&h>0&&x+w<=41&&y+h<=19,'PAS 边界');
      }
    });
    return d;
  }
  function compareLook(a,b){
    if(a===b) return 0;
    const x=String(a??''),y=String(b??'');
    // Break collation ties, including integer 0 versus string '0'.
    return x.localeCompare(y)||(x<y?-1:x>y?1:typeof a==='number'?-1:1);
  }
  // Only allow fields available at inference. The scoring labels stay outside.
  function observations(f,useIdentity=true){
    return f.boxes.slice(0,f.count).map(({x,y,w,h,score,kind,look})=>({x,y,w,h,score,kind:kind??'',look:useIdentity?look??null:null}))
      .sort((a,b)=>b.score-a.score||a.x-b.x||a.y-b.y||a.w-b.w||a.h-b.h||a.kind.localeCompare(b.kind)||compareLook(a.look,b.look));
  }
  // 499: integer point kernel. The upstream selector and coordinate scale are proxies.
  function b2(prev,b,video=true,cell){
    if(!b) return prev;
    const x=Math.round(b.x),y=Math.round(b.y);
    const {w,h,col,row}=cell??{w:Math.max(1,Math.round(b.w/5)),h:Math.max(1,Math.round(b.h/3)),col:6,row:2};
    if(!prev?.x) return {x,y};
    if(b.score<10) return prev;
    const fast=Math.abs(x-prev.x)+Math.abs(y-prev.y)>Math.floor(Math.max(w,h)/2);
    const a=video?141:fast?115:192;
    const ema=(p,q)=>Math.floor((p*a+q*(256-a))/256);
    const out={x:ema(prev.x,x),y:ema(prev.y,y)};
    const cx=x+w*(col-6),cy=y+h*(row-2),hw=Math.ceil(w/2),hh=Math.ceil(h/2);
    if(Math.abs(x-cx)<=hw&&Math.abs(y-cy)<=hh){
      out.x=clamp(out.x,cx-hw,cx+hw); out.y=clamp(out.y,cy-hh,cy+hh);
    }
    return out;
  }
  function affinity(p,b,token){
    if(p.kind!==b.kind) return Infinity;
    if(token&&b.look!=null&&token.look!==b.look) return Infinity;
    const dx=Math.abs(b.x-p.x),dy=Math.abs(b.y-p.y);
    const overlap=(a,c,delta)=>clamp((a+c)/2-delta,0,Math.min(a,c));
    const area=overlap(p.w,b.w,dx)*overlap(p.h,b.h,dy);
    const iou=area/(p.w*p.h+b.w*b.h-area);
    return Math.hypot(dx/p.w,dy/p.h)+.32*(1-iou)+.5*(Math.abs(Math.log(b.w/p.w))+Math.abs(Math.log(b.h/p.h)))+.1*(1-b.score/100);
  }
  // Optional Sony/Nikon-inspired policies. Defaults reproduce v3.2 exactly.
  //   switchHold:  new candidate must beat the current target for N consecutive
  //                frames before the tracker switches (Nikon blocked-shot response).
  //   switchMargin: required affinity advantage to count as "beating" it.
  //   robustVel:   median-of-recent-raw velocity plus a motion-significance gate
  //                (Sony M-estimator / FC motion event).
  //   blocked:     1..5 convenience level mapping to switchHold = blocked-1.
  function tracker(width,height,{hold=350,ttl=110,minScore=30,confirm=3,stabilizer,weak=false,
      switchHold=0,switchMargin=0.06,robustVel=false,blocked=0,holdOnPred=false,identityGate=false,useIdentity=true}={}){
    check(int(hold,0,2000)&&int(ttl,0,2000)&&int(minScore,1,100)&&int(confirm,1,20),'追踪参数超出范围');
    if(blocked>0)switchHold=Math.max(switchHold,Math.min(4,blocked-1));
    check(int(switchHold,0,8)&&Number.isFinite(switchMargin)&&switchMargin>=0,'保持参数超出范围');
    let last=null,pending=null,seq=-1,stamp=-1,session=0,memory=null,switchCount=0;
    // Same window as reacquisition: 900–2900 ms from the last tagged capture.
    // Keep observations raw. Neither prediction nor a missing tag renews this clock.
    const recent=(track,t)=>track?.token&&t<=track.token.until?track.token:null;
    const remember=(b,captured,prior)=>useIdentity&&b.look!=null?{look:b.look,until:captured+hold+900}:prior;
    const motion=stabilizer?.motion();
    const floor=Math.max(1,Math.ceil(.55*minScore));
    let strongTime=-Infinity;
    function predict(t){
      const dt=clamp(t-last.time,0,hold);
      const span=Math.min(dt,160)+Math.max(0,dt-160)*.65;
      return {...last.box,x:clamp(last.box.x+last.vx*span,0,width),y:clamp(last.box.y+last.vy*span,0,height)};
    }
    return function step({t,captured,seq:s,manual,preferred},boxes){
      let reason='',accepted=null;
      if(manual){last=null;pending=null;memory=null;}
      if(last && t-last.time>hold){memory=last;last=null;pending=null;}
      if(memory&&t-memory.time>hold+900) memory=null;
      const active=recent(last??memory,t);
      const aff=(a,b)=>affinity(a,b,active);
      if(s<=seq||captured<=stamp) reason='重复或乱序';
      else {
        seq=s; stamp=captured;
        if(t-captured>ttl) reason='检测超龄';
        else if(manual){
          accepted=boxes.filter(b=>inside(manual,b)).sort((a,b)=>dist(a,manual)-dist(b,manual))[0];
          reason=accepted?'手动选点':'选点未命中';
        }else if(last){
          const p=predict(captured);
          let cost=.87+Math.min(.55,(captured-last.time)*.0016);
          for(const b of boxes){
            const c=aff(p,b);
            if(b.score<minScore&&!(weak&&boxes.length===1&&b.score>=floor&&captured-strongTime<=Math.min(hold,180)&&c<.48))continue;
            if(c<cost){cost=c;accepted=b;}
          }
          reason=accepted?'连续匹配':!boxes.length?'检测为空':boxes[0].score<minScore?'置信度低':'拒绝跳变';
          // Sony top-hold / Nikon lock-on: keep the current target unless a new
          // one wins by switchMargin for switchHold consecutive frames.
          if(switchHold>0&&accepted){
            // Identity-gated hold: never hold onto a target we cannot identify
            // (the cross_equal experiment showed position-only hold locks onto
            // the wrong person). Without `look`, this reduces to v3.2 selection.
            const holdOk=!identityGate||(active&&boxes.some(b=>b.look===active.look));
            if(holdOk){
            const valid=boxes.filter(b=>b.score>=minScore||(weak&&b.score>=floor));
            const ref=holdOnPred?p:last.raw;
            const cur=valid.slice().sort((a,b)=>aff(ref,a)-aff(ref,b))[0];
            if(cur&&cur!==accepted&&aff(ref,cur)<0.85){
              const curCost=aff(p,cur),accCost=aff(p,accepted);
              if(curCost-accCost>=switchMargin){
                switchCount++;
                if(switchCount<switchHold){accepted=cur;reason='保持当前目标';}
                else{switchCount=0;reason='确认切换';}
              }else{switchCount=0;accepted=cur;reason='保持当前目标';}
            }else if(cur===accepted){switchCount=0;}
            }
          }
        }else{
          let b=preferred??boxes[0];
          if(memory){
            const elapsed=Math.min(800,captured-memory.time);
            const pred={...memory.box,x:memory.box.x+elapsed*memory.vx,y:memory.box.y+elapsed*memory.vy};
            let best=1.38;
            b=null;
            for(const candidate of boxes){
              const cost=aff(pred,candidate);
              if(candidate.score>=minScore&&cost<best){best=cost;b=candidate;}
            }
          }
          const trial=recent(pending,t);
          const bridge=weak&&!memory&&pending&&captured-pending.start<=Math.max(200,confirm*55)&&captured-pending.t<=125;
          const partial=bridge&&boxes.length===1&&b&&b.score>=floor&&affinity(pending.b,b,trial)<.62;
          if(!b||b.score<minScore&&!partial){
            if(!bridge||boxes.length>0)pending=null;
            reason=pending?'短缺帧 · 等待确认':b?'置信度低':!boxes.length?'检测为空':'等待原主体';
          }
          else {
            const valid=pending&&captured-pending.t<=Math.max(120,ttl)&&affinity(pending.b,b,trial)<1.2;
            const strong=b.score>=minScore;
            const token=remember(b,captured,valid?trial:active);
            pending={b,token,n:valid?pending.n+1:1,t:captured,start:valid?pending.start:captured,strong:(valid?pending.strong:0)+Number(strong)};
            if(pending.n>=confirm&&strong&&pending.strong>=Math.ceil(confirm*.66)){accepted=b;reason=session?'重新捕获':'初次锁定';}
            else reason=`候选确认 ${Math.min(pending.n,confirm)}/${confirm}`+(strong?'':' · 等强观测');
          }
        }
      }
      let lockCount=last?.lockCount??0;
      if(accepted&&last){
        const r=aff(predict(captured),accepted);
        lockCount=(accepted.score>=minScore&&r<0.85)?lockCount+1:0;
      }
      if(accepted){
        // tracker() also accepts direct callers that bypass observations().
        if(!useIdentity&&accepted.look!=null)accepted={...accepted,look:null};
        const token=pending?.token??remember(accepted,captured,active);
        pending=null;memory=null;
        if(!last||accepted.score>=minScore)strongTime=captured;
        if(accepted.score<minScore&&!manual)reason='低分续跟';
        const still=motion?.(accepted,captured,!last);
        if(!last){session++;last={time:captured,box:accepted,vx:0,vy:0,raw:accepted,hist:[{t:captured,x:accepted.x,y:accepted.y}],token,lockCount:1};}
        else {
          const dt=captured-last.time,p=predict(captured);
          const speed=Math.hypot(last.vx,last.vy)*33/last.box.w;
          const gain=1-Math.exp(-dt/(still?155:speed>.04?23:68));
          const next={...accepted};
          if(still)Object.assign(p,{x:last.box.x,y:last.box.y});
          for(const k of ['x','y','w','h']) next[k]=p[k]+gain*(accepted[k]-p[k]);
          let vx,vy,hist=last.hist??[{t:last.time,x:last.raw.x,y:last.raw.y}];
          if(robustVel){
            hist=hist.concat([{t:captured,x:accepted.x,y:accepted.y}]).slice(-4);
            const med=(k,cap)=>{
              const vs=[];
              for(let i=1;i<hist.length;i++){const d=hist[i].t-hist[i-1].t;if(d>0)vs.push(clamp((hist[i][k]-hist[i-1][k])/d,-cap,cap));}
              if(!vs.length)return 0;
              vs.sort((a,b)=>a-b);
              const span=hist[hist.length-1][k]-hist[0][k];
              return Math.abs(span)<2?0:vs[vs.length>>1];
            };
            vx=med('x',width/650);vy=med('y',height/650);
          }else{
            const vel=(k,v,cap)=>v+(1-Math.exp(-dt/75))*(clamp((accepted[k]-last.raw[k])/dt,-cap,cap)-v);
            vx=vel('x',last.vx,width/650);vy=vel('y',last.vy,height/650);
          }
          last={time:captured,box:next,raw:accepted,vx,vy,hist,token,lockCount};
          if(still){last.vx=last.vy=0;reason+=' · 静止抑抖';}
        }
      }
      if(!last) return {state:'REACQUIRE',reason:memory?'保持超时 · '+reason:reason,box:null,age:null,session:null,lockCount:0,identity:null};
      const age=t-last.time,box=predict(t);
      if(!accepted) box.score*=Math.max(0,1-age/Math.max(1,hold));
      return {state:accepted?'TRACK':'COAST',reason,age,session,box,observed:accepted??null,lockCount:last.lockCount??0,identity:recent(last,t)?.look??null};
    };
  }
  // 443 §6.2: arithmetic shift and positive-side rounding, including even spans.
  function center(x,w,n){const a=2*x+w-n;return ((a+(a>0?1:0))>>1)+(n>>1);}
  function qualify(f,target,W,H){
    const p=f.pd,b=target.box;
    if(!p) return {code:null,reason:'无 PD 快照'};
    if(f.frame!==p.frame) return {code:null,reason:'PD 帧号不符'};
    if(p.gate) return {code:p.gate,reason:p.gate===1?'镜头或相机状态':'光圈或曝光限制'};
    if(!p.supported) return {code:4,reason:'形态或模式不支持'};
    if(!b||target.state!=='TRACK') return {code:null,reason:'等待有效主体'};
    const [l,t,w,h]=p.pas;
    const x=Math.max(l,Math.floor((b.x-b.w/2)*41/W)),y=Math.max(t,Math.floor((b.y-b.h/2)*19/H));
    const r=Math.min(l+w,Math.ceil((b.x+b.w/2)*41/W)),d=Math.min(t+h,Math.ceil((b.y+b.h/2)*19/H));
    if(x>=r||y>=d) return {code:null,reason:'与 PAS 无交集'};
    const col=center(x,r-x,41),row=center(y,d-y,19),idx=row*41+col;
    let hits=0;
    for(let j=y;j<d;j++) for(let i=x;i<r;i++) hits+=Number(p.map[j*41+i]);
    const pass=p.map[idx]==='1';
    return {code:pass?0:3,reason:pass?'中心格覆盖':'中心格无覆盖',rect:[x,y,r-x,d-y],idx,ratio:hits/((r-x)*(d-y))};
  }
  function run(data,opts={}){
    const {width:W,height:H,frames}=validate(data);
    let step=tracker(W,H,opts);
    const transition=opts.smooth?.transition(W,H,opts.blendMs??150);
    let old=null;
    return frames.map(f=>{
      const boxes=observations(f,opts.useIdentity);
      const input={t:f.t,seq:f.seq,captured:f.captured,manual:f.manual};
      if(opts.camera && f.ai){
        if(f.ai.reset){step=tracker(W,H,opts);old=null;}
        input.preferred=opts.camera.preference(f,boxes,opts.minScore??30);
      }
      const pick=f.manual?boxes.filter(b=>inside(f.manual,b)).sort((a,b)=>dist(a,f.manual)-dist(b,f.manual))[0]:boxes[0];
      old=b2(f.manual?null:old,pick,f.video??true,f.cell);
      const next=step(input,boxes);
      const result={t:f.t,b2:old,v3:next.box,...next,pd:qualify(f,next,W,H)};
      if(opts.camera&&f.ai)opts.camera.focus(f,result,W,H);
      if(transition)transition(f,result);
      return result;
    });
  }
  function metrics(data,rows,key){
    const errs=[],recover=[]; let missing=0,outside=0,wrong=0,visible=0,seen=0,back=null,hidden=false,returns=0;
    rows.forEach((row,i)=>{
      const f=data.frames[i],g=f.truth,p=row[key];
      if(!g) return;
      seen++;
      if(p) errs.push(dist(p,g));else missing++;
      if(g.visible===false){hidden=true;back=null;return;}
      visible++;
      if(hidden){back=f.t;returns++;hidden=false;}
      if(!p||!inside(p,g)){
        outside++;
        if(p&&f.distractors?.some(b=>inside(p,b))) wrong++;
      }
      else if(back!=null&&(key==='b2'||row.state==='TRACK')){recover.push(f.t-back);back=null;}
    });
    errs.sort((a,b)=>a-b);
    return {p95:errs[Math.ceil(.95*errs.length)-1]??null,missing,seen,visible,outside,wrong,returns,recovered:recover.length,
      ms:recover.length?recover.reduce((a,b)=>a+b,0)/recover.length:null};
  }
  return {run,tracker,metrics,validate,b2,qualify,center,observations};
})();
if(typeof module!=='undefined') module.exports=AF;
