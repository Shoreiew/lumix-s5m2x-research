'use strict';
const Stability=(()=>{
  const af=typeof module==='undefined'?AF:require('./engine');
  // Estimate net motion from two time windows. Bound the history for dense streams.
  function motion(){
    let history=[],still=false;
    return function update(b,t,reset){
      if(reset){history=[];still=false;}
      history.push({x:b.x,y:b.y,t});
      while(history.length>80||history[0].t<t-460)history.shift();
      if(history.length<6||t-history[0].t<240)return still=false;
      const mid=(t+history[0].t)/2;
      const older=history.filter(v=>v.t<mid),recent=history.slice(older.length);
      if(Math.min(older.length,recent.length)<2)return still=false;
      const avg=(list,k)=>list.reduce((sum,v)=>sum+v[k],0)/list.length;
      const drift=Math.hypot(...['x','y'].map(k=>avg(recent,k)-avg(older,k)));
      const scale=Math.min(b.w,b.h);
      if(Math.hypot(b.x-avg(older,'x'),b.y-avg(older,'y'))>.18*scale)return still=false;
      const noise=Math.sqrt(history.reduce((sum,v,i)=>i?sum+(v.x-history[i-1].x)**2+(v.y-history[i-1].y)**2:0,0)/(history.length-1));
      still=drift<Math.min(scale*(still ? .105 : .08),Math.max(.012*scale,noise*(still ? .95 : .72)));
      return still;
    };
  }
  // Only smooth the offset inside a moving subject. Expired features are never
  // reported as fresh eye/face measurements and predictions cannot qualify PD.
  function transition(W,H,time){
    let prev=null;
    return (f,row)=>{
      const b=row.v3,goal=row.focus;
      if(!b||!goal){prev=null;return;}
      const want={x:(goal.x-b.x)/b.w,y:(goal.y-b.y)/b.h};
      const dt=f.t-(prev?.t??f.t);
      const reset=!prev||prev.session!==row.session||f.manual||f.ai?.reset||dt>250;
      let x=want.x,y=want.y;
      if(!reset&&time>0){
        const dx=want.x-prev.x,dy=want.y-prev.y;
        const length=Math.hypot(dx,dy);
        const gain=Math.min(1,.30*dt/(time*Math.max(.00001,length)));
        x=prev.x+gain*dx;y=prev.y+gain*dy;
        if(gain<1){
          row.transition=true;
          row.focus={...goal,x:Math.max(0,Math.min(W,b.x+x*b.w)),y:Math.max(0,Math.min(H,b.y+y*b.h))};
          row.pd=af.qualify(f,{state:row.state,box:row.focus},W,H);
        }
      }
      prev={x,y,t:f.t,session:row.session};
    };
  }
  function stats(rows,frames){
    let peak=-1,at=0,first=null;
    rows.forEach((row,i)=>{
      if(row.state==='TRACK'&&first===null)first=row.t-rows[0].t;
      const p=row.focus??row.v3,prior=rows[i-1],q=prior?.focus??prior?.v3;
      if(!p||!q||row.session!==prior.session||frames[i].ai?.reset||frames[i].manual)return;
      row.focusStep=Math.hypot(p.x-q.x,p.y-q.y);
      if(row.focusStep>peak){peak=row.focusStep;at=i;}
    });
    return {peak,at,first};
  }
  return {motion,transition,stats};
})();
if(typeof module!=='undefined')module.exports=Stability;
