// All copy follows the selected records. Tied leaders share credit.
function peerLine(b){
 if(!b.count)return ''
 if(b.names.length===1)return '和 '+b.names[0]+' 同队最多，打了 '+b.count+' 局。'
 return (b.names.length===2?b.names.join('、'):b.names[0]+' 等 '+b.names.length+' 位群友')+'并列，各 '+b.count+' 局。'
}
function night(){
 const i=S.pick,[n,v]=D.sections[4].hours[i],x=200,y=357
 copy(()=>{
  chapterLine('开局时段',71,true)
  const hours=D.sections[4].hours,most=max(...hours.map(r=>r[0]))
  const peak=hours.findIndex(r=>r[0]===most)
  txt(hours.filter(r=>r[0]===most).length===1?'最常在 '+two(peak)+' 点开局':'全天开局分布',200,111,26,'#fff6dc',680)
  const totals=hours.slice(0,6).reduce(([n,f],[a,b])=>[n+a,f+b],[0,0])
  txt(totals[0]?'凌晨开的 '+totals[0]+' 局，'+totals[1]+' 局有群友同队。':'今年没有在凌晨开局。',200,151,14.2,'#d9edff',540)
 })
 lead(()=>{
  haze(x,y,202,190,'#449def35')
  circle(x,y,137,'#11204677','#cce7ff5e',.8)
  circle(x,y,77,'#0a1e4178','#b3e1fa55',.7)
  const a=(S.handShift??i)*TAU/24-PI/2
  const most=max(1,...D.sections[4].hours.map(r=>r[0]))
  for(let j=0;j<24;j++){
   let angle=j*TAU/24-PI/2,c=cos(angle),s=sin(angle)
   let value=D.sections[4].hours[j][0],l=4+51*value/most-2*pressure('h'+j)
   const radial=r=>[x+c*r,y+s*r],selected=j===i
   const end=radial(79+l),color=selected?'#ffdd95':value?'#a8d9ff':'#6d8fb8'
   if(value)stroke([radial(82),end],selected?'#ffd278':'#659fcd',4.5)
   circle(...end,selected?4:2.25,color)
   if(j%3===0)txt(two(j),...radial(169),13,'#d2e7fc',600)
   else circle(...radial(154),1,'#99cfffbd')
   stop('h'+j,...radial(116),30,39,j+' 时',['pick',j])
  }
  const px=x+139*cos(a),py=y+139*sin(a)
  shineAt(px,py,47,.96)
  star(px,py,7,'#fff6d9')
  timeNumber(two(i)+':00',x,y-14,33,'#fff5dc')
  txt(n+' 局',x,y+24,16,'#b2e6ff',600)
 },200,357)
 copy(()=>{
  const near=D.sections[4].company[i]
  txt(near.count?peerLine(near):n?'这个时段没遇到群友。':'这个时段没有开局记录。',200,564,18,'#fff1ce',680,'center','Year',350)
  txt(n?two(i)+' 点开的 '+n+' 局，'+v+' 局有群友同队。':'',200,597,14,'#ddefff',550)
  if(n&&near.common?.mode){
   txt(modeLabel(near.common)+'   ›',200,634,13,'#f5dfae',585)
   stop('hourList',200,633,225,37,'查看这个时段的对局',['matchScope',{hour:i}])
  }
 },1)
}
function friends(){
 const together=D.sections[3],rows=together.rows.slice(0,5),b=rows[S.pick]
 copy(()=>{
  chapterLine('默契搭档',76)
  txt(together.n+' 局，群友也在',200,120,28,ink,720)
  txt('有 '+together.days+' 天，你和群友一起上场。',200,159,15,ink,550)
 })
 const i=S.pick
 rows.map((v,j)=>j).sort((a,b)=>abs(i-b)-abs(i-a)).forEach(j=>{
   let v=rows[j],sel=i===j,x=200+(j-(rows.length-1)*.5)*71
   const z=ease(revealPhase()*1.64)
   const emphasis=sel?z:j===S.previous?1-z:0
   const y=mix(291+5*abs(j-2),282,emphasis)
   const w=75+24*emphasis,h=169+34*emphasis,key='ally'+j,k=pressure(key)
   lead(()=>{
    ctx.save();ctx.translate(x,y+k*4);ctx.scale(1-.055*k,1-.055*k)
    panelArt(v.icon,-w/2-7,-h/2,w,h,14,1.05,sel,.358)
    if(sel)shineAt(0,h/2-9,43,.97)
    darkText(()=>txt(fullName(v.hero),0,h/2-38,sel?15:12,'#f8f6e4',635,'center','Year',w-11))
    ctx.restore()
    txt(v.name,x,411,14,sel?gold:ink,sel?730:530,'center','Year',69)
    stop(key,x,308,71,244,v.name,['pick',j])
   },x,y,j-2)
 })
 copy(()=>{
   const u=revealPhase()
   ctx.save();ctx.translate(0,8*(1-ease(u)));ctx.globalAlpha*=.48+.52*ease(u)
   const line=b.peak.replace(/^0/,'').replace(/\.0?/, ' 月 ')+' 日，你们打了 '+b.peakN+' 局，赢了 '+b.peakWins+' 局。'
   txt('和 '+b.name+' 同队 '+b.n+' 局',200,465,21.5,ink,695,'center','Year',340)
   txt(line,200,493,14,teal,590,'center','Year',352)
   if(b.common?.mode)txt(modeLabel(b.common),200,518,13,muted,565)
   statrow(['同队天数','一起赢了','搭档 MVP'],[b.days+' 天',b.w+' 局',b.theirs+' 次'],544)
   ctx.restore()
   call('companions',200,619,187,'同队簿 · '+together.rows.length+' 人','seeBook',true)
 },1)
}
// Two separate prints meet at a diagonal seam, leaving both faces visible.
function endEdge(left,right,y){
 ctx.beginPath();ctx.moveTo(left,y-16)
 ctx.bezierCurveTo(64,y+6,336,y+6,right,y-16)
}
function pairPrint(p){
 const left=200-W/2,right=200+W/2,top=350-H/2,end=364,hi=end-top+19
 const seam=y=>243-85*(y-top)/hi
 const cut=journey&&!journey.out?1-ease((journey.u-.49)/.393):0
 const onSwitch=!journey&&S.pairAnswer>=0&&S.previous!==null&&S.previous!==undefined
 const fly=onSwitch?1-ease(revealPhase()):0
 const slide=cut*(W*.51+61)+fly*100
 ctx.save()
 endEdge(left,right,end)
 ctx.lineTo(right,top);ctx.lineTo(left,top);ctx.closePath();ctx.clip()
 rect(left,top,W,hi,'#0e2544')
 for(const side of [-1,1]){
   const k=side<0?p.icon:p.partner
   ctx.save()
   ctx.translate(side*slide,-side*(cut*62+fly*12))
   const edge=side<0?left:right
   shape([[edge,top],[243,top],[seam(end+4),end+4],[edge,end+4]]);ctx.clip()
   const w=min(430,44+W/2),x=side<0?243-w:157
   const aim=side<0?102:302
   printAt(k,x,top,w,hi,(aim-x)/w,.484,1.055+fly*.125)
   if(W>400){
    const q=side<0?x:x+w
    rect(x,top,w,hi,fade('#0e2544','#0e254400',q,0,q-side*88,0))
   }
   ctx.restore()
 }
 wash(top,100,'#08132beb','#091e3700')
 wash(173,end+3,'#07153400','#071530fc')
 haze(200,end-18,382,89,'#08132c99')
 const l=fade('#fad99a11','#e9ce97dd',243,top,160,end);l.addColorStop(.52,'#ffedd1')
 stroke([[243,top],[seam(end+3),end+3]],l,1.4)
 const z=journey&&!journey.out?smooth((journey.u-.62)/.264):S.pairJust?revealPhase():0
 if(z>0&&z<1)shineAt(seam(top+z*hi),top+z*hi,84,pulse(z))
 glints(0,105,400,240,17)
 ctx.restore()
 endEdge(left,right,end+2)
 ctx.lineWidth=1.7;ctx.strokeStyle='#e6bd78';ctx.stroke()
}
function adjacent(prefix,y,i,count){
 if(count<2)return
 for(const d of [-1,1]){
   const key=prefix+(d<0?'Back':'Next'),x=200+d*158
   icon('navArrow',x+d*pressure(key)*3,y,d*21,30)
   stop(key,x,y,55,68,d<0?'上一组':'下一组',['pick',(i+d+count)%count])
 }
}
function duo(){
 const data=D.sections[9],i=S.pick,b=data.rows[i],quiz=data.choice.length&&S.pairAnswer<0
 const just=S.pairJust&&i===data.featured
 lead(()=>pairPrint(b),200,180)
 copy(()=>{
   darkText(()=>{
    const brand=80-C((H-700)*.24,0,50)
    chapterLine('英雄组合',brand,true)
    for(const [x,hero,nick] of [[102,b.hero,D.gameName],[300,b.other,quiz?'？':b.mate]]){
     const key=fullName(hero),size=min(35,149/key.length)
     inkTitle(key,x-size*(key.length*.9+.1)*.5,280,size,-.07)
     txt(nick,x,321,16,'#fff5d4',640,'center','Year',152)
    }
   })
 })
 copy(()=>{
  if(quiz){
   const wins=b.n===b.w?b.n+' 战全胜':b.n+' 局 '+b.w+' 胜'
   txt(wins,200,415,31,ink,725)
   txt(joinNotes('第一次搭配 '+b.dates[0],modeLabel(b.common)),200,453,14,teal,585,'center','Year',344)
   txt('你拿'+fullName(b.hero)+'，谁选了'+fullName(b.other)+'？',200,490,20,ink,630,'center','Year',349)
   data.choice.forEach((name,j)=>call('pair'+j,81+j*119,557,111,name,['pair',j]))
   questionCount(619)
   return
  }
  const t=just?ease(revealPhase()):1
  ctx.save()
  ctx.translate(0,18*(1-t));ctx.globalAlpha*=t
  const caption=i===0?'你们最常用的组合':'你和'+b.mate+'的组合'
  txt(caption,200,405,16,teal,630,'center','Year',320)
  txt(b.n===b.w&&b.n>1?b.n+' 战全胜':b.n+' 局  '+b.w+' 胜',200,454,34,ink,730)
  adjacent('duo',455,i,data.rows.length)
  const results=b.results,len=results.length
  if(len<=22){
   const step=min(30,312/len)
   results.forEach((win,j)=>{
    const x=200+(j-(len-1)/2)*step,y=503
    const color=win?'#148981':'#af644d'
    shape([[x,y-6],[x+5.5,y],[x,y+6],[x-5.5,y]],color)
    if(win)star(x,y,3,'#ffffdf')
   })
  }else txt('胜率 '+ratio(b.w,b.n),200,503,16,royal,640)
  const range=b.dates[0]+(b.days>1?' — '+b.dates.at(-1):'')
  txt(joinNotes(range,b.days+' 天',modeLabel(b.common))+'  ›',200,548,14,muted,580,'center','Year',347)
  if(book.all.length)stop('comboMatches',200,533,334,87,'查看组合对局',['matchScope',{hero:b.hero,mate:b.mate,partnerHero:b.other}])
  if(data.rows.length>1){
   txt('左右滑动，看其他搭档',200,599,13,teal,555)
   data.rows.forEach((_,j)=>circle(200+(j-(data.rows.length-1)*.5)*14,626,i===j?3.3:2.1,i===j?gold:'#8fa5be'))
  }
  ctx.restore()
 },1)
}
// These are five confirmed participants in the selected match, not five independent favorites.
function party(){
 const group=D.sections[10],i=S.pick,g=group.games[i],people=[D.gameName,...group.names]
 const day=g.time.slice(0,5),same=group.games.filter(m=>m.time.startsWith(day))
 const wins=same.filter(r=>r.won).length,prime=group.full
 const cast=g.picks,track=group.games.length
 const e=revealPhase(),z=ease(e)
 lead(()=>{
   const was=group.games[S.previous],opts={flip:true,focus:.475,zoom:1.056,tone:1.05}
   if(was&&z<1&&was.icon!==g.icon){
     spread(was.icon,309,opts)
     const x=200-W/2-79+z*(W+175)
     ctx.save()
     shape([[200-W/2,350-H/2],[x+70,350-H/2],[x-84,340],[200-W/2,340]])
     ctx.clip();spread(g.icon,309,opts);ctx.restore()
     shineAt(x,160,81,pulse(e))
   }else spread(g.icon,309,opts)
 },200,160)
 copy(()=>{
  darkText(()=>{
   txt(prime?'最常凑齐的五个人':'最常遇到的同队阵容',31,174,15,'#fff4d0',600,'left')
   inkTitle(prime?'五人组':'一起打',28,230,58)
  })
 })
 copy(()=>{
  const correct=cast.findIndex(p=>p.mvp)
  const guess=waiting()
  const winName=people[correct]
  const clue=guess?'这局的 MVP 是谁？':S.just?winName+' 拿了 MVP':'一起打了 '+group.n+' 局，赢了 '+group.w+' 局'
  txt(clue,200,341,21,ink,690,'center','Year',358)
  const detail=same.length>1&&wins===same.length?day+' 凑齐的 '+wins+' 局，全部拿下。':day+' 这一天，打了 '+same.length+' 局，赢了 '+wins+' 局。'
  txt(guess?joinNotes(g.mode,g.time,elapsedLabel(g),g.won?'胜利':'失败'):S.just?'这套阵容一起打了 '+group.n+' 局，赢了 '+group.w+' 局。':detail,200,376,14.5,teal,580,'center','Year',355)
  for(let j=0;j<cast.length;j++){
    const p=cast[j],x=200+(j-(cast.length-1)*.5)*73,y=444
    const v=ease((e-j*.064)*1.52)
    ctx.save()
    ctx.translate(0,13*(1-v));ctx.globalAlpha*=.42+.58*v
    if(!guess&&p.mvp){haze(x,y,50,48,'#fff7baf3');icon('halo',x,y+1,78,78)}
    avatar(p.icon,x,y,26,p.mvp&&!guess,'partyGuess'+j)
    if(guess)stop('partyGuess'+j,x,y+23,70,130,people[j]+' '+p.name,['resolve',j])
    if(!guess&&p.mvp)icon('mvp',x,y+25,46)
    txt(people[j],x,498,14,ink,680,'center','Year',68)
    txt(fullName(p.name),x,521,12,muted,540,'center','Year',68)
    ctx.restore()
  }
  if(guess){
    txt('你的战绩   '+kdText({kills:g.k,deaths:g.d,assists:g.a}),200,565,15,teal,575)
    questionCount(608);return
  }
  const index=two(i+1)+' / '+two(track)
  adjacent('game',579,i,track)
  txt(index,70,568,12.4,muted,610,'left','Year',51)
  txt(g.won?'胜':'负',138,567,16.8,g.won?teal:'#a64d3b',710)
  txt(roundLabel(g)+'  ›',330,568,13.5,royal,640,'right','Year',175)
  roundLink('lineupGame',g,200,561,258,41)
  const width=280,x0=200-width/2,skip=max(0, min(track-30,i-15)),visible=group.games.slice(skip,skip+30),step=width/visible.length
  for(const [j,p] of visible.entries()){
   const x=x0+(j+.5)*step,selected=i===skip+j
   const h=selected?15:7,c=p.won?'#258481':'#c9765a'
   rect(x-min(4,step*.32),597-h/2,min(8,step*.64),h,c)
   if(selected)star(x,581,4,gold)
   stop('lineup'+(skip+j),x,597,step,34,p.time+(p.won?' 胜':' 负'),['pick',skip+j])
  }
  txt(track>1?'左右滑动换一场，点开看详情':'查看对局详情  ›',200,637,13,muted,565)
  roundLink('lineupDetail',g,200,635,246,39)
 },1)
}
// Players with the most distinct months together. First/last are real shared games.
function calendarPage(){
 const a=D.sections[8],r=a.rows,b=r[S.pick],t=ease(revealPhase())
 const cap=a.coverage+(a.coverage===12?' 个月都有同队记录':' 个月有同队记录')
 const from=D.sections[1].rows.find(h=>h.icon===b.first.icon)
 const art=from&&A['p'+from.icon]?from:D.sections[1].rows[0]
 lead(()=>spread(art.icon,282,{flip:true,focus:.408,zoom:1.025,tone:1}),200,119)
 copy(()=>{
  darkText(()=>{
    inkTitle(a.title,28,186,a.title.length===3?53:44,-.089)
    txt(cap,31,234,15,'#ffefce',595,'left')
  })
 })
 copy(()=>{
  const count=r.length
  if(count>1&&count<5){
    const dx=min(141,350/count)
    r.forEach((item,j)=>call('calendar'+j,200+(j-(count-1)*.5)*dx,316,dx-8,item.name,['pick',j],S.pick===j))
  }else{
    txt(b.name,200,319,24,ink,690,'center','Year',260)
    adjacent('calendar',319,S.pick,count)
  }
  txt('一起打了 '+b.days+' 天，共 '+b.n+' 局',200,370,19,ink,680)
  const peak=max(...b.months)
  for(let j=0;j<12;j++){
    const n=b.months[j],x=40+29.1*j,y=472
    const h=n?max(5,60*n/peak*ease(t*1.36-j*.03)):0
    const sel=n===peak
    if(n){
     const gradient=fade(sel?'#bb7932':'#3787a3',sel?'#f7dfa6':'#bbdbeb',0,y-h,0,y)
     shape([[x-7,y],[x-7,y-h+4],[x,y-h],[x+7,y-h+4],[x+7,y]],gradient)
     txt(n,x,y-h-12,12,sel?gold:ink,sel?765:610,'center','Year',28)
    }
    txt(j+1,x,487,12.3,muted,510)
    stop('calMonth'+j,x,446,29,106,b.name+'，'+(j+1)+' 月同队 '+n+' 局',['calendarMonth',j])
  }
  stroke([[25,472],[375,472]],'#819bb691',.9)
  ctx.save();ctx.globalAlpha*=.35+.65*t;ctx.translate(0,(1-t)*12)
  const twoGames=b.n>1
  for(const [j,g] of (twoGames?[b.first,b.last]:[b.first]).entries()){
   const y=twoGames?541+j*65:571
   txt(twoGames?(j?'最近一局':'年内首局'):'同队',25,y-17,12.5,gold,650,'left')
   txt(g.mode,25,y,12.5,ink,620,'left','Year',86)
   txt(g.time,25,y+17,12.2,muted,555,'left')
   for(const [x,iconId,name] of [[135,g.icon,g.hero],[252,g.partner,g.other]]){
    avatar(iconId,x,y,17)
    txt(fullName(name),x+24,y,14.3,ink,615,'left','Year',80)
   }
   txt('›',369,y,24,royal,550)
   stop('calRound'+j,200,y,355,61,roundLabel(g)+' '+g.hero+' 和 '+g.other+'，查看详情',['calendarMatch',j])
  }
  ctx.restore()
 },1)
}

