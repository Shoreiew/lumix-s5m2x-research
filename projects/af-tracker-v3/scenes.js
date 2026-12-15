'use strict';
const Scenes=(()=>{
  const names=['双人交叉','移动遮挡','长时丢失','高速折返','重复与延迟帧','手动换人','低光漏检','覆盖与光圈门','静止微抖'];
  function make(scene=0,fps=30,seed=538){
    let s=seed>>>0;
    const rand=()=>((s=(Math.imul(1664525,s)+1013904223)>>>0)/4294967296);
    const frames=[],width=1280,height=720;
    const map=Array.from({length:779},(_,j)=>j%41<2||j%41>38||j<41||j>=738?'0':'1').join('');
    const box=(x,y,w,h)=>({x,y,w,h});
    let pause=null;
    for(let i=0;i<fps*6;i++){
      const t=1000*i/fps,u=t/6000;
      let a=box(180+900*u,346+Math.sin(u*6)*30,120,214);
      let b=box(1110-900*u,392-22*Math.sin(u*5),140,239);
      let visible=true,second=scene===0||scene===1||scene===2||scene===5;
      if(scene===1||scene===2){
        b=box(950-150*u,483,158,260);
        visible=t<2350||t>=(scene===1?2620:3200);
      }
      if(scene===3) a=box(170+940*(1-Math.abs((u*4)%2-1)),380+Math.sin(12*u)*47,95,165);
      if(scene===5){a.x=210+280*u;b.x=1030-280*u;}
      if(scene===8) a=box(640,360,126,210);
      const noise=scene===6?17:scene===8?12:5;
      function detect(src,score){
        return {x:Math.round(src.x+(rand()-.5)*2*noise),y:Math.round(src.y+(rand()-.5)*2*noise),w:Math.round(src.w*(.98+.04*rand())),h:Math.round(src.h*(.98+.04*rand())),score:Math.round(score),kind:'person'};
      }
      let boxes=[];
      if(visible&&(scene!==6||rand()>.22))boxes.push(detect(a,scene===6?8+rand()*60:75+rand()*14));
      if(second) boxes.push(detect(b,scene===0&&t>1250&&t<4350?91+rand()*7:55+rand()*13));
      if(rand()<.5)boxes.reverse();
      let seq=i,captured=t;
      if(scene===4){
        if(t>=1700&&t<2220){
          pause??=frames[i-1]; ({seq,captured,boxes}=pause);
        }
        if(t>=3500&&t<4050){const prior=frames[i-Math.round(fps*.2)];captured=t-200;boxes=prior.boxes;}
      }
      const count=boxes.length,switched=scene===5&&t>=3000;
      const pd={frame:i,gate:0,supported:true,pas:[1,1,39,17],map};
      if(scene===7){
        if(t>=1000&&t<2000)pd.gate=2;
        if(t>=2000&&t<3000)pd.map='0'.repeat(779);
        if(t>=3000&&t<4000)pd.frame--;
        if(t>=4000&&t<5000)pd.supported=false;
      }
      const f={t,frame:i,seq,captured,count,boxes,pd,video:true,truth:{...(switched?b:a),visible},distractors:second?[switched?a:b]:[]};
      if(scene===5&&i===fps*3)f.manual={x:b.x,y:b.y};
      frames.push(f);
    }
    return {width,height,frames};
  }
  return {make,names};
})();
if(typeof module!=='undefined') module.exports=Scenes;
