// Only this role's archived rounds are in the book. All references are local to its page.
const joinNotes=(...words)=>words.filter(Boolean).join('  ·  ')
const elapsedLabel=g=>g.duration?Math.floor(g.duration/60)+':'+two(g.duration%60):''
const roundLabel=g=>joinNotes(g.mode,g.time)
const roundClue=g=>joinNotes(g.mode,g.lane,elapsedLabel(g),g.won?'胜利':'失败')
const modeLabel=a=>a?.mode? a.mode+' '+a.count+' 局':''
function makeBook(b){
 const all=[],at=new Map(),opponents=new Map()
 if(b){
   for(const [time,mode,duration,won,hero,lane,mvp,kills,deaths,assists,peers,power] of b.games){
     const game={time,mode:b.mode[mode]||'',won:!!won,duration,
       me:{hero:b.hero[hero],lane:b.lane[lane]||'',mvp,kills,deaths,assists},
       mates:new Map(peers.map(([name,partner])=>[b.mate[name],b.hero[partner]]))}
     all.push(game)
     at.set(time,at.has(time)?null:game)
     if(Number.isFinite(power)&&power>0)for(const name of game.mates.keys()){
       const row=opponents.get(name)||{n:0,total:0}
       row.total+=power;row.n++
       opponents.set(name,row)
     }
   }
 }
 function select(scope){
   return all.filter(g=>(!scope.match||scope.match===g.time)
     &&(!scope.hero||scope.hero===g.me.hero)&&(!scope.lane||scope.lane===g.me.lane)
     &&(!scope.mate||g.mates.has(scope.mate))
     &&(!scope.partnerHero||g.mates.get(scope.mate)===scope.partnerHero)
     &&(scope.month==null||scope.month===Number(g.time.slice(0,2)))
     &&(scope.hour==null||scope.hour===Number(g.time.slice(6,8))))
 }
 for(const row of opponents.values())row.mean=row.total/row.n
 return {all,at,select,opponents}
}
function roundLink(id,g,x,y,w,h=38){
 if(!g||!book.at.has(g.time))return
 stop(id,x,y,w,h,roundLabel(g)+'，查看对局详情',['match',g.time])
}
function node(tag,cls,value){
 const n=document.createElement(tag)
 if(cls)n.className=cls
 if(value!=null)n.textContent=value
 return n
}
function roundImage(name){
 const key=matchArt[name],src=files[key]
 const img=node('img','match-hero')
 img.alt=name||'';img.title=name||''
 if(src){img.src=src;img.decoding='async';return img}
 return node('span','match-missing',name||'—')
}
const kdText=p=>[p.kills,p.deaths,p.assists].map(n=>n??'—').join(' / ')
function listScope(scope){
 const a=scope.month?scope.month+' 月':scope.hour!=null?scope.hour+' 点':''
 return joinNotes(a,scope.lane,scope.hero,scope.mate&&'和'+scope.mate+'同队',scope.partnerHero)
}
function matchRow(g){
 const el=makeButton('',()=>openBattle(g))
 el.className='matchRow'
 const side=node('span','rowInfo'),numbers=node('span','rowScore')
 side.append(node('b','',g.mode||'正式 5v5'),node('small','',g.time))
 numbers.append(node('b','',kdText(g.me)),node('small','',joinNotes(g.me.mvp?'MVP':g.me.lane,elapsedLabel(g))))
 el.append(roundImage(g.me.hero),side,numbers,node('b',g.won?'won':'lost',g.won?'胜':'负'),node('span','go','›'))
 el.setAttribute('aria-label',joinNotes(roundLabel(g),g.me.hero,g.won?'胜利':'失败',kdText(g.me),'查看对局详情'))
 return el
}
function openRounds(scope={}){
 if(waiting()||S.feedback||!book.all.length)return
 const games=book.select(scope).reverse()
 if(!games.length)return
 if(games.length===1)return openBattle(games[0])
 const box=$('matchList'),list=$('matchResults'),modes=$('matchModes')
 const totals=new Map()
 for(const g of games)totals.set(g.mode,(totals.get(g.mode)||0)+1)
 const tabs=[[null,games.length],...Array.from(totals).sort((a,b)=>b[1]-a[1])]
 function show(mode){
   const batch=mode==null?games:games.filter(g=>g.mode===mode)
   const label=listScope(scope)
   $('matchTitle').textContent=label||'全年对局'
   for(const [i,el] of Array.from(modes.children).entries())el.setAttribute('aria-pressed',String(tabs[i][0]===mode))
   const wins=batch.filter(g=>g.won).length
   list.replaceChildren(node('div','matchTotals',batch.length+' 局   ·   '+wins+' 胜 '+(batch.length-wins)+' 负   ·   胜率 '+ratio(wins,batch.length)))
   let n=0
   const more=makeButton('查看更多',append)
   more.className='matchMore'
   function append(){
    more.remove()
    const end=Math.min(n+20,batch.length)
    for(;n<end;n++)list.append(matchRow(batch[n]))
    if(n<batch.length)list.append(more)
   }
   append();list.scrollTop=0
   list.onscroll=()=>{if(n<batch.length&&list.scrollHeight-list.scrollTop-list.clientHeight<220)append()}
 }
 modes.replaceChildren(...tabs.map(([mode,count])=>makeButton((mode==null?'全部':mode||'未标明')+' '+count,()=>show(mode))))
 modes.hidden=totals.size<2
 show(null);box.showModal();modes.scrollLeft=0
}
function openBattle(game){
 if(waiting()||S.feedback||!game)return
 const g=typeof game==='string'?book.at.get(game):game
 if(!g)return
 const dialog=$('battle'),body=$('battleBody')
 if(dialog.open)return
 $('battleTitle').textContent=g.mode||'对局详情'
 if(!sharing||navigator.onLine===false){
   body.replaceChildren(node('p','matchUnavailable',sharing?'联网后可查看这局详情':'此战报未公开单局详情'))
   dialog.showModal()
   return
 }
 const url=new URL('/annual/battle',sharing.url)
 url.searchParams.set('key',new URL(sharing.url).searchParams.get('key'))
 url.searchParams.set('at',g.time.replace(/[^0-9]/g,''))
 const frame=node('iframe')
 frame.title=roundLabel(g)
 frame.referrerPolicy='no-referrer'
 frame.src=url.href
 function receive(event){
   if(event.source!==frame.contentWindow||event.origin!==url.origin||!dialog.open)return
   if(event.data==='battle:close'){strike('cancel');dialog.close()}
   if(event.data!=='battle:ask')return
   strike('click')
   if(!online)return location.assign(sharing.url+'#round.'+url.searchParams.get('at'))
   if($('askbox').open)return dialog.close()
   openInquiry({match:g.time})
 }
 window.addEventListener('message',receive)
 dialog.onclose=()=>{window.removeEventListener('message',receive);frame.remove()}
 body.replaceChildren(frame)
 dialog.showModal()
}
function syncRounds(){
 const btn=$('rounds')
 const one=!!selection.match
 btn.hidden=!book.all.length||!S.mode||S.page===0||waiting()||!!S.feedback||
   S.page===7&&!S.revealed?.[S.pick]||!book.select(selection).length
 btn.textContent=one?'本局详情':'对局明细'
 btn.onclick=()=>one?openBattle(selection.match):openRounds(selection)
}