// The row index in this chapter always points at the full year's teammate table.
function bookPage(){
 const rows=D.sections[3].rows,i=S.pick,b=rows[i]
 if(!b)return
 const total=rows.length,t=ease(revealPhase()),origin=S.wheelPosition??i
 const arc=v=>[200+103*sin(v*.78)+36*v,233+38*(cos(v*.78)-1)]
 copy(()=>{
   chapterLine('同队记录',74)
   txt('今年和 '+total+' 位群友打过',200,117,24,ink,715)
 })
 lead(()=>{
  const path=[]
  for(let v=-2.43;v<=2.45;v+=.055)path.push(arc(v))
  stroke(path,fade('#7aa9c62b','#cb984eaa',4,199,196,232),1.25)
  for(let v=-2;v<=2;v+=.2){
    const [x,y]=arc(v);circle(x,y,1.6,'#aab9bd')
  }
  const visible=[]
  for(let j=0;j<total;j++){
   const delta=j-origin-total*round((j-origin)/total)
   if(abs(delta)<2.17)visible.push([j,delta])
  }
  visible.sort((a,b)=>abs(b[1])-abs(a[1]))
  for(const [j,delta] of visible){
    const [x,y]=arc(delta),selected=j===i,q=Math.exp(-delta*delta*2.25)
    const r=28+22*q,person=rows[j],key='friend'+j
    ctx.save();ctx.globalAlpha*=C(1.71-.57*abs(delta),0,1)
    if(q>.08){
      haze(x,y,119,101,'#ffe0a896')
      circle(x,y,r+9,null,'#c79556b0',1.1)
      circle(x,y,r+13,null,'#fcf4daba',1.8)
    }
    avatar(person.icon,x,y,r,selected,key)
    if(selected)shineAt(x,y+r+8,43,.91)
    if(abs(delta)>.6&&abs(delta)<1.49){
       txt(person.name,x,y+50,13.5,muted,590,'center','Year',81)
    }
    ctx.restore()
    if(abs(delta)<1.5&&x>=24&&x<=376)stop(key,x,y+7,min(2*min(x,400-x)-1,r*2+26),r*2+48,person.name+'，一起打了 '+person.n+' 局',['friend',j])
  }
 },200,229)
 copy(()=>{
  txt(b.name,total>1?181:200,320,25,ink,730,'center','Year',154)
  adjacent('book',320,i,total)
  if(total>1){
   txt('换队友 ›',294,320,14,royal,640)
   stop('bookList',294,320,81,40,'换队友','companions')
  }
  for(const [j,title] of ['每月场次','同队表现'].entries()){
   const x=121+j*158,active=!!j===S.bookDetail
   txt(title,x,369,16,active?royal:muted,active?710:535)
   stroke([[x-67,387],[x+67,387]],active?'#308baa':'#7a9ab956',active?2:.8)
   if(active)star(x,387,4,gold)
   stop(j?'bookOpen':'bookMonths',x,369,156,43,title,j?'bookDetail':'bookMonths')
  }
  ctx.save();ctx.globalAlpha*=.26+.74*t;ctx.translate(0,11*(1-t))
  if(!S.bookDetail){
   txt('同队 '+b.n+' 局，赢了 '+b.w+' 局',200,425,20,ink,680)
   txt(b.n===1?roundLabel(b.latest)+'   ›':
        '从 '+b.first+' 到 '+b.last+'，有 '+b.days+' 天一起打过',200,458,14.5,teal,590,'center','Year',345)
   if(b.n===1)roundLink('onlyRound',b.latest,200,455,330)
   const peak=max(1,...b.months)
   for(let f=0;f<12;f++){
    const x=40+f*29,n=b.months[f],y=575,h=n?max(4,n/peak*66):0
    if(n){
     const hi=n===peak
     shape([[x-6,y],[x-6,y-h+3],[x,y-h-1],[x+6,y-h+3],[x+6,y]],fade(hi?'#b6782d':'#2e749b',hi?'#f5d493':'#a9d4e6',0,y-h,0,y))
     txt(n,x,y-h-12,12.1,hi?gold:royal,630,'center','Year',27)
     stop('bookMonth'+f,x,543,29,105,(f+1)+' 月，同队 '+n+' 局',['matchScope',{mate:b.name,month:f+1}])
    }
    txt((f+1)+(f===11?'月':''),x,y+16,11.8,muted,545)
   }
   stroke([[26,575],[374,575]],'#5987a067',1)
   txt(modeLabel(b.common)+'   ›',200,628,13.5,teal,600)
   stop('mateMatches',200,628,248,37,'看同队战绩',['matchScope',{mate:b.name}])
  }else{
   const a=b.pair,g=b.latest
   const rivals=book.opponents.get(b.name)
   statrow(['同队场次','胜率','MVP · 我 / TA'],[b.n,ratio(b.w,b.n),b.mvp+' / '+b.theirs],rivals?415:431,23,354)
   if(rivals)txt('对手平均底蕴 '+rivals.mean.toFixed(2)+'   ·   '+rivals.n+' 局',200,472,14,teal,590)
   rule(492)
   for(const [j,match] of [a,g].entries()){
    const y=529+71*j
    txt(j?'最近一局':'常用组合',25,y-17,13,gold,635,'left')
    txt(j?g.mode:a.common?.mode||'',25,y,12.4,ink,620,'left','Year',86)
    txt(j?g.time:a.n+' 局 '+a.w+' 胜',25,y+17,12,muted,565,'left','Year',86)
    for(const [x,id,name] of [[137,match.icon,match.hero||match.name],[265,match.partner,match.other]]){
     avatar(id,x,y,18)
     txt(fullName(name),x+25,y,14.2,ink,620,'left','Year',71)
    }
    txt('›',372,y,23,royal,555)
    stop('bookData'+j,200,y,356,63,j?'最近一局详情':'常用组合详情',['bookData',j])
   }
  }
  ctx.restore()
 },1)
}
