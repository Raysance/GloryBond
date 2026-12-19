const $=id=>document.getElementById(id),surface=$('surface'),world=$('world')
const online=location.protocol==='https:'&&location.pathname===reportPath
const shortLink=online&&!!sharing&&new URLSearchParams(location.search).has('key')
const captureState=$('captureState')
const canOpenAI=!!captureState||online||location.protocol==='file:'&&!!sharing&&navigator.onLine!==false
const reduce=!!captureState||matchMedia('(prefers-reduced-motion: reduce)').matches
D=JSON.parse($('data').textContent);A={};T=0
const book=makeBook(D.battles)
if(D.gameAvatar){
 $('gameAvatar').src=files.player=D.gameAvatar
 $('gameAvatar').hidden=false
}else{
 $('monogram').textContent=Array.from(D.gameName)[0]
 $('monogram').hidden=false
}
topLane=D.primary
// Page keys are stable across releases. Display order also drives swipes, keyboard and quiz gates.
const chapters=[0,4,1,2,3,6,7,5,12,10,11,8]
const order=[...chapters.filter(p=>!p||D.personal.includes(p)||D.shared.includes(p)),9]
function validPick(page,idx){
 const a=D.sections
 const lengths=[1,12,24,a[1].rows.length,a[2].rows.length,min(5,a[3].rows.length),
  a[6].run.length,a[7].rows.length,a[8].rows.length,1,a[9].rows.length,a[10].games.length,a[3].rows.length]
 return order.includes(page)&&Number.isInteger(idx)&&idx>=0&&idx<lengths[page]
}
const names=['战报序章','月度战绩','开局时段','本命英雄','常玩分路','默契搭档','最长连胜','高光时刻','同队日历','年度海报','英雄组合',D.sections[10].full?'五人阵容':'同队阵容','同队记录']
const defaults=()=>{
 const m=D.sections[0].months,run=D.sections[6].run
 return [0,m.reduce((top,r,j)=>r[0]>m[top][0]?j:top,0),D.sections[4].peak,0,topLane,0,
         max(0,run.findIndex(b=>b.v)),0,0,0,D.sections[9].featured,max(0,D.sections[10].games.length-1),0]
}
const questions=reportQuestions(D,book.opponents)
const questionOrder=chapterQuestions(questions,order)
const lastQuestion=order.filter(p=>questionOrder[p].length).at(-1)
function fresh(mode=''){
 const quiz=mode==='quiz'
 const guesses=quiz?Object.fromEntries(Object.keys(questions).map(page=>[page,-1])):{}
 return {mode,guesses,answers:{},feedback:null,page:0,pick:0,turn:0,progress:1,
  pairAnswer:quiz&&questions[10]?-1:0,just:false,pairJust:false,
  flight:1,blend:1,revealed:D.sections[7].rows.map(()=>mode==='direct'),mask:null,roamTime:0,liftFrom:null}
}
S=fresh()
let prepared=false,pendingMode=''
function chooseMode(mode){
 if(S.page!==0||!['quiz','direct'].includes(mode))return
 if(!prepared){
   pendingMode=mode
   world.setAttribute('aria-busy','true')
   paint();return
 }
 pendingMode=''
 world.removeAttribute('aria-busy')
 S=fresh(mode);picks=defaults()
 enter(order[1])
}
function canEnter(page){
 const target=order.indexOf(page)
 if(target<0||(!S.mode&&page!==0))return false
 return !order.slice(0,target).some(p=>waiting(p))
}
let coverLimit=700,picks=defaults(),elapsed=0,drawing=false,last=0,scale=1,ox=0,oy=0,dpr=1,maskCount=0,touch=null,hitKey='',selection={},frame=0
function setSize(){
 let w=world.clientWidth,h=world.clientHeight
 scale=min(w/400,h/709);dpr=min(devicePixelRatio||1,2.65,sqrt(2450000/w/h))
 for(const prop of ['--top','--bottom'])world.style.setProperty(prop,max(3,(h*.5-350*scale)*.5+scale*22-20)+'px')
 // Keep the bottom link and its tap area above the progress bar, including safe-area insets.
 const footerTop=world.querySelector('footer').offsetTop
 if(footerTop>h*.5)scale=min(scale,(footerTop-h*.5-2)/310)
 ox=w*.5-200*scale;oy=h*.5-350*scale
 coverLimit=(footerTop-oy)/scale
 $('quizRecap').style.top=(world.querySelector('nav').offsetTop+50)+'px'
 $('quizRecap').style.bottom=(h-oy-577*scale)+'px'
 surface.width=round(w*dpr);surface.height=round(h*dpr)
 world.style.setProperty('--span',max(308,420*scale)+'px')
 hitKey=''
 if(drawing)paint()
}
function sync(){
 let ix=order.indexOf(S.page)
 world.toggleAttribute('data-intro',ix===0)
 world.toggleAttribute('data-final',S.page===9)
 world.toggleAttribute('data-night',S.page===2&&!S.feedback)
 world.toggleAttribute('data-question',waiting()||!!S.feedback)
 world.toggleAttribute('data-illustrated',!S.feedback&&!currentQuestion()?.kind&&([0,6,8,9,10,11].includes(S.page)||S.page===3&&!waiting()))
 world.toggleAttribute('data-flying',!!S.launch)
 const outcome=quizCaption(S,questions)
 syncQuizAnswers(outcome)
 const showScore=outcome&&S.page===lastQuestion&&!S.feedback
 $('progress').setAttribute('aria-label','打开目录，当前为'+names[S.page]+(showScore?'，'+outcome:''))
 $('prev').disabled=!ix
 $('next').querySelector('span').textContent=S.feedback?'继续':'下一页'
 $('ask').querySelector('span').textContent=canOpenAI?'问 AI':'离线汇总'
 $('ask').disabled=waiting()||!!S.feedback;$('next').disabled=S.page===9||waiting()&&!S.feedback
 syncRounds()
 if(showScore){
   const badge=document.createElement('span')
   badge.className='quizScore';badge.textContent=outcome
   $('progress').replaceChildren(badge)
 }else $('progress').replaceChildren(...order.map((p,j)=>{let e=document.createElement('i');if(ix===j)e.className='now';if(p===5)e.classList.add('divide');return e}))
 Array.from($('toc').children).forEach((b,i)=>{b.setAttribute('aria-current',String(ix===i));b.disabled=!canEnter(order[i])})
}
function makeButton(title,fn){
 const el=document.createElement('button');el.type='button';el.textContent=title;el.onclick=fn;return el
}
const consumeCanvasClick=guardCanvasClicks(document)
function updateHits(){
 let key=S.page+':'+hits.map(v=>v.id+v.title).join()
 if(hitKey===key)return
 hitKey=key
 $('hitbox').replaceChildren(...hits.map(h=>{
   const el=makeButton('',()=>{
     // Click-only WebViews and keyboard users need the current selection,
     // even when a reused button still has the same caption.
     const current=hits.find(item=>item.id===h.id)
     if(current&&!idle()&&el.isConnected)activate(current)
   })
   el.id='action-'+h.id;el.setAttribute('aria-label',h.title)
   Object.assign(el.style,{left:ox+scale*h.x+'px',top:oy+scale*h.y+'px',width:scale*h.w+'px',height:scale*h.h+'px'})
   return el
 }))
}
function paint(){
 world.toggleAttribute('data-moving',!!S.cross&&S.progress<.84)
 if(world.hasAttribute('data-flying')!==!!S.launch)world.toggleAttribute('data-flying',!!S.launch)
 ctx.setTransform(dpr*scale,0,0,dpr*scale,ox*dpr,oy*dpr)
 drawScene(surface.width/dpr/scale,surface.height/dpr/scale)
 updateHits()
}
function idle(){return document.hidden||!!document.querySelector('dialog[open]')}
function tick(now){
 frame=requestAnimationFrame(tick)
 if(idle()){if(S.movie&&S.launch)pauseDescent();pauseAmbient();last=now;return}
 if(S.page===9)playFinaleVoice()
 if(S.movie&&S.launch&&descent?.paused&&!descent.ended)descent.play()?.catch(e=>{
   if(e.name!=='AbortError'&&S.movie&&S.launch)action('skip')
 })
 let diff=now-last
 const moving=S.page===4&&S.pick===1&&!S.launch&&!reduce
 if(S.page===4&&!S.launch&&!actualView?.live&&!touch&&(!ambientFilm||ambientFilm.paused||S.pick!==ambientLane))playAmbient(S.pick)
 let animating=S.page===9&&T-S.verseAt<1.82||moving||S.progress<1||S.flight<1||S.blend<1||revealPhase()<1||S.handShift!=null||S.wheelPosition!=null||touch||impulse
 if(diff<(animating?16:([0,4,9].includes(S.page)?42:70)))return
 let dt=min(diff/1000,.12);last=now
 if(reduce)return
 T+=dt;elapsed+=dt
 if(S.uncoverMask&&revealPhase()>=1)S.uncoverMask=null
 if(S.wheelPosition!=null&&!touch){
    const total=D.sections[3].rows.length
    let delta=S.pick-S.wheelPosition
    delta-=round(delta/total)*total
    if(abs(delta)<.009)S.wheelPosition=null
    else S.wheelPosition+=delta*(1-Math.exp(-13*dt))
 }
 if(S.handShift!=null){
  let dh=(S.pick-S.handShift+36)%24-12
  if(abs(dh)<.035)S.handShift=null
  else S.handShift=(S.handShift+dh*(1-Math.exp(-13*dt))+24)%24
 }
 S.progress=min(1,S.progress+dt/cuts[S.page][2])
 S.flight=min(1,S.flight+dt/(typeof routeSeconds==="undefined"?3.36:routeSeconds[S.pick]||8))
 if(S.launch){
   S.turn=S.launchTurn*(1-smooth(S.flight/.79))
   if(S.flight===1){S.launch=false;if(S.movie){pauseDescent();playAmbient(S.pick)}}
 }
 if(moving&&!touch)S.roamTime=(S.roamTime+dt*smooth(S.blend))%orbitSeconds
 S.blend=min(1,S.blend+dt/(S.pick===1||S.oldLane===1?1.34:1.02))
 if(S.blend===1)S.liftFrom=null
 paint()
}
function announce(){
 const i=S.pick,b=D.sections,s=D.summary
 const last=()=>(D.gameName)+'，'+s.n+' 局，'+s.w+' 胜，胜率 '+ratio(s.w,s.n)+'，'+s.mvp+' 次 MVP。'
 const info={
  0:()=>last()+'有 '+s.mates+' 局和群友同队。',
  1:()=>{const [n,w]=b[0].months[i];return (i+1)+' 月，'+n+' 局，'+w+' 胜。'+peerLine(b[0].company[i])},
  2:()=>i+' 点，'+b[4].hours[i][0]+' 局，群友同队 '+b[4].hours[i][1]+' 局。'+peerLine(b[4].company[i]),
  3:()=>b[1].rows[i].name+'，'+b[1].rows[i].n+' 局，'+b[1].rows[i].mvp+' 次 MVP。',
  4:()=>b[2].rows[i].name+'，'+b[2].rows[i].n+' 局。',
  5:()=>{const a=b[3].rows[i];return a.name+'，同队 '+a.n+' 局，'+a.w+' 胜。对方拿了 '+a.theirs+' 次 MVP。'},
  6:()=>{const m=b[6].run[i];return '第 '+(i+1)+' 胜，'+roundLabel(m)+'，'+m.name+'，'+[m.k,m.d,m.a].join(' / ')+(m.mates.length?'，同队有 '+m.mates.join('、'):'')},
  7:()=>{const m=b[7].rows[i];return S.revealed[i]?m.label+'，'+roundLabel(m)+'，'+m.name+'，评分 '+grade(m.score,1):'刮开看战绩。'},
  8:()=>{const a=b[8].rows[i];return '和 '+a.name+' 有 '+a.coverage+' 个月同队，打了 '+a.n+' 局。'+roundLabel(a.first)+' 到 '+roundLabel(a.last)},
  9:()=>last()+'最长 '+b[6].run.length+' 连胜。'+(b[3].n?'和群友打了 '+b[3].n+' 局。':''),
  10:()=>{const p=b[9].rows[i];return '你选'+p.hero+'，'+(S.pairAnswer<0?'谁选了'+p.other+'？':p.mate+' 选'+p.other+'，')+p.n+' 局 '+p.w+' 胜。'},
  12:()=>{const v=b[3].rows[i];return v.name+'，同队 '+v.n+' 局，胜 '+v.w+' 局。最常用的组合是'+v.pair.hero+'和'+v.pair.other+'。'},
  11:()=>{const a=b[10],g=a.games[i];return roundLabel(g)+'，'+(g.won?'胜。':'负。')+[D.gameName,...a.names].map((name,j)=>name+'选'+g.picks[j].name+(g.picks[j].mvp?'，MVP':'')).join('。')}
 }
 const prompts={1:'今年第一局，你选了谁？',11:'这一局，谁拿了 MVP？'}
 const extra=S.page===6&&questions[6]?questions[6].detail+'。':''
 const quiz=currentQuestion()
 const hint=S.feedback?verdictText(quiz):waiting()?quiz.title||prompts[S.page]||info[S.page]():extra+info[S.page]()
 const game=waiting()?(quiz.game||(S.page===1?b[0].first:S.page===11&&!quiz.kind?b[10].games.at(-1):null)):null
 const clue=waiting()&&!S.feedback?joinNotes(quiz.hint,quiz.clue,game?.mode,game?.time):''
 const score=S.page===lastQuestion?quizCaption(S,questions):''
 $('read').textContent=names[S.page]+'。'+joinNotes(hint,clue,score)
}
function selectPoint(){
 const i=S.pick,b=D.sections
 switch(S.page){
  case 1:selection={month:i+1};break
  case 2:selection={hour:i};break
  case 3:selection={hero:b[1].rows[i].name};break
  case 4:selection={lane:b[2].rows[i].name};break
  case 12:case 5:selection={mate:b[3].rows[i].name};break
  case 6:selection={match:b[6].run[i].time};break
  case 7:selection=S.revealed[i]?{match:b[7].rows[i].time}:{};break
  case 8:selection={mate:b[8].rows[i].name};break
  case 10:{
   const p=b[9].rows[i]
   selection=S.pairAnswer<0?{}:{hero:p.hero,mate:p.mate,partnerHero:p.other}
   break
  }
  case 11:selection={match:b[10].games[i].time};break
  default:selection={}
 }
 if(waiting()||S.feedback)selection={}
 sync();announce()
}
function enter(page,dir=1,play=true){
 if(page==null||!canEnter(page))return
 const begin=page===4&&S.page===0&&play&&!S.landed&&!reduce
 const live=!!valley&&actualView?.live
 if(!begin)pauseDescent()
 pauseAmbient()
 const movie=begin&&!live&&launchDescent()
 const launch=begin&&(live||movie)
 S.movie=!!movie;S.feedback=null
 S.drag=0;S.handShift=null;S.wheelPosition=null;S.bookDetail=false
 const cross=play&&!launch&&!reduce&&page!==S.page
 leaving=cross?{...S,progress:1}:null
 S.launch=launch;S.launchTurn=S.turn;S.cross=cross
 if(page===4)S.landed=true
 S.verseAt=page===9?T+(cross?1.59:0):null
 S.revealAt=null;S.page=page;S.pick=picks[page];S.progress=cross?0:1;S.flight=launch?0:1
 S.oldLane=S.pick;S.blend=1;S.turn=launch?S.launchTurn:0;S.direction=dir;S.just=false
 S.pairJust=false;S.previous=null;S.liftFrom=null;S.roamTime=0
 if(page===4&&!launch&&!valley)playAmbient(S.pick)
 if(page===11)warmSquad()
 if(page===6)warmPortraits(S.pick,D.sections[6].run)
 if(page===3)warmPortraits(S.pick)
 if(page===7&&!waiting())prepareMask()
 soundPage(page)
 if(launch)flySound()
 else if(cross||play)passSound()
 hitKey='';selectPoint();paint()
}
function step(dir){
 if(!prepared||!S.mode)return
 if(S.feedback&&(dir>0||S.feedback.review))return action('showData')
 if(dir>0&&waiting())return
 if(S.page===4&&S.flight<1&&dir>0){action('skip');return}
 const ix=order.indexOf(S.page)+dir
 if(ix<0||ix>=order.length)return
 enter(order[ix],dir)
}
function action(v){
 if(!v)return
 if(v==='quiz'||v==='direct')return chooseMode(v)
 if(v==='showData'){
   if(!S.feedback)return
   if(!S.feedback.review)S.revealAt=T
   S.feedback=null;hitKey='';selectPoint();paint();return
 }
 if(S.feedback||waiting()&&(!Array.isArray(v)||!['resolve','guess','pair'].includes(v[0])))return
 if(v==='next')return step(1)
 if(v==='replay'){S=fresh();picks=defaults();enter(0,1,false);return}
 if(v==='save')return save()
 if(v==='gallery')return showHeroes()
 if(v==='seeBook'){picks[12]=S.pick;return enter(12)}
 if(v==='bookDetail'||v==='bookMonths'){
   const detail=v==='bookDetail'
   if(detail!==S.bookDetail){S.bookDetail=detail;S.revealAt=T}
 }
 if(v==='companions')return showMates()
 if(v==='uncover'){S.uncoverMask=reduce?null:S.mask;S.revealed[S.pick]=true;S.mask=null;S.revealAt=T}
 if(v==='skip'){pauseDescent();S.movie=false;S.flight=1;S.turn=0;S.launch=false}
 if(Array.isArray(v)){
   const [op,i]=v
   if(op==='match')return openBattle(i)
   if(op==='matchScope')return openRounds(i,v[2])
   if(op==='bookData'){
     const b=D.sections[3].rows[S.pick]
     if(book.all.length)return i?openBattle(b.latest.time):openRounds({mate:b.name,hero:b.pair.hero,partnerHero:b.pair.other})
     openInquiry(i?{match:b.latest.time}:{mate:b.name,hero:b.pair.hero,partnerHero:b.pair.other})
     return
   }
   if(op==='calendarMonth'||op==='calendarMatch'){
    const b=D.sections[8].rows[S.pick]
    if(op==='calendarMatch'){
     const g=i?b.last:b.first
     if(book.all.length)return openBattle(g.time)
     openInquiry({match:g.time})
    }else{
     if(book.all.length)return openRounds({mate:b.name,month:i+1})
     openInquiry({mate:b.name,month:i+1})
    }
    return
   }
   const key=pendingQuestion()
   const q=questions[key]
   if(['resolve','guess','pair'].includes(op)){
     if(!q||S.feedback||!Number.isInteger(i)||i<0)return
     const b=D.sections
     if(op==='guess'?S.page!==3||i>=q.options.length:
        op==='pair'?S.page!==10||i>=b[9].choice.length:
        [3,10].includes(S.page)||i>=(q.options?.length??(S.page===11?b[10].games.at(-1).picks.length:3)))return
     markAnswer(S,questions,i,key)
     S.guesses[key]=i
     S.feedback={key}
     if(i===q.correct)heroChime()
     else strike('cancel')
     S.revealAt=T
   }
   if(op==='resolve'){
     if(q.kind&&q.kind!=='comparison'){
      S.pick=q.target
      if(S.page===7){S.revealed[S.pick]=true;S.mask=null}
     }else if(!q.kind){
      if(S.page===1)S.pick=Number(D.sections[0].first.time.slice(0,2))-1
      S.just=true
     }
   }
   if(op==='guess'){S.pick=q.correct;S.just=q.metric;S.previous=null;S.artDir=i===0?-1:1}
   if(op==='pair'){
     S.pairAnswer=i;S.pairJust=true;S.previous=null
   }
   if(op==='pick'){
     if(S.page===12&&!reduce)S.wheelPosition??=S.pick
     if([5,6,8,10,11,12].includes(S.page)&&S.pick!==i){S.previous=S.pick;S.revealAt=T}
     if(S.page===2&&!reduce)S.handShift??=S.pick
     if(S.page===3&&S.pick!==i){
       S.previous=S.pick;S.artDir=(i-S.pick+D.summary.heroes)%D.summary.heroes>D.summary.heroes/2?-1:1
       S.revealAt=T;S.drag=0;heroChime()
     }
     if(S.page===7)S.revealAt=S.revealed[i]?T:null
     if(S.page===4&&i!==S.pick){
     const pose=actualView?.pose
     S.liftFrom=pose?pose.slice():null
     if(S.liftFrom)S.liftFrom[3]+=S.turn*.72
     S.oldLane=S.pick;S.blend=reduce?1:0;S.turn=0;S.flight=1;S.roamTime=0
     pauseAmbient()
     if(!actualView?.live)playAmbient(i)
   }
     S.pick=i;S.just=false;S.pairJust=false
     if(S.page===7)prepareMask()
   }
   if(S.page===3)warmPortraits(S.pick)
   if(S.page===11)warmSquad()
   if(S.page===6)warmPortraits(S.pick,D.sections[6].run)
   picks[S.page]=S.pick
 }
 selectPoint();paint()
}
function prepareMask(){
 S.uncoverMask=null
 if(S.revealed[S.pick])return
 const c=document.createElement('canvas');c.width=640;c.height=846;S.mask=c
 let origin=ctx
 try{
  ctx=c.getContext('2d',{willReadFrequently:true});ctx.scale(2,2);ctx.translate(-40,-143)
  ctx.save();rect(40,143,320,423,'#173a62')
  ctx.beginPath();ctx.rect(40,143,320,423);ctx.clip()
  icon('space',200,353,734,438,.94)
  haze(200,307,203,214,'#3769a994')
  icon('night',200,521,652,244,.53)
  icon('boxCloudL',129,199,174,84,.55)
  icon('boxCloudR',272,507,175,78,.72)
  for(let i=0;i<72;i++)star(52+(i*91)%291,160+(i*157)%381,.6+i%3,'#fffef7c4')
  const arc=t=>[202-147*cos(t*2.36+1.04),246-27*sin(t*3.68)]
  comet(arc,.48,.99,1)
  inkTitle('名场面',114,313,56,-.1)
  txt('用手指刮开海报',200,352,15,'#dbeeff',580)
  icon('rays',200,486,217,29,.6)
  for(let d of [0,4]){
   ctx.lineWidth=d?.72:2;ctx.strokeStyle=d?'#bbd9ff8c':'#eed6a6'
   ctx.strokeRect(41+d,144+d,318-2*d,421-2*d)
  }
  ctx.restore()
  maskCount=0
 }finally{ctx=origin}
}
function scratch(a,b){
 let c=S.mask.getContext('2d');c.globalCompositeOperation='destination-out'
 c.strokeStyle='#000';c.lineWidth=62;c.lineCap='round';c.beginPath();c.moveTo(a.x,a.y);c.lineTo(b.x+.1,b.y+.1);c.stroke()
 if(++maskCount%4===0){
   let mask=c.getImageData(0,0,640,846).data,cleared=0
   for(let y=10;y<846;y+=30)for(let x=10;x<640;x+=30)if(!mask[(y*640+x)*4+3])cleared++
   if(cleared>151)action('uncover')
 }
 paint()
}
async function save(){
 // A direct jump to the last page can overtake the background image queue.
 const missing=printArt.filter(k=>files[k]&&!A[k])
 if(missing.length)await Promise.all(missing.map(loadVisual))
 if(S.page!==9||$('poster').open)return
 let c=document.createElement('canvas');c.width=1440;c.height=round(3.6*printHeight())
 let z=c.getContext('2d');z.scale(3.6,3.6);poster(z)
 $('download').href=$('saved').src=c.toDataURL('image/png');$('poster').showModal();$('paper').scrollTop=0
}
function sideways(){
 if(waiting()||S.feedback)return 0
 if(S.page===1)return 12
 if(S.page===2)return 24
 if(S.page===3)return D.summary.heroes
 if(S.page===5)return min(5,D.sections[3].rows.length)
 if(S.page===6)return D.sections[6].run.length
 if(S.page===7&&S.revealed[S.pick])return D.sections[7].rows.length
 if(S.page===10&&S.pairAnswer>=0)return D.sections[9].rows.length
 if(S.page===12)return D.sections[3].rows.length
 if(S.page===8)return D.sections[8].rows.length
 if(S.page===11)return D.sections[10].games.length
 return 0
}
function panBy(delta){
 const size=sideways()
 if(size<=1)return
 strike('switch')
 action(['pick',((S.pick+delta)%size+size)%size])
}
function dropTouch(){
 if(!touch)return
 touch=null;held='';S.drag=0;paint()
}
function logical(e){return {x:(e.clientX-ox)/scale,y:(e.clientY-oy)/scale}}
function clockPick(p){const i=round((Math.atan2(p.y-357,p.x-200)+PI/2)*24/TAU+24)%24;if(i!==S.pick)action(['pick',i])}
function locate(p){return hits.find(h=>p.x>=h.x&&p.y>=h.y&&p.x<=h.x+h.w&&p.y<=h.y+h.h)}
// A drag starting on a native footer button can still produce a click in a WebView.
protectControls(world)
world.addEventListener('touchstart',e=>{
 if(e.touches.length!==1){dropTouch();return}
 const x=e.touches[0].clientX
 if((x<22||x>innerWidth-22)&&e.cancelable&&!idle()&&!e.target.closest('nav,footer'))e.preventDefault()
},{passive:false})
world.addEventListener('pointerdown',e=>{
 if(!e.isPrimary){dropTouch();return}
 if(!drawing||idle()||e.button!==0||e.target.closest('nav,footer'))return
 const p=logical(e),r=Math.hypot(p.x-200,p.y-357),h=locate(p)
 const ready=!waiting()&&!S.feedback&&(!S.cross||S.progress>=.889)
 let mode=ready&&S.page===2&&r<=181&&r>=79?'clock':ready&&S.page===7&&!S.revealed[S.pick]&&p.x>39&&p.x<361&&p.y>143&&p.y<566&&!h?'scratch':'free'
 touch={...p,last:p,turn:S.turn,mode,h,id:e.pointerId,far:0,page:S.page}
 if(e.isTrusted)world.setPointerCapture?.(e.pointerId)
 if(h&&mode==='free'){held=h.id;paint()}
 if(mode==='clock')clockPick(p)
 if(mode==='scratch')scratch(p,p)
})
world.addEventListener('pointermove',e=>{
 if(!touch||touch.id!==e.pointerId)return
 let p=logical(e),dx=p.x-touch.x,dy=p.y-touch.y
 const horizontal=trackAxis(touch,dx,dy)==='x'
 if(held&&touch.far>11){held='';paint()}
 if(touch.mode==='clock')clockPick(p)
 if(touch.mode==='scratch'&&S.mask)scratch(touch.last,p)
 if(!waiting()&&S.page===12&&!reduce&&horizontal){
    S.wheelPosition=S.pick-dx/112;paint()
 }
 if(touch.mode==='free'&&S.page===3&&!waiting()&&!S.feedback&&!reduce&&!journey){
   S.drag=horizontal?C(dx*.44,-85,85):0
   paint()
 }
 if(touch.mode==='free'&&!S.launch&&valley&&actualView?.live&&[0,4].includes(S.page)&&horizontal){
   S.turn=C(touch.turn+dx*.009,-1.24,1.24);paint()
 }
 touch.last=p
})
world.addEventListener('pointerup',e=>{
 let g=touch;if(!g||g.id!==e.pointerId)return
 consumeCanvasClick()
 touch=null;held='';S.drag=0;if(g.mode!=='free'||g.page!==S.page||idle())return
 const p=logical(e),dx=p.x-g.x,dy=p.y-g.y
 const same=g.h&&locate(p)?.id===g.h.id
 const gesture=finishGesture(g,dx,dy,same&&g.h.id!=='again')
 if(gesture==='turn')return step(dy<0?1:-1)
 if(gesture==='pan'&&sideways()>1){
   const jump=S.page===12?max(1,round(abs(dx)/109)):1
   return panBy(dx>0?-jump:jump)
 }
 if(gesture==='tap'&&same)activate(g.h,p);else paint()
})
for(const type of ['pointercancel','lostpointercapture'])world.addEventListener(type,e=>{if(touch?.id===e.pointerId)dropTouch()})
document.addEventListener('click',e=>{const b=e.target.closest('nav button,footer button,dialog button');if(!b||b.id==='sound'||b.closest('#toc')||['prev','next'].includes(b.id))return;strike(b.closest('header')?'cancel':b.id==='send'?'confirm':'click')},true)
const wheel={}
world.addEventListener('wheel',e=>{
 if(idle()||e.ctrlKey||e.metaKey)return
 e.preventDefault()
 const movement=wheelGesture(wheel,e,performance.now())
 if(!movement||touch)return
 if(movement.kind==='pan')return panBy(movement.direction)
 if(!waiting()&&S.page===12&&logical(e).y>145&&logical(e).y<363&&sideways()>1){
    return panBy(movement.direction)
 }
 step(movement.direction)
},{passive:false})
document.addEventListener('keydown',e=>{
 if(idle()||e.repeat||e.altKey||e.ctrlKey||e.metaKey||e.target.closest?.('#quizRecap'))return
 if(S.page===7&&!waiting()&&!S.revealed[S.pick]&&e.code==='Space'){e.preventDefault();return action('uncover')}
 if(['ArrowLeft','ArrowRight'].includes(e.key)){
  e.preventDefault();return panBy(e.key==='ArrowRight'?1:-1)
 }
 let d=['PageDown','ArrowDown'].includes(e.key)?1:['PageUp','ArrowUp'].includes(e.key)?-1:0
 if(d){e.preventDefault();step(d)}
})
for(const dialog of document.querySelectorAll('dialog')){
 dialog.querySelector('header button').onclick=()=>dialog.close()
 dialog.addEventListener('click',e=>{if(e.target===dialog&&e.target.getBoundingClientRect){let b=dialog.getBoundingClientRect();if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)dialog.close()}})
}
order.slice(0,-1).forEach((p,i)=>{
 const b=makeButton(names[p],()=>{$('menu').close();enter(p,order.indexOf(p)<order.indexOf(S.page)?-1:1,false)})
 b.dataset.num=two(i)
 b.dataset.group=chapters.indexOf(p)>=7?'ours':p?'mine':'bookend'
 $('toc').appendChild(b)
})
$('next').onclick=()=>step(1);$('prev').onclick=()=>step(-1)
$('progress').onclick=()=>{$('menu').showModal();$('menu').scrollTop=0}
$('menuResult').onclick=()=>{
 if(!quizCaption(S,questions))return
 $('menu').close()
 if(!S.feedback){
   S.feedback={key:questionOrder[lastQuestion].at(-1),review:true}
   selectPoint();paint()
 }
 $('quizRecap').querySelector('ol').scrollTop=0
}
window.addEventListener('resize',setSize)
// Keep the common chapter art and only a few additional posters decoded.
const printArt=[...D.sections[1].rows.slice(0,3),D.sections[7].rows[0]].filter(Boolean).map(b=>'p'+b.icon)
const fixedArt=new Set([
 ...D.sections[8].rows.slice(0,4).map(r=>r.first),
 ...D.sections[8].rows.slice(0,1).map(r=>({icon:r.first.partner})),
 ...D.sections[0].first.choices.map(name=>D.sections[1].rows.find(r=>r.name===name)),
 ...D.sections[1].rows.slice(0,5),
 ...D.sections[3].rows.slice(0,5),...D.sections[6].run.slice(0,14),...D.sections[7].rows,
 ...D.sections[9].rows.flatMap(p=>[{icon:p.icon},{icon:p.partner}])
].map(b=>'p'+b.icon))
const recentArt=new Map(),pendingArt=new Map()
function loadVisual(k){
 if(!files[k]||A[k])return Promise.resolve()
 if(pendingArt.has(k))return pendingArt.get(k)
 const future=new Promise(ok=>{
  let im=new Image()
  im.onload=()=>{
   if(!/^p\d+$/.test(k)||fixedArt.has(k)||recentArt.has(k))A[k]=im
   pendingArt.delete(k);ok()
  }
  im.onerror=()=>{pendingArt.delete(k);ok()}
  im.src=files[k]
 })
 pendingArt.set(k,future)
 return future
}
function loadLaneStills(){
 return Promise.all(Object.keys(files).filter(k=>/^f\d+$/.test(k)).map(loadVisual))
}
function warmSquad(){warmPortraits(S.pick,D.sections[10].games)}
function warmPortraits(which,rows=D.sections[1].rows){
 for(const j of [which,(which+1)%rows.length,(which+rows.length-1)%rows.length]){
   const key='p'+rows[j].icon
   if(fixedArt.has(key))continue
   recentArt.delete(key);recentArt.set(key,1)
   while(recentArt.size>7){
    const old=recentArt.keys().next().value
    recentArt.delete(old);delete A[old]
   }
   loadVisual(key).then(()=>{if(drawing&&[3,6,11].includes(S.page)&&S.pick===j)paint()})
 }
}
async function start(){
 ctx=surface.getContext('2d',{alpha:false})
 setSize()
 // Draw a usable cover before decoding the map. Never interpose a loading screen.
 drawing=true;enter(0,1,false)
 for(const key of 'navChat navNote navShare navMenu navArrow box boxClose boxCloudR boxCloudL boxLight boxLine wave waveLight chapter tabGlow blue2 amber2 amber'.split(' ')){
   if(files[key])document.documentElement.style.setProperty('--'+key,'url("'+files[key]+'")')
 }
 $('sharePage').hidden=!(online||captureState||location.protocol==='file:'&&sharing)
 if(captureState)return renderShareFrame(JSON.parse(captureState.textContent))
 setupGuide()
 const refresh=()=>{if(S.page===0&&!prepared)paint()}
 for(const k of ['p'+D.sections[1].rows[0].icon,'player','amber','blue','logo','f1'])loadVisual(k).then(refresh)
 const decoded=Object.keys(files).filter(k=>!k.startsWith('extra')&&(!/^p\d+$/.test(k)||fixedArt.has(k)))
 const jobs=[]
 const relief=$('relief')
 const split=relief.textContent.startsWith('assets/')
 let want3D=true
 if(split){
   const probe=document.createElement('canvas')
   try{want3D=!!probe.getContext('webgl')}catch{want3D=false}
   if(want3D)jobs.push(fetch(relief.textContent.trim()).then(r=>{
     if(!r.ok)throw Error()
     return r.arrayBuffer()
   }).then(data=>{relief._value=new Uint8Array(data)}).catch(()=>{want3D=false}))
 }
 const textures=new Set(['floor','grove','mist','shade','units','unitAtlas'])
 const startArt=new Set(['p'+D.sections[1].rows[0].icon,'player','amber','blue','amber2','blue2','logo','gleam','starFX','shine','chapter','rays','navSkip','honor','dawn','f1'])
 const queue=[]
 for(const k of decoded){
   if(!split||startArt.has(k)||textures.has(k)&&want3D)jobs.push(loadVisual(k))
   else if(!textures.has(k)&&!/^f\d+$/.test(k))queue.push(k)
 }
 if(document.fonts)jobs.push(document.fonts.load('600 20px Year','王者荣耀').catch(()=>{}),document.fonts.load('400 20px ClientButton','竞猜模式浏览模式').catch(()=>{}))
 await Promise.all(jobs)
 try{valley=want3D?glValley():null}catch{valley=null}
 if(!valley){
   prepareDescent()
   if(split)await loadLaneStills()
 }
 if(split){
   queue.sort((a,b)=>Number(printArt.includes(b))-Number(printArt.includes(a)))
   const next=async()=>{
    while(queue.length){
     await loadVisual(queue.shift())
     if(drawing&&S.page>0)paint()
    }
   }
   for(let n=0;n<6;n++)next()
 }
 prepared=true;$('sharePage').disabled=false;paint()
 if(pendingMode)chooseMode(pendingMode)
 frame=requestAnimationFrame(tick)
}
