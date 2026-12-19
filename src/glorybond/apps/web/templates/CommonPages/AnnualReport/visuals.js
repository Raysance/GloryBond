// Outlines from Ma Shan Zheng. The OFL and copyright are embedded in the single-file edition.
const pens={}
function brush(s,x,y,size,fill=ink,rot=0){
 ctx.save();ctx.translate(x,y);ctx.rotate(rot)
 if(Array.from(s).some(c=>!strokes[c])){
   txt(s,0,0,size*.91,fill,720,'left');ctx.restore();return
 }
 let u=0
 for(const c of s){
   let [em,asc,path]=strokes[c]
   let k=size/em
   ctx.save();ctx.translate(u,(asc-em*.5)*k);ctx.scale(k,-k);ctx.fillStyle=fill
   ctx.fill(pens[c]||(pens[c]=new Path2D(path)));ctx.restore();u+=size*.9
 }
 ctx.restore()
}
let valley,actualView,topLane=0
function terrain(p,i,cover=false){
 const camera=flight(p,i,S.turn,T,S.oldLane??i,S.blend??1,S.roamTime||0,S.liftFrom)
 actualView=camera
 const pic=valley&&valley(camera,W,H,T)
 actualView.live=!!pic
 if(pic){
   ctx.drawImage(pic,200-W/2,350-H/2,W,H)
   for(const at of crowns){
    const [x,y]=camera.project(at)
    if(x<200-W/2||x>200+W/2||y<350-H/2||y>350+H/2)continue
    const dz=at.slice(0,3).reduce((a,c,j)=>a+(camera.cam[j]-c)*camera.backDir[j],0)
    if(dz<8)continue
    const r=C((at[4]?1710:995)/dz,3,26)
    haze(x,y,r*1.2,r*1.38,at[3]?'#ff83577c':'#81f1ff99')
    star(x,y,r*(.21+.11*cos(T*2.18+at[0])),at[3]?'#fff8cfdd':'#e5ffffee')
   }

 }else if(A['f'+(cover?1:4+i)]){
   const movie=S.movie&&S.launch&&descent&&descent.readyState>=2
   const k=max(1,W/400,H/700)
   const orbit=!cover&&!S.launch&&i===ambientLane&&ambientFilm?.readyState>=2
   const source=movie?descent:orbit?ambientFilm:A['f'+((cover||S.movie&&S.launch&&S.flight<.34)?1:4+i)]
   ctx.drawImage(source,200-200*k,350-350*k,400*k,700*k)
 }else{
   horizon('honor',350,H,0)
 }
 let f=cover?1:max(1-smooth((p-coverTime)/.13),smooth((p-.77)/.16))
 const roaming=i===1&&!cover&&p>.84
 let left=200-W/2,top=350-H/2
 ctx.save()
 if(roaming)ctx.globalAlpha*=.56
 rect(left,top,W,240-top,fade('#dfedfa','#e6f6ff00',0,top,0,240))
 haze(66,72,315,250,'#fff8df98')
 for(let j=0;j<13;j++){
   let x=200+(.5*W+110)*sin(j*45.128+T*.062),y=80+420*(.5+.5*sin(14.9*j+T*.057))
   haze(x,y,171,24+10*(j%4),'#f7fffb29')
 }
 ctx.restore()
 if(f>0){
   ctx.save();ctx.globalAlpha*=f
   let yy=p<.64?391:roaming?387:369
   rect(left,yy,W,350+H/2-yy,fade('#f7f5ed00','#faf8ef',0,yy,0,p<.64?592:504))
   haze(290,603,460,158,'#dbedfbd9');ctx.restore()
 }
 // Petals are 3D billboards at varying depths, separate from the map surface.
 for(let j=0;j<37;j++){
   let y=(j*109+T*(11+j%5*5))%721-20,x=200+W*.53*sin(j*23.52+T*.15)
   let r=1.4+1.8*cos(.37*j)**2
   ctx.save();ctx.translate(x,y);ctx.rotate(T*.62+j*3)
   ctx.scale(.45+abs(sin(j+T)),.6);shape([[-r,0],[0,-r*.68],[r*1.7,0],[0,r*.62]],j%3?'#fff8d7cc':'#f7bc76cd');ctx.restore()
 }
}
function cover(){
 lead(()=>terrain(coverTime,topLane,true),200,328,0)
 lettering(0)
}
function lettering(u){
 const btm=350+H/2,q=u**2,ex=C((H-700)*.31,0,68),hero=D.sections[1].rows[0],s=D.summary
 lead(()=>{
  ctx.save()
  ctx.translate(200-q*138,184-q*715);ctx.rotate(-q*.21);ctx.scale(1+q*.79,1+q*.79);ctx.translate(-200,-184)
  spread(hero.icon,366,{focus:.416+ex*.00105,zoom:1.04,tone:.98})
  ctx.globalAlpha*=1-smooth(u/.53)
  icon('logo',81,86-ex*.82,106,null,.96)
  inkTitle(D.title,26,267,min(77,319/D.title.length),-.095)
  ctx.save()
  ctx.translate(38,332);ctx.rotate(-.088)
  if(A.player)avatar('player',17,0,15.5,true)
  darkText(()=>txt(D.gameName,A.player?45:0,-1,30,'#ffedbd',690,'left','Year',239))
  ctx.restore()
  shineAt(264,290,58,.76)
  ctx.restore()
 },200,201,1)
 copy(()=>{
  ctx.save();ctx.globalAlpha*=1-smooth(u/.66);ctx.translate(0,123*u)
  wash(384+ex*.63,535+ex*.63,'#faf9ea00','#f6f7ec');wash(535+ex*.63,btm,'#f6f7ec','#dbeaf7')
  haze(200,489+ex*.59,346,72,'#fffdf0f4')
  // Keep both mode descriptions and their tap areas above the guide link.
  const by=min(606+ex*.84,coverLimit-69),y=min(467+ex*.64,by-139)
  for(const side of [-1,1]){
   const start=200+side*92,end=200+side*162
   stroke([[start,y],[end,y]],fade('#a17c40cc','#a17c4000',start,y,end,y),.95)
   star(start,y,3.4,'#b79250')
  }
  txt('2026   ·   王者荣耀',200,y,16.5,royal,640)
  const values=[s.n,s.w,s.mvp],labels=['总场次','胜场','MVP']
  for(let j=0;j<3;j++){
    const x=76+j*124
    ctx.save()
    ctx.translate(0,(j-1)*u*36)
    timeNumber(values[j],x,y+58,34,ink)
    txt(labels[j],x,y+85,13.5,muted,555)
    ctx.restore()
  }
  const count=Object.keys(questions).length
  if(count)call('begin',110,by,164,'竞猜模式','quiz',true,'共 '+count+' 题，猜完再看战绩')
  call('direct',count?290:200,by,164,'浏览模式','direct',!count,count?'跳过答题，直接看战报':'查看完整战报')
  ctx.restore()
 },1)
 if(u>0&&u<1){
   const light=pulse(u)**2
   ctx.save();ctx.globalAlpha*=light
   haze(186,387-125*u,290,165,'#fff4ccef')
   shineAt(188,383-131*u,196)
   icon('rays',204,381-132*u,612,79,.96)
   ctx.restore()
 }
}
function lanes(){
 const i=S.pick,b=D.sections[2].rows[i],p=S.flight??1
 lead(()=>terrain(coverTime+(1-coverTime)*p,i,false),200,350,0)
 if(S.launch&&p<.205){lettering(smooth(p/.205));hits=[]}
 let z=smooth((p-.76)/.24)
 if(p<.87){
   ctx.save();ctx.globalAlpha*=smooth((p-.115)/.08)*(1-smooth((p-.57)/.17))
   haze(200,103,248,92,'#f9ffffde')
   txt((['今年你最常走中路','今年你最常玩游走','今年你最常走对抗路','今年你最常走发育路','今年你最常打野'][topLane]),200,108,21,ink,680)
   ctx.restore()
   if(p>.14&&p<.75){
     ctx.save();ctx.globalAlpha*=smooth((p-.14)/.1)*(1-smooth((p-.62)/.13))
     call('skip',200,608,128,'跳过','skip');ctx.restore()
   }
   if(p>.15){
     const u=(p-.15)/.72,[tx,ty]=actualView.project(actualView.look)
     const arc=t=>[tx+176*(1-t)*sin(9.2*t+2.2),ty+(1-t)*(430-349*t)-110*sin(PI*t)]
     comet(arc,u,.34+1.15*(1-u)**2,min(1,5*sin(PI*u)),true)
     if(u>.83)shineAt(tx,ty,150,pulse((u-.83)/.17))
   }
 }
 if(z>.02)copy(()=>{
   ctx.save();ctx.globalAlpha*=z;ctx.translate(0,14*(1-z))
   haze(i===1?106:138,108,i===1?199:265,145,'#fff9e9ee')
   brush(b.name,28,112,58,ink,-.08)
   statLine(171,[...metricParts(b.n,'局',28),[pct(b.n,D.summary.n),16,muted,560]],{x:35,align:'left'})
   ctx.globalAlpha*=smooth((p-.81)/.18)
   tabs(D.sections[2].rows.map(row=>row.name),488,i)
   if(b.n){
    statrow(['胜率','场均评分','MVP'],[pct(b.w,b.n),grade(b.score),metricParts(b.mvp,'次')],548)
    const f=b.favorites,most=f[0]
    if(b.name==='游走'&&b.mates)statLine(605,['和群友同队',...metricParts(b.mates,'局',18,ink,7)])
    else{
      const heroes=f.length>2?f.length+' 位英雄':f.map(h=>h.name).join('、')
      statLine(605,[f.length>1?'并列最多':'最常选',[heroes,16,ink,670,7,163],f.length>1?'各':null,...metricParts(most.n,'局',18,ink,5)])
    }
    modeLink('laneMatches',b.common,{lane:b.name},639,241,40)
   }else txt('今年还没打过这个位置。',200,578,16,muted,560)
   ctx.restore()
 },1)
}
function veil(){
 if(S.revealed?.[S.pick]){
    const u=revealPhase()
    if(S.uncoverMask&&u<1){
      const y=138+435*smooth(u),x=202-132*cos(PI*u)
      ctx.save()
      ctx.beginPath()
      ctx.moveTo(38,y+32);ctx.bezierCurveTo(111,y-62,248,y+55,362,y-38)
      ctx.lineTo(362,568);ctx.lineTo(38,568);ctx.closePath()
      ctx.clip();ctx.globalAlpha*=1-smooth((u-.69)/.3)
      ctx.drawImage(S.uncoverMask,40,143,320,423);ctx.restore()
      haze(200,y,209,49,'#94dcff88')
      shineAt(x,y,117,pulse(u))
    }
    return
 }
 if(S.mask)ctx.drawImage(S.mask,40,143,320,423)

}
