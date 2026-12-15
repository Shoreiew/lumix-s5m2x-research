'use strict';
// Offline reader for published detection snapshots. No hardware access.
const CameraAI=(()=>{
  const af=typeof module==='undefined'?AF:require('./engine');
  const scenes=typeof module==='undefined'?Scenes:require('./scenes');
  const size=0x204;
  const uint=(x,max=0xffffffff)=>Number.isInteger(x)&&x>=0&&x<=max;
  const inBox=(b,p)=>Math.abs(b.x-p.x)<=b.w/2&&Math.abs(b.y-p.y)<=b.h/2;
  function check(ok,msg){if(!ok)throw Error(msg);}
  const hex=bytes=>Array.from(bytes,v=>v.toString(16).padStart(2,'0')).join('');
  function decode(bytes,source='B'){
    if(typeof bytes==='string'){
      check(/^[a-f0-9]{1032}$/i.test(bytes),'发布块需要 1032 个十六进制字符');
      bytes=Uint8Array.from(bytes.match(/../g),x=>parseInt(x,16));
    }
    check(bytes instanceof Uint8Array&&bytes.byteLength===size,'每块长度应为 516 字节');
    check(source==='A'||source==='B','请选择 A 暂存块或 B 发布快照');
    const v=new DataView(bytes.buffer,bytes.byteOffset,size);
    const half=k=>v.getUint16(k,true),word=k=>v.getUint32(k,true);
    const seq=word(0),frameId=word(4),w=half(8),h=half(10),count=half(0x1ec),mode=word(0x1f0);
    check(w>0&&h>0&&w<=4096&&h<=4096&&count<=40,'AI 尺寸或 count 超出范围');
    const ready=source==='B'||bytes[0x200]===1,boxes=[];
    if(ready)for(let i=0;i<count;i++){
      const k=12+i*12,cls=bytes[k],x=half(k+2),y=half(k+4),r=half(k+6),d=half(k+8),score=bytes[k+10];
      if(cls<1||cls>17||score<1||score>100||r<=x||d<=y||r>w||d>h)continue;
      boxes.push({x:(x+r)/2,y:(y+d)/2,w:r-x,h:d-y,score,kind:`M${mode}/C${cls}`});
    }
    return {seq,frameId,w,h,count,mode,ready,boxes};
  }
  // Sidecar measurements use the same AI canvas and both identifiers.
  function prepare(raw){
    if(raw?.format!=='s5-ai204-v1'){
      af.validate(raw);return {...raw,frames:raw.frames.map(({ai,...f})=>f)};
    }
    const {width:W,height:H,source,frames}=raw;
    check(uint(W,32767)&&uint(H,32767)&&W&&H&&['A','B'].includes(source)&&Array.isArray(frames)&&frames.length>0&&frames.length<=30000,'AI 序列头无效');
    let prev=null,serial=0;
    const out=frames.map((f,i)=>{
      try{
        const d=decode(f.block,source);
        const area=f.viewport??raw.viewport;
        check(Array.isArray(area)&&area.length===4&&area.every(Number.isFinite),'请指定 AI 画布在回放图上的 viewport');
        const [left,top,width,height]=area;
        check(left>=0&&top>=0&&width>0&&height>0&&left+width<=W&&top+height<=H,'viewport 越界');
        const sx=width/d.w,sy=height/d.h;
        const map=b=>({...b,x:left+b.x*sx,y:top+b.y*sy,w:b.w*sx,h:b.h*sy});
        const delta=prev?(d.seq-prev.seq)>>>0:1;
        const fresh=d.ready&&delta>0&&delta<0x80000000&&(!prev||f.captured>prev.captured);
        const reset=!!(fresh&&prev&&prev.mode!==d.mode);
        const why=!d.ready?'A 未就绪':!fresh?'缓存或乱序':!d.count?'空发布':!d.boxes.length?'无有效框':'新发布';
        if(fresh){serial++;prev={seq:d.seq,mode:d.mode,captured:f.captured};}
        const boxes=fresh?d.boxes.map(map):[];
        const ai={seq:d.seq,frameId:d.frameId,mode:d.mode,count:d.count,w:d.w,h:d.h,why,reset,source,faces:[],choice:null};
        const sync=o=>fresh&&o&&o.seq===d.seq&&o.frameId===d.frameId;
        const sel=f.selection;
        if(sync(sel)&&uint(sel.col,12)&&uint(sel.row,4)&&uint(sel.score,100)&&sel.score>0&&[sel.baseX,sel.baseY,sel.dx,sel.dy].every(Number.isFinite)&&sel.dx>0&&sel.dy>0){
          // A calibrated transform is required. 13x5 is not a full-screen box raster.
          const x=sel.baseX+(sel.col-6)*sel.dx,y=sel.baseY+(sel.row-2)*sel.dy;
          if(x>=0&&x<=d.w&&y>=0&&y<=d.h)ai.choice={x:left+x*sx,y:top+y*sy,score:sel.score};
        }
        if(sync(f.parts)&&Array.isArray(f.parts.faces)){
          check(f.parts.faces.length<=40,'人脸观测过多');
          for(const b of f.parts.faces){
            if(!b||![b.x,b.y,b.w,b.h].every(Number.isFinite)||b.w<=0||b.h<=0||b.x-b.w/2<0||b.y-b.h/2<0||b.x+b.w/2>d.w||b.y+b.h/2>d.h||!uint(b.score,100)||b.score<50)continue;
            const face=map({x:b.x,y:b.y,w:b.w,h:b.h,score:b.score});
            const eye=b.eye;
            if(eye&&eye.valid===true&&Number.isFinite(eye.x)&&Number.isFinite(eye.y)&&inBox(b,eye))face.eye={x:left+eye.x*sx,y:top+eye.y*sy};
            ai.faces.push(face);
          }
        }
        const {t,captured,frame,pd,truth,distractors,manual,video}=f;
        return {t,captured,frame,pd,truth,distractors,manual,video,ai,seq:serial,count:boxes.length,boxes};
      }catch(e){throw Error(`第 ${i+1} 帧 · ${e.message}`);}
    });
    return af.validate({width:W,height:H,frames:out});
  }
  function preference(f,boxes,threshold){
    const p=f.ai.choice;
    if(!p||p.score<threshold)return;
    const hit=boxes.filter(b=>b.score>=threshold&&inBox(b,p));
    if(hit.length===1)return hit[0];
  }
  function focus(f,r,W,H){
    const b=r.observed;
    r.focus=r.v3;r.part=r.v3?'预测':'等待';
    if(!b)return;
    r.part='主体';
    const faces=f.ai.faces.filter(q=>inBox(b,q)&&q.w<=b.w&&q.h<=b.h);
    if(!faces.length)return;
    const face=faces[0];
    if(faces.length!==1||f.boxes.filter(o=>inBox(o,face)).length!==1){r.part='归属不明 · 主体';return;}
    const eye=face.eye&&inBox(b,face.eye)&&f.boxes.filter(o=>inBox(o,face.eye)).length===1?face.eye:null;
    const part=eye??face;
    const x=r.v3.x+(part.x-b.x)*r.v3.w/b.w,y=r.v3.y+(part.y-b.y)*r.v3.h/b.h;
    if(x<0||x>W||y<0||y>H)return;
    r.part=eye?'眼位':'人脸';
    const scale=eye ? 0.3 : 1;
    r.focus={x,y,w:face.w*r.v3.w/b.w*scale,h:face.h*r.v3.h/b.h*scale};
    r.pd=af.qualify(f,{state:'TRACK',box:r.focus},W,H);
  }
  function fromBinary(bytes,hz){
    check(bytes.length>0&&bytes.length%size===0&&bytes.length<=size*30000&&Number.isFinite(hz)&&hz>0,'需要连续的 516 字节 B 快照，最多 30000 块');
    const {w:width,h:height}=decode(bytes.subarray(0,size));
    return {format:'s5-ai204-v1',source:'B',width,height,viewport:[0,0,width,height],assumedHz:hz,
      frames:Array.from({length:bytes.length/size},(_,i)=>({t:i*1000/hz,captured:i*1000/hz,block:hex(bytes.subarray(i*size,(i+1)*size))}))};
  }
  function demo(hz=30,scene=0,seed=538){
    const d=scenes.make(scene,hz,seed),w=320,h=240;
    const frames=d.frames.map(f=>{
      const bytes=new Uint8Array(size),v=new DataView(bytes.buffer),faces=[];
      const seq=f.seq+100,frameId=f.seq+400;
      v.setUint32(0,seq,true);v.setUint32(4,frameId,true);v.setUint16(8,w,true);v.setUint16(10,h,true);
      v.setUint16(0x1ec,f.count,true);v.setUint32(0x1f0,2,true);bytes[0x1f4]=1;
      f.boxes.forEach((b,i)=>{
        const k=12+i*12,x=b.x/4,y=b.y/3,bw=b.w/4,bh=b.h/3;
        bytes[k]=1;bytes[k+10]=b.score;
        [x-bw/2,y-bh/2,x+bw/2,y+bh/2].forEach((z,j)=>v.setUint16(k+2+j*2,Math.round(z),true));
        if(f.t<4100||f.t>=4800)faces.push({x,y:y-bh*.25,w:bw*.44,h:bh*.3,score:85,eye:{x:x-bw*.09,y:y-bh*.28,valid:f.t<1400||f.t>=2100}});
      });
      const {t,captured,frame,pd,truth,distractors,manual}=f;
      const pick=af.observations(f)[0];
      const selection=pick?{seq,frameId,baseX:160,baseY:120,dx:320/13,dy:48,col:Math.floor(pick.x*13/d.width),row:Math.floor(pick.y*5/d.height),score:70}:undefined;
      return {t,captured,frame,pd,truth,distractors,manual,block:hex(bytes),parts:{seq,frameId,faces},selection};
    });
    return {format:'s5-ai204-v1',source:'B',width:d.width,height:d.height,viewport:[0,0,d.width,d.height],frames};
  }
  return {decode,prepare,preference,focus,fromBinary,demo};
})();
if(typeof module!=='undefined')module.exports=CameraAI;
