// 400 × 700 portrait stage. Camera space has +Z toward the viewer.
const TAU=Math.PI*2, {sin,cos,sqrt,pow,abs,PI,max,min,floor,round}=Math;
const ink='#122f52', royal='#18508b', muted='#456384', teal='#007970', gold='#966122', line='#a4bfd1', white='#ffffff', ice='#4d91e9';
const C=(v,a,b)=>max(a,min(b,v)), mix=(a,b,t)=>a+(b-a)*t, pct=(w,n)=>(100*w/n+1e-8).toFixed(1)+'%',two=n=>String(n).padStart(2,'0');
let ctx,S,D,A,T,W,H,hits=[]
function grade(value,n=2){return value==null?'—':value.toFixed(n)}
function ratio(w,n){return n?(w/n*100).toFixed(2)+'%':'—'}
function periodLabel(sec){
 const minutes=floor(sec/60),h=floor(minutes/60)
 return (h?h+' 小时 ':'')+(minutes%60)+' 分钟'
}
function fullName(b){return (b||'').replace('元流之子(','元流·').replace(')','')}
;
function shape(pts,fill,edge,width=1,closed=true){
 ctx.beginPath();pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));if(closed)ctx.closePath();
 if(fill){ctx.fillStyle=fill;ctx.fill()}if(edge){ctx.lineWidth=width;ctx.strokeStyle=edge;ctx.stroke()}
}
function stroke(p,c,w=1){shape(p,null,c,w,false)}
function circle(x,y,r,fill,edge,w=1){ctx.beginPath();ctx.arc(x,y,r,0,TAU);if(fill){ctx.fillStyle=fill;ctx.fill()}if(edge){ctx.strokeStyle=edge;ctx.lineWidth=w;ctx.stroke()}}
function rect(x,y,w,h,c){ctx.fillStyle=c;ctx.fillRect(x,y,w,h)}
function fade(a,b,x,y,X,Y){let g=ctx.createLinearGradient(x,y,X,Y);g.addColorStop(0,a);g.addColorStop(1,b);return g}
function haze(x,y,r,h,c){ctx.save();ctx.translate(x,y);ctx.scale(1,h/r);const g=ctx.createRadialGradient(0,0,0,0,0,r);g.addColorStop(0,c);g.addColorStop(1,c.slice(0,7)+'00');circle(0,0,r,g);ctx.restore()}
function star(x,y,r,c){shape([[x,y-r*1.35],[x+.19*r,y-.19*r],[x+r,y],[x+.19*r,y+.19*r],[x,y+1.35*r],[x-.19*r,y+.19*r],[x-r,y],[x-.19*r,y-.19*r]],c)}
function txt(s,x,y,z=16,col=ink,weight=500,align='center',family='Year',lim=380){
 if(stagger<1){
   const t=ease(C((stagger-C((y-48)/1350,0,.46))/.53,0,1))
   if(!t)return
   ctx.save();ctx.globalAlpha*=t;y+=(1-t)*22*(S.direction||1)
 }
 ctx.font=weight+' '+z+'px '+family+', "PingFang SC", "Microsoft YaHei",sans-serif';ctx.fillStyle=col;ctx.textAlign=align;ctx.textBaseline='middle';ctx.fillText(String(s),x,y,lim)
 if(stagger<1)ctx.restore()
}
function num(n,x,y,z=60,c=royal,align='center',w=700){txt(n,x,y,z,c,w,align,'Year')}
function rule(y,x1=32,x2=368){stroke([[x1,y],[x2,y]],fade('#88a3c500','#88a3c5ae',x1,y,200,y));stroke([[200,y],[x2,y]],fade('#88a3c5ae','#88a3c500',200,y,x2,y));star(200,y,4,'#bf9350')}
function label(title,y=60){
 const w=title.length*15+16;txt(title,200,y,14,gold,650)
 for(const d of [-1,1])icon('chapter',200+d*(w*.5+31),y,-d*62,10)
}
function avatar(id,x,y,r,sel=false,key){
 const k=pressure(key)
 y+=k*3;r*=1-.09*k
 haze(x,y+r*.84,r*1.48,r*.44,'#153a5855')
 circle(x,y+2-k,r+3,sel?'#88612e':'#56768e')

 const img=A[id];circle(x,y,r+3,'#ffffffbf',sel?'#c89144':'#9dbbce',sel?1.8:.7)
 if(!img)return;ctx.save();circle(x,y,r,white);ctx.clip();ctx.drawImage(img,x-r,y-r,r*2,r*2);ctx.restore()
}
function stop(id,x,y,w,h,title,val){hits.push({id,x:x-w/2,y:y-h/2,w,h,title,val})}
function icon(name,x,y,w,h,alpha=1,angle=0){
 const a=A[name]
 if(!a)return false
 ctx.save();ctx.translate(x,y)
 if(['starFX','gleam','rays','shine'].includes(name))ctx.globalCompositeOperation='screen'
 if(angle)ctx.rotate(angle)
 ctx.globalAlpha*=alpha
 if(w<0)ctx.scale(-1,1)
 const dx=abs(w),dy=h||dx*a.height/a.width
 ctx.drawImage(a,-dx/2,-dy/2,dx,dy)
 ctx.restore();return true
}
function clientButton(key,x,y,w,h){
 const a=A[key]
 if(!a){rect(x-w/2,y-h/2,w,h,key.startsWith('amber')?'#ab884b':'#245891');return}
 // Native corner radii and cloud motifs, only the center stretches.
 const [l,r]=({amber:[48,58],blue:[48,58],amber2:[25,29],blue2:[26,28]})[key]
 const ratio=min(h/a.height,w/(l+r+1)),L=l*ratio,R=r*ratio,B=5*ratio
 const sx=[0,l,a.width-r,a.width],sy=[0,5,a.height-5,a.height]
 const X=[-w/2,-w/2+L,w/2-R,w/2],Y=[-h/2,-h/2+B,h/2-B,h/2]
 ctx.save();ctx.translate(x,y)
 for(let i=0;i<3;i++)for(let j=0;j<3;j++){
   ctx.drawImage(a,sx[i],sy[j],sx[i+1]-sx[i],sy[j+1]-sy[j],X[i],Y[j],X[i+1]-X[i]+(i<2?.44:0),Y[j+1]-Y[j]+(j<2?.44:0))
 }
 ctx.restore()
}
function call(id,x,y,w,title,val,primary=false,hint=''){
 if(id==='skip'){
  ctx.save();ctx.shadowColor='#092b54';ctx.shadowBlur=7
  icon('navSkip',x+24,y,31);txt(title,x-12,y,14,white,400,'center','ClientButton, Year');ctx.restore()
  stop(id,x,y,95,46,title,val);return
 }
 const p=pressure(id),drop=p*3.9,hero=id==='begin'||id==='direct'
 const h=hero?51:43,n=hero?(primary?'amber':'blue'):primary?'amber2':'blue2'
 ctx.save();ctx.translate(x,y)
 haze(0,h*.46,w*.71,27,'#1037646b')
 clientButton(n,0,4.4,w,h)
 ctx.save();ctx.globalCompositeOperation='source-atop';rect(-w/2+2,h/2-3,w-4,7,'#0923437a');ctx.restore()
 ctx.translate(0,drop);clientButton(n,0,0,w,h)
 if(hero||primary){
  icon('shine',0,h*.22,w*.81,26,.62)
  icon('starFX',(.38*w)*sin(.77*T),-h*.48,27,27,.32+.45*cos(.82*T)**2)
 }
 if(p>0)rect(-w/2+3,-h/2+2,w-6,h-4,'#07204c2a')
 ctx.shadowColor=primary?'#6e421c':'#072750';ctx.shadowBlur=0;ctx.shadowOffsetY=1.2
 txt(title,0,0,hero?20:16.5,primary?'#fffbdf':'#edf9ff',400,'center','ClientButton, Year',w-13)
 ctx.restore()
 if(hint)txt(hint,x,y+h/2+24,13,'#375676',565,'center','Year',w)
 const extra=hint?34:0
 stop(id,x,y+extra/2,w,h+6+extra,hint?title+'，'+hint:title,val)
}
function tabs(labels,y,act,id='pick',start=24,w=352){
 const dx=w/labels.length,branch=labels.length===5
 labels.forEach((v,i)=>{
   const x=start+dx*(i+.5),on=i===act,p=pressure(id+i)
   ctx.save();ctx.translate(x,y+p*2.85)
   if(branch){
     const size=(on?44:34)*(1-p*.086)
     if(on)haze(0,-5,39,32,'#547cc7a3')
     icon((on?'laneOn':'lane')+i,0,-11,size)
     if(on)icon('rays',0,10,62,13,.94)
     txt(v,0,22,13.6,on?royal:muted,400,'center','ClientButton, Year',dx-6)
   }else{
     clientButton(on?'amber2':'blue2',0,0,dx-4,38)
     ctx.shadowColor=on?'#563609':'#082442';ctx.shadowOffsetY=1.3
     txt(v,0,0,14.7,on?'#fff4d8':'#e8f6ff',400,'center','ClientButton, Year')
   }
   ctx.restore()
   stop(id+i,x,y,dx,branch?67:44,v,[id,i])
 })
}
// Measure the complete line before painting. Labels can give way to long names
// without squeezing every number into the same style as its surrounding text.
function statLine(y,parts,{x=200,limit=350,gap=10,color=muted,size=14,align='center'}={}){
 const runs=parts.filter(Boolean).map((part,i)=>{
   const [value,z=size,tint=color,weight=520,space=gap,bound=limit]=Array.isArray(part)?part:[part]
   ctx.font=weight+' '+z+'px Year, "PingFang SC", "Microsoft YaHei", sans-serif'
   return {value,z,tint,weight,pad:i?space:0,w:min(bound,ctx.measureText(String(value)).width)}
 })
 const width=runs.reduce((sum,p)=>sum+p.w+p.pad,0)
 if(!width)return
 const k=min(1,limit/width),height=max(...runs.map(p=>p.z))
 let left=x-(align==='left'?0:align==='right'?width*k:width*k*.5)
 for(const p of runs){
   left+=k*p.pad
   txt(p.value,left,y+(height-p.z)*.22,p.z*k,p.tint,p.weight,'left','Year',p.w*k)
   left+=k*p.w
 }
}
function metricParts(value,label,z=22,color=ink,space=13){
 const small=max(12.5,min(15,z*.53))
 return [[value,z,color,680,space],[label,small,color===ink?muted:color,510,4]]
}
function winLossParts(n,w,z=22){
 return [...metricParts(w,'胜',z,ink,21),...metricParts(n-w,'负',z,ink,14)]
}
function recordLine(y,label,n,w,z=32,limit=346){
 statLine(y,[label,...metricParts(n,'局',z,ink,8),...winLossParts(n,w,round(z*.7))],{limit})
}
function statrow(labels,values,y,x=21,w=358){
 const dx=w/labels.length;values.forEach((v,i)=>{let cx=x+(i+.5)*dx
 if(i)stroke([[x+i*dx,y-9],[x+i*dx,y+29]],'#7696ab60',.8)
 if(Array.isArray(v))statLine(y,v,{x:cx,limit:dx-8})
 else txt(v,cx,y,22,ink,700,'center','Year',dx-5)
 txt(labels[i],cx,y+26,12.5,muted,500)})
}
function ease(x){return 1-pow(1-C(x,0,1),3)}
function pulse(x){return sin(PI*C(x,0,1))}
function wash(y0,y1,c0,c1){rect(200-W/2,y0,W,y1-y0,fade(c0,c1,0,y0,0,y1))}
function timeNumber(value,x,y,size,color=ink,side='center',weight=660){
 txt(value,x,y,size,color,weight,side,'Georgia, Year')
}
function chapterLine(title,y=84,night=false){
 const n=title.length*15+14
 txt(title,200,y,14.5,night?'#ffe5ac':'#785329',620)
 for(let i of [-1,1])icon('chapter',200+i*(n/2+33),y,-i*63,10,.96)
}
function shineAt(x,y,r,opacity=1){
 ctx.save();ctx.globalAlpha*=opacity
 haze(x,y,r,r*.78,'#f9e6a955')
 icon('gleam',x,y,r*2.64,r*.66,.73)
 icon('starFX',x,y,r*.78,r*.78,.94)
 ctx.restore()
}
function horizon(key,y,targetH,x,opacity=1){
 let image=A[key];if(!image)return
 let w=targetH*image.width/image.height
 const xc=200+C(x,-1,1)*max(0,(w-W)*.5)
 if(w<W)targetH*=W/w
 icon(key,xc,y,max(w,W+.5),targetH,opacity)
}
function skyArt(page,t){
 const dark=page===2,main=page===0||page===4,finish=page===9
 const top=350-H*.5,btm=350+H*.5
 if(main){rect(200-W/2,top,W,H,'#e4f1ee');return}
 const offset=sin(t*.046+page)
 if(dark){
  rect(200-W/2,top,W,H,'#0d1b3b')
  horizon('space',350,H+5+abs(top)*.5,offset*.64,.87)
  horizon('night',350,H+24,.32,.29)
  wash(349,btm,'#091c4800','#0b1f3cd9')
  haze(226,324,327,304,'#5a9bdf44')
 }else{
  const skyHeights=[0,378,0,458,0,427,424,387,426,417,407,401,425]
  const cy=skyHeights[page]
  rect(200-W/2,top,W,H,'#e3eef5')
  if(page===3||page===7||page===6||page===10||page===11||finish){
   horizon('honor',cy,max(726,H+240),-.12+.11*offset,.91)
  }else horizon('dawn',cy,max(752,H+168),.18*offset,.94)
  if(page===5||page===1||page===8||page===12)horizon('islands',498,max(642,H+48),-.24+.36*offset,.28)
  const warms=[1,3,6,8].includes(page)
  wash(top,337,warms?'#fff3deeb':'#f8f8eef2','#f8f9ef00')
  wash(320,btm,warms?'#faf4e500':'#e6f4fc00',warms?'#f8ede3':'#d9edf6')
  const opacity=page===3?.46:page===9?.22:.48
  ctx.save();ctx.globalAlpha*=opacity
  haze(200,194,418,242,'#fffaf8');ctx.restore()
  horizon('cloud',611+.18*(btm-700),441+abs(btm-700),.35*offset,.34)
  wash(338,552,'#eff8fd00','#ecf5f9ee')
  wash(552,btm,'#ecf5f9ee','#e0edf7c4')
  haze(146,582,336,182,'#fffdf3c9')
  haze(13+sin(.11*t)*35,175,195,211,'#ffebbc69')
  if(finish)haze(200,310,282,238,'#fffef58a')
 }
}
function skyLights(page,t){
 const btm=350+H*.5,dark=page===2
 for(let j=0;j<48;j++){
   let x=200+W*.51*sin(j*27.13+.037*t),y=btm-(((j*83.12+5*t*(1+.18*(j%4)))%H)+H)%H
   let r=(.51+.99*(1+sin(t*1.12+j*23)))*(j%6===0?1.76:.8)
   star(x,y,r,j%3?'#fffff6d4':dark?'#ecd596d6':'#ffeda7cd')
 }
}
// Missing data and settled ties never create a forced-choice question.
function waiting(page=S.page){return pendingQuestion(page)!=null}
function firstMatch(){
 const game=D.sections[0].first,heroes=D.sections[1].rows
 copy(()=>{
  chapterLine('月度战绩',78)
  txt('今年第一局，你选了谁？',200,129,26,ink,710)
  txt(roundLabel(game),200,173,17,muted,580)
  txt(joinNotes(game.lane,elapsedLabel(game),game.won?'胜利':'失败',[game.k,game.d,game.a].join(' / ')),200,206,15,muted,560)
 })
 game.choices.forEach((name,j)=>{
  const b=heroes.find(r=>r.name===name),x=81+j*119,id='recall'+j
  lead(()=>{
   const y=361+pressure(id)*4
   panelArt(b.icon,x-63,y-116,112,248,15,1.02,false,.398)
   darkText(()=>txt(fullName(b.name),x-3,y+87,17,'#fff7dd',680,'center','Year',101))
   stop(id,x,358,116,267,b.name,['resolve',j])
  },x,355,j-1)
 })
 copy(()=>questionCount(571),1)
}
function month(){
 if(waiting())return firstMatch()
 const opening=S.guesses?.[1]!=null&&S.guesses[1]!==-1&&S.just
 const appear=opening?ease(revealPhase()):1
 const i=S.pick,months=D.sections[0].months,[n,w]=months[i]
 const y0=477,peak=max(...months.map(m=>m[0]))
 const point=(j,v)=>[39.75+j*29.15,y0-(7+v/peak*120)*ease((stagger*appear-j*.017)/.72)]
 const coords=months.map(([v],j)=>point(j,v))
 copy(()=>{
  chapterLine('月度战绩',76)
  const sum=D.summary
  statLine(140,[[sum.n,sum.n>999?63:74,ink,730],['局',19,muted,510,8]])
  txt('出战 '+sum.days+' 天    ·    '+periodLabel(sum.seconds),200,205,15,muted,535)
  statrow(['胜场','胜率','MVP'],[sum.w,ratio(sum.w,sum.n),sum.mvp],251)
 })
 lead(()=>{
  const [x,y]=coords[i]
  haze(159,432,379,137,'#fffaf0a8')
  for(let k=0;k<3;k++){
   const yy=y0-60*k
   stroke([[26,yy],[375,yy]],'#5281a43d',.72)
  }
  // Shape-preserving curves. Each monthly point is an exact local value.
  ctx.beginPath();ctx.moveTo(...coords[0])
  for(let j=1;j<12;j++){
   const [a,b]=coords[j-1],[x,y]=coords[j]
   ctx.bezierCurveTo(a+13,b,x-13,y,x,y)
  }
  ctx.lineWidth=2.4;ctx.strokeStyle=fade('#247598','#335f9c',35,380,360,430);ctx.stroke()
  ctx.lineTo(coords[11][0],y0);ctx.lineTo(coords[0][0],y0);ctx.closePath()
  ctx.fillStyle=fade('#1e95ab9d','#2379ac06',0,y0-123,0,y0);ctx.fill()
  stroke([[x,y+4],[x,y0]],'#ba8742',1.2)
  for(let j=0;j<12;j++){
   const [a,b]=coords[j],on=i===j
   if(on){
     haze(a,b,27,36,'#ffeeadf3');shineAt(a,b,51)
     circle(a,b,8,'#fbf6e2','#ac7b3c',1)
     circle(a,b,4.8,'#c6883d')
     timeNumber(n,a,b-27,23,ink)
   }else circle(a,b,3.3,'#f0fff8','#2e7a9c',1.7)
   txt(j+1,a,y0+19,13.5,on?ink:muted,on?755:510)
   stop('month'+j,a,418,29.15,192,(j+1)+' 月',['pick',j])
  }
 },205,403)
 copy(()=>{
   const day=D.cutoff.slice(8,10),partial=i===Number(D.cutoff.slice(5,7))-1
   const monthLabel=(i+1)+' 月'+(partial?'（至 '+day+' 日）':'')
   const near=D.sections[0].company[i]
   if(n){
     recordLine(545,[monthLabel,partial?14:17,muted,600],n,w,30)
     if(near.count)peerStat(near,588)
     else statLine(588,['胜率',[pct(w,n),18,ink,680]])
   }else txt(monthLabel+' 没有开局记录',200,560,16,muted)
   if(n)modeLink('monthMatches',near.common,{month:i+1},628,265)
 },1)
}
function hero(){
 if(waiting())quiz(currentQuestion())
 else gallery()
}
function streak(){
 const list=D.sections[6],run=list.run,i=S.pick,b=run[i]
 const first=run[0].time.slice(0,5),last=run[run.length-1].time.slice(0,5),n=run.length
 const page=floor(i/14)*14,total=min(n-page,14),split=total>7?C(run.slice(page,page+total).filter(r=>r.time.slice(0,5)===run[page].time.slice(0,5)).length,total-7,7):total
 lead(()=>{
   const before=D.sections[6].run[S.previous],z=revealPhase()
   const options={flip:true,focus:.47,zoom:1.03,tone:1}
   if(before&&z<1&&before.icon!==b.icon){
     spread(before.icon,328,options)
     const x=200-W/2-101+ease(z)*(W+239)
     ctx.save();shape([[200-W/2,350-H/2],[x+77,350-H/2],[x-89,350],[200-W/2,350]])
     ctx.clip();spread(b.icon,328,options);ctx.restore()
     shineAt(x,112,75,pulse(z))
   }else spread(b.icon,328,options)
 },200,157)
 copy(()=>{
   darkText(()=>{
    txt(first===last?first:first+'  —  '+last,33,182,15,'#ffefc6',605,'left')
    timeNumber(n,25,228,n>99?45:69,'#fff6dc','left')
    inkTitle(n>1?'连胜':'胜',n<10?76:117,232,51)
   })
 })
 copy(()=>{
   const g=questions[6]
   if(waiting()){
    txt('这 '+n+' 连胜里',200,367,15,muted,520)
    txt(g.title,200,412,23,ink,690,'center','Year',356)
    g.options.forEach(({name},j)=>call('streakGuess'+j,81+j*119,488,111,name,['resolve',j]))
    questionCount(584)
    return
   }
   if(!g?.detail&&list.common?.mode){
     modeLink('streakMatches',list.common,{streak:[run[0].time,run.at(-1).time]},353,238)
   }else txt(g?.detail||(list.together?'和群友同队 '+list.together+' 局':''),200,353,16,ink,590,'center','Year',356)
   for(let row=0;row<(total>7?2:1);row++){
    const count=row?total-split:split,start=page+(row?split:0),y=(total>7?408:439)+row*64,gap=min(58,334/count)
    const x0=200-gap*(count-1)*.5
    stroke([[x0,y],[400-x0,y]],'#b699636e',1)
    for(let j=0;j<count;j++){
      const k=start+j,v=D.sections[6].run[k],x=x0+gap*j
      if(i===k){shineAt(x,y,44);icon('halo',x,y+2,58,57)}
      avatar(v.icon,x,y,k===i?20:16.5,k===i,'win'+k)
      if(v.v)icon('mvp',x,y+21,35,null,1)
      stop('win'+k,x,y, gap,59,'第 '+(k+1)+' 局，'+v.name,['pick',k])
    }
   }
   if(n>14)for(const side of [-1,1]){
     const j=page+side*14
     if(j>=0&&j<n){
       const x=200+157*side
       icon('navArrow',x,541,side*17,26)
       stop('run'+j,x,541,44,48,side>0?'后面的连胜':'前面的连胜',['pick',j])
     }
   }
   const stats=fullName(b.name)+'    '+[b.k,b.d,b.a].join(' / ')
   ctx.font='690 20px Year,sans-serif'
   const width=min(218,ctx.measureText(stats).width),divider=200+(53-width)*.5
   txt('第 '+(i+1)+' 胜',divider-13,539,14,muted,570,'right','Year',55)
   stroke([[divider,531],[divider,547]],'#8199af70',1)
   txt(stats,divider+13,538,20,ink,690,'left','Year',width)
   matchLabel('winDetail',roundLabel(b),200,579,246)
   roundLink('winDetail',b,200,580,257,44)
   if(b.mates.length)statLine(623,['同队',[b.mates.join('、'),15,ink,660,10,295]])
 },1)
}
function moments(){
 const i=S.pick,b=D.sections[7].rows[i],time=floor(b.duration/60)+':'+two(b.duration%60)
 copy(()=>{
   chapterLine('高光时刻',72)
   txt(b.label,200,113,24,ink,720)
 })
 const s={score:grade(b.score,1)+' 分',kills:b.k+' 击杀',assists:b.a+' 助攻',seconds:time}[b.field]
 lead(()=>{
   const z=S.revealed?.[i]?revealPhase():1
   ctx.save()
   ctx.shadowColor='#0f2f5463';ctx.shadowBlur=20;ctx.shadowOffsetY=7
   rect(40,143,320,423,'#142646')
   ctx.shadowColor='transparent'
   printAt(b.icon,40,143,320,323,.5,.42,1.04+(1-ease(z))*.09)
   rect(40,319,320,147,fade('#0c1b3400','#142646',0,319,0,466))
   rect(40,450,320,116,fade('#142646','#193968',0,450,0,566))
   for(const d of [0,5]){
    ctx.lineWidth=d?.6:1.6;ctx.strokeStyle=d?'#d2e0ff83':'#eed6a6'
    ctx.strokeRect(40+d,143+d,320-2*d,423-2*d)
   }
   glints(51,157,297,273)
   darkText(()=>{
    txt(b.name,64,366,18,'#fff2dc',680,'left')
    if(b.v)icon('mvp',65+b.name.length*18.5+31,365,49)
    timeNumber(s,61,412,39,'#fff5ce','left')
    if(b.won)icon('win',301,414,65)
    else txt('失败',305,414,18,'#fdc1ac',600)
    matchLabel('highlightMatch',joinNotes(b.mode,b.time,time),200,463,284,true)
    txt(b.k+' / '+b.d+' / '+b.a,136,504,21,'#ffedc1',690)
    txt(grade(b.score,1),270,504,21,'#ffedc1',690)
    txt('击杀 / 死亡 / 助攻',136,535,12,'#dfebff')
    txt('评分',270,535,12,'#dfebff')
   },4)
   if(z<1&&!S.uncoverMask){
    const y=140+420*ease(z)
    haze(200,y,267,49,'#a9f0ff83');shineAt(200,y,163,pulse(z))
   }
   veil();ctx.restore()
   if(S.revealed[i])roundLink('highlightMatch',b,200,355,317,420)
 },200,349)
 copy(()=>tabs(D.sections[7].rows.map(m=>m.tab),611,i),1)
}
function quiz(q){
 copy(()=>{
  chapterLine('本命英雄',78)
  const [scope,prompt]=q.title.split('，')
  txt(scope,200,130,19,ink,590)
  txt(prompt,200,174,29,ink,730)
  const common=q.options[q.correct].common
  if(common?.mode&&q.options.every(h=>h.n>=common.count))txt('这个英雄打过 '+common.count+' 局'+common.mode,200,215,14,muted,540,'center','Year',340)
 })
 q.options.forEach((b,j)=>{
  const x=80+j*120,y=j===1?354:383,key='guess'+j,press=pressure(key)
  lead(()=>{
    ctx.save()
    ctx.translate(x,y+4*press);ctx.rotate((j-1)*.07)
    ctx.scale(1-press*.05,1-press*.05)
    panelArt(b.icon,-58,-114,116,243,0,1.03,j===1,.36)
    darkText(()=>txt(b.name,0,82,18,'#fff4d7',690))
    ctx.restore()
    txt(b.n+' 局',x,y+153,15,muted,570)
    stop(key,x,y+14,118,272,b.name,['guess',j])
  },x,y,j-1)
 })
 copy(()=>questionCount(592),1)
}
function openAnswer(b,t){
 // Open the selected poster from the verdict, without flashing the question again.
 const q=smooth((t-.045)/.67),easeIn=smooth(t/.745)
 const x=mix(77+120*S.pick,200,easeIn)-14*sin(PI*easeIn)
 const w=mix(100,W,q),from=mix(252,350-H/2,easeIn)
 const bottom=mix(438,395,easeIn),h=bottom-from,y=(bottom+from)*.5
 ctx.save()
 ctx.translate(x,y);ctx.rotate(-.095*sin(PI*easeIn));ctx.translate(-x,-y)
 spread(b.icon,bottom,{left:x-w/2,right:x+w/2,from,open:easeIn,
   focus:mix(.36,.425,easeIn),zoom:mix(1.04,1.036,easeIn)})
 ctx.save();ctx.globalAlpha*=1-smooth(t/.26)
 darkText(()=>txt(b.name,x,y+63,16,'#fff4d7',690));ctx.restore()
 ctx.restore()
 if(t>.175&&t<.846){
   const u=(t-.175)/.671
   const path=v=>[x-w*.5*cos(v*2.37-.15),y+(.39-.17*v)*h-72*sin(v*PI)]
   comet(path,u,.99-.26*u,pulse(u),true)
 }
}
function gallery(){
 const i=S.pick,rows=D.sections[1].rows,b=rows[i],just=S.just
 const phase=revealPhase(),offset=S.drag||0
 const fx=1-ease(phase),direction=S.artDir||1
 const opening=just&&phase<1&&!journey
 const copyIn=opening?smooth((phase-.568)/.421):1
 lead(()=>{
  if(opening){openAnswer(b,phase);return}
  ctx.save()
  if(offset){
    const next=(i+(offset>0?-1:1)+rows.length)%rows.length
    spread(rows[next].icon,395,{focus:.425,zoom:1.036})
  }
  ctx.translate(offset,0)
  if(fx>0){
    const old=rows[S.previous]
    if(old)spread(old.icon,395,{focus:.43})
    else sky(3,T)
    ctx.save()
    const x=200+direction*(fx-.5)*(W+175)
    ctx.beginPath();ctx.moveTo(x-direction*82,350-H/2);ctx.lineTo(x+direction*61,428)
    ctx.lineTo(200+direction*(W/2+3),428);ctx.lineTo(200+direction*(W/2+3),350-H/2)
    ctx.closePath();ctx.clip()
  }
  spread(b.icon,395,{focus:.425,zoom:1.036+fx*.12})
  if(fx>0){
    ctx.restore()
    let x=200+direction*(fx-.5)*(W+175)
    stroke([[x-82*direction,350-H/2],[x+61*direction,428]],'#fff1b886',2)
    shineAt(x,209,89,pulse(phase))
  }
  ctx.restore()
 },200,175)
 copy(()=>{
   ctx.save();ctx.globalAlpha*=copyIn*smooth(phase/.51)
   const best=D.sections[1].winner
   const label=just==='score'?'常用前三位中场均评分最高':just?'常用前三位中胜率最高':
     i===0?'出场最多':i===best&&b.mvp?(D.sections[1].tied?'MVP 并列最多':'MVP 最多'):'出场第 '+(i+1)+' 位'
   darkText(()=>{
     txt(label,34,287,14,'#ffe8b5',615,'left')
     const title=fullName(b.name);inkTitle(title,28,344,min(title.length<4?55:47,274/title.length))
   })
   if(rows.length>1)for(const side of [-1,1]){
    const j=(i+side+rows.length)%rows.length,x=200+side*169,key=side<0?'backHero':'nextHero'
    darkText(()=>icon('navArrow',x+side*(sin(T*1.67)*1.2+pressure(key)*3.5),200,side*22,34))
    stop(key,x,200,60,102,(side<0?'上一位':'下一位')+'，'+rows[j].name,['pick',j])
   }
   ctx.restore()
 })
 copy(()=>{
  ctx.save();ctx.translate(0,45*(1-copyIn));ctx.globalAlpha*=copyIn
  statrow(['出场','胜率','MVP'],[metricParts(b.n,'局',25),pct(b.w,b.n),metricParts(b.mvp,'次',25)],430,32,336)
  statLine(496,[[b.days+' 天',15,muted],...winLossParts(b.n,b.w,17),['最高评分',14,muted,515,18],[grade(b.best,1),17,ink,660,5]])
  txt('场均评分 '+grade(b.score)+'    ·    '+b.k+' 杀  '+b.d+' 死  '+b.a+' 助攻',200,531,14,muted,525,'center','Year',345)
  modeLink('heroMatches',b.common,{hero:b.name},565,220,37)
  rows.slice(0,5).forEach((v,j)=>{
   let x=46+j*43
   avatar(v.icon,x,611,j===i?18.5:15,j===i,'hero'+j)
   if(i===j)icon('uiRing',x,611,46)
   stop('hero'+j,x,611,43,53,v.name,['pick',j])
  })
  call('allHeroes',307,610,121,'全部 '+rows.length+' 位','gallery',true)
  ctx.restore()
 },1)
 if(opening&&phase<.76)hits=[]
}
function gameSignature(y,z=57){
 const n=D.gameName,chars=Array.from(n),match=n.match(/^([A-Za-z0-9._-]{1,9})([一-鿿]{1,5})$/)
 if(chars.length<=5&&chars.every(c=>strokes[c])){
  const size=min(z,279/max(chars.length,1))
  inkTitle(n,200-(chars.length*.9+.1)*size*.5,y+7,size,-.088)
 }else if(match&&Array.from(match[2]).every(c=>strokes[c])){
   const latin=match[1],han=match[2]
   ctx.save();ctx.font='bold '+z*.77+'px Georgia, Year'
   const w=ctx.measureText(latin).width,total=w+z*(.9*han.length+.15)
   const s=min(1,321/total)
   ctx.translate(200,y);ctx.rotate(-.055);ctx.scale(s,s)
   timeNumber(latin,-total*.5,0,.77*z,'#fff1ce','left',700)
   inkTitle(han,w-total*.5+z*.07,0,z,-.035)
   ctx.restore()
 }else txt(n,200,y,min(z,45),'#fff1cb',730,'center','Year',315)
}
// Centred epigraph with a separate attribution, balanced on Chinese punctuation.
function verseLines(line){
 const text=Array.from(line)
 if(text.length<=12)return [line]
 let best=round(text.length/2),penalty=100
 for(let k=max(2,text.length-12);k<=min(12,text.length-2);k++){
  const score=abs(text.length-2*k)+(/[，、。！？；：…]/.test(text[k-1])?0:6)+
       (/[，、。！？；：…]/.test(text[k])?8:0)
  if(score<penalty){penalty=score;best=k}
 }
 return [text.slice(0,best).join(''),text.slice(best).join('')]
}
function verse(at,margin,animated=false){
 const q=D.quote
 if(!q)return
 const lines=verseLines(q.line),t=animated&&!reduce&&S.verseAt!=null?max(0,T-S.verseAt):6
 const double=lines.length>1,center=at-(double?15:0),z=double?27:36
 ctx.save()
 const width=400-margin*2
 const length=v=>Array.from(v).reduce((a,c)=>a+(/[，、。！？；：…]/.test(c)?.59:.9),0)
 const size=min(z,width/max(...lines.map(length)))
 lines.forEach((text,j)=>{
   const u=ease((t-.2*j)/.74)
   ctx.save()
   ctx.globalAlpha*=u
   const w=length(text)*size,y=center+j*33+(1-u)*10
   if(Array.from(text).every(c=>strokes[c])){
      let x=200-w/2+size*.06
      for(const [k,char] of Array.from(text).entries()){
         const f=ease((t-.16*j-.038*k)/.56)
         ctx.save();ctx.globalAlpha*=f
         brush(char,x,y+(1-f)*7,size,fade('#163a65','#305477',0,y-17,0,y+17))
         ctx.restore()
         x+=size*length(char)
      }
   }else txt(text,200,y,size*.84,ink,620,'center','Year',width)
   ctx.restore()
 })
 const y=center+(double?67:39)
 ctx.globalAlpha*=ease((t-.32)/.65)
 txt(q.hero,200,y,14.2,gold,610)
 for(const side of [-1,1])icon('chapter',200+side*(q.hero.length*7+45),y,-side*64,11,.95)
 ctx.restore()
}
function finale(){
 const totals=D.summary,allies=D.sections[3]
 const extra=C((H-700)*.24,0,61)
 if(journey&&!journey.out)triptych(journey.u)
 else lead(triptych,200,184)
 copy(()=>{
   darkText(()=>{
    const brand=75-extra
    icon('logo',144,brand,88)
    txt(D.year+' 年度战绩',250,brand,13.5,'#fff5d1',630)
    gameSignature(278)
    const together=allies.n?'和群友打了 '+allies.n+' 局':'上场 '+totals.heroes+' 位英雄'
    txt(together,200,333,15,'#fff7dd',640)
   })
 })
 copy(()=>{
  if(D.quote)verse(441+extra*.37,23,true)
  else txt('这一年，和 '+totals.heroes+' 位英雄上过场',200,452+extra*.37,21,ink,665)
  const y=536+extra*.69
  const values=[totals.n,ratio(totals.w,totals.n),totals.mvp]
  const labels=['总场次','胜率','MVP']
  for(let j=0;j<3;j++){
    const x=77+j*123
    if(j)stroke([[x-61.5,y-10],[x-61.5,y+26]],'#6a8d9e65',.85)
    timeNumber(values[j],x,y,27,ink,'center',670)
    txt(labels[j],x,y+26,13,muted,595)
  }
  call('again',110,622+extra*.95,126,'重看','replay')
  call('save',264,622+extra*.95,160,'保存海报','save',true)
 },1)
}
function ending(){finale()}
const acts=[cover,month,night,hero,lanes,friends,streak,moments,calendarPage,ending,duo,party,bookPage]
function drawScene(width,height){
 W=width;H=height;hits=[];ctx.lineJoin='round';ctx.lineCap='round'
 playFrame()
}
