// A full-bleed keepsake. The exported composition has no page controls.
function printHeight(){
 return D.sections[3].n?956:796
}
function printHeader(s,lane){
 const best=D.sections[1].rows[0]
 ctx.save()
 ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(400,0);ctx.lineTo(400,289)
 ctx.quadraticCurveTo(282,332,0,304);ctx.closePath();ctx.clip()
 rect(0,0,400,330,'#132642')
 printAt(best.icon,0,0,400,327,.701,.439,1.04)
 rect(0,0,400,330,fade('#081932eb','#08193200',5,0,282,0))
 wash(0,85,'#071228a8','#07132800')
 wash(147,321,'#08193100','#07172c')
 rect(0,227,400,99,fade('#07173100','#07162ccc',0,227,0,270))
 glints(193,60,211,160,11)
 const hasPhoto=!!A.player
 if(hasPhoto)avatar('player',47,43,16,true)
 darkText(()=>{
  txt(D.gameName,hasPhoto?75:29,43,17.3,'#fff8e6',680,'left','Year',211)
  icon('logo',327,43,90)
  txt(D.year+'   年 度 战 绩',28,97,14,'#f3d79d',610,'left')
  const z=s.n>=1000?56:70
  ctx.font='700 '+z+'px Georgia, Year'
  const w=ctx.measureText(String(s.n)).width
  timeNumber(s.n,25,153,z,'#fff6df','left',700)
  txt('局',32+w,171,18.5,'#ffe1a9',630,'left')
  txt(s.w+' 胜   ·   '+ratio(s.w,s.n)+' 胜率',29,210,16.2,'#fff7e5',625,'left')
  stroke([[28,239],[372,239]],'#f6e5c26e',.66)
  const items=[['出战',s.days+' 天'],[lane.n?lane.name:'英雄',lane.n?lane.n+' 局':s.heroes+' 位'],['MVP',s.mvp+' 次'],['最长连胜',D.sections[6].run.length+' 局']]
  items.forEach(([label,value],i)=>{
   const x=67+i*89
   txt(value,x,263,18.8,'#fff1cc',700)
   txt(label,x,288,12,'#d4e1f3',515)
  })
 })
 ctx.restore()
 ctx.beginPath();ctx.moveTo(0,307);ctx.quadraticCurveTo(282,335,400,292)
 ctx.strokeStyle='#d6ad70';ctx.lineWidth=1.35;ctx.stroke()
}
function heroGallery(y,rows){
 const top=rows.slice(0,3),n=top.length,dx=352/n
 txt('常用英雄',26,y,19,ink,710,'left')
 txt('共 '+D.summary.heroes+' 位',373,y,13.2,muted,585,'right')
 top.forEach((r,i)=>{
   const x=24+dx*(i+.5),w=dx-5,h=133,cy=y+90
   ctx.save();ctx.translate(x,cy)
   const clip=[[-w/2+5,-h/2],[w/2+4,-h/2],[w/2-5,h/2-6],[-w/2-4,h/2]]
   shape(clip,'#193652');ctx.clip()
   printAt(r.icon,-w*.5-7,-h*.5,w+14,h,.50,.345,1.06)
   rect(-w/2-7,-h/2,w+14,h,fade('#0e1d3800','#081629ef',0,2,0,h/2-7))
   darkText(()=>txt(fullName(r.name),-3,41,15.5,'#fff4ce',665,'center','Year',w-10))
   ctx.restore()
   txt(r.n+' 局',x-3,y+177,16,ink,690)
   txt(ratio(r.w,r.n)+' 胜率',x-3,y+200,12.5,muted,570)
 })
}
function printTeam(y,a){
 const rows=a.rows.slice(0,3),dx=354/rows.length
 txt('常搭档',26,y,19,ink,710,'left')
 txt('和群友打了 '+D.summary.mates+' 局',373,y,13.2,muted,590,'right')
 rows.forEach((r,j)=>{
   const x=23+dx*(j+.5)
   if(j)stroke([[x-dx*.5,y+37],[x-dx*.5,y+109]],'#7295b852',.75)
   txt(printedMates[j]||'队友 '+(j+1),x,y+42,15.8,ink,665,'center','Year',dx-12)
   timeNumber(r.n,x-5,y+75,28.5,royal,'center',665)
   txt('局',x+String(r.n).length*8+4,y+79,12.6,muted,575,'left')
   txt('一起打了 '+r.days+' 天',x,y+105,12,muted,540,'center','Year',dx-9)
 })
}
function printCode(bottom){
 if(!sharing)return
 // Integer pixels per square, including the untouched four-module quiet zone.
 const rows=sharing.matrix,scale=ctx.canvas.width/400,step=max(1,round(74*scale/rows.length))
 const size=rows.length*step,x=round(342*scale-size/2),y=round((bottom-65)*scale-size/2)
 ctx.save();ctx.setTransform(1,0,0,1,0,0)
 rect(x-3,y-3,size+6,size+6,'#d8b783')
 rect(x,y,size,size,'#ffffff')
 ctx.fillStyle='#091e38'
 rows.forEach((row,j)=>{
   for(let i=0;i<row.length;i++)if(row[i]==='1')ctx.fillRect(x+i*step,y+j*step,step,step)
 })
 ctx.restore()
}
function printHighlight(bottom,h){
 const y=bottom-136
 ctx.save()
 ctx.beginPath();ctx.moveTo(0,y+12);ctx.bezierCurveTo(150,y-16,281,y+28,400,y-9)
 ctx.lineTo(400,bottom);ctx.lineTo(0,bottom);ctx.closePath();ctx.clip()
 rect(0,y-20,400,174,'#172f51')
 if(sharing){
  printAt(h.icon,35,y-11,304,152,.679,.416,1.07)
  rect(265,y-20,135,174,fade('#14274a00','#102744',265,0,327,0))
 }else printAt(h.icon,73,y-11,340,152,.676,.416,1.08)
 rect(0,y-20,400,174,fade('#0f2240','#0f224000',122,0,271,0))
 rect(0,bottom-47,400,47,fade('#0a193500','#0c2543d6',0,bottom-47,0,bottom))
 darkText(()=>{
  txt(h.label+'   ·   '+fullName(h.name),29,y+36,14,'#ffe4a3',600,'left','Year',210)
  timeNumber(h.field==='score'?grade(h.score,1):h.k+' 杀',26,y+73,37,'#fff3cf','left')
  txt([h.k,h.d,h.a].join(' / '),132,y+76,16,'#fff9e7',645,'left')
  txt(roundLabel(h),29,y+111,13.5,'#d9e9fc',585,'left','Year',240)
 })
 ctx.restore()
}
function poster(c){
 const old=[ctx,W,H,T,S,hits,stagger,journey]
 ctx=c;W=400;H=700;T=.62;S={page:9,turn:0};hits=[];stagger=1;journey=null
 ctx.save()
 try{
  const height=printHeight(),s=D.summary,chap=D.sections,a=chap[3]
  ctx.lineJoin='round';ctx.lineCap='round'
  rect(0,0,400,height,fade('#e3f3ff','#fdf9ee',0,265,0,height))
  horizon('honor',558,852,-.09,.16)
  rect(0,295,400,height-295,fade('#e5f3fb8c','#fffcf6e0',0,318,0,height-130))
  haze(61,520,340,388,'#fffefaab')
  printHeader(s,chap[2].rows[D.primary])
  if(D.quote)verse(358,28)
  else txt(D.year+'  ·  '+D.title,200,370,25,ink,650)
  heroGallery(451,chap[1].rows)
  if(a.n)printTeam(691,a)
  printHighlight(height,chap[7].rows[0])
  printCode(height)
 }finally{ctx.restore();[ctx,W,H,T,S,hits,stagger,journey]=old}
}
