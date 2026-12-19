let filters={},serial=0,controller=null,turn=''
const questionHint=$('question').placeholder
const querySession=shortLink?Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,'0')).join(''):''
function queryAuth(){
 if(!shortLink)return 'Bearer '+location.hash.slice(1)
 const key=new URL(sharing.url).searchParams.get('key')
 return 'Annual '+key+'.'+querySession
}
const chipText=(k,v)=>({mate:'和'+v+'同队',partnerHero:'搭档用'+v,month:v+' 月',hour:v+' 点'})[k]||String(v)
function cancelQuery(){
 ++serial;controller?.abort();controller=null
}
let pendingReply=null,activeScope=''
function chatBottom(){
 const box=$('bodytext')
 box.scrollTop=box.scrollHeight
}
function replyText(el,text){
 const box=$('bodytext'),follow=box.scrollHeight-box.scrollTop-box.clientHeight<50
 el.textContent=text
 if(follow)chatBottom()
}
function stopChat(){
 cancelQuery()
 if(pendingReply){
   const {pair,q}=pendingReply
   if(!$('question').value)$('question').value=q
   pair.remove()
   pendingReply=null
 }
 $('send').disabled=false
}
function alignBox(){
 const viewport=window.visualViewport
 const h=viewport?.height||innerHeight
 $('askbox').style.setProperty('--visible',h+'px')
 $('askbox').style.setProperty('--offset',((viewport?.offsetTop||0)+h/2)+'px')
}
window.visualViewport?.addEventListener('resize',alignBox)
window.visualViewport?.addEventListener('scroll',alignBox)
function chips(){
 $('asktitle').textContent=online?'问 AI':'离线汇总'
 $('chips').replaceChildren(...Object.entries(filters).map(([k,v])=>{
   const name=k==='match'?roundLabel(book.at.get(v)||{time:v}):chipText(k,v)
   const chip=makeButton(name,()=>{
     const scope={...filters};delete scope[k]
     if(k==='mate')delete scope.partnerHero
     openInquiry(scope)
   })
   const clear=document.createElement('span');clear.textContent='×'
   chip.setAttribute('aria-label','移除条件 '+name);chip.append(clear);return chip
 }))
 $('ideas').hidden=online
 if(online)return
 let ideas=['胜率','MVP 次数','场次']
 if(filters.match)ideas=D.sections[10].games.some(g=>g.time===filters.match)?['这局战绩','这局队友','谁拿了 MVP']:['这局战绩']
 else if(filters.partnerHero)ideas=['胜率','哪几天一起打的','各拿了几次 MVP']
 else if(filters.mate&&filters.month)ideas=['一起打了几局']
 else if(filters.mate)ideas=['一起赢了几局','各拿了几次 MVP','一起打了多少天']
 else if(filters.hour!=null)ideas=['有群友同队多少局','和谁打得最多']
 else if(filters.month)ideas=['胜率','和谁打得最多']
 $('ideas').replaceChildren(...ideas.map(q=>makeButton(q,()=>inquire(q))))
}
function offline(q,f){
 const r=D.sections,keys=Object.keys(f)
 const unsupported={text:'离线版可以看当前选项的汇总。其他问题请用在线链接。'}
 let b=D.summary
 if(f.partnerHero){
  b=r[3].rows.find(t=>t.name===f.mate)?.pair
  if(b&&(f.hero&&b.hero!==f.hero||b.other!==f.partnerHero))return unsupported
  if(!b)return unsupported
  if(q==='哪几天一起打的')return {text:b.dates.join('、')+'，共 '+b.days+' 天。',count:b.n}
 }else if(f.mate&&f.month){
   const peer=r[3].rows.find(t=>t.name===f.mate)
   if(!peer)return unsupported
   return {text:f.month+' 月和 '+peer.name+' 同队 '+peer.months[f.month-1]+' 局。'}
 }else if(keys.length>1)return {text:'请用在线版继续查这组条件。'}
 else if(f.match){
   const m=[...r[10].games,...r[6].run,...r[7].rows,...r[8].rows.flatMap(t=>[t.first,t.last]),...r[3].rows.map(t=>t.latest)].find(g=>g.time===f.match)
   if(!m)return unsupported
   if(m.picks&&q==='这局队友')return {text:r[10].names.map((name,i)=>name+'　'+m.picks[i+1].name).join('\n'),count:1}
   if(m.picks&&q==='谁拿了 MVP'){
    const index=m.picks.findIndex(p=>p.mvp)
    return {text:index<0?'没有可确认的 MVP。':[D.gameName,...r[10].names][index]+'  ·  '+m.picks[index].name,count:1}
   }
   if(q!=='这局战绩')return unsupported
   return {text:m.name+' · '+(m.won?'胜利':'失败')+'\n'+m.k+' / '+m.d+' / '+m.a+' · 评分 '+grade(m.score,1),count:1}
 }else if(f.hour!=null||f.month){
   const hour=f.hour!=null,idx=hour?f.hour:f.month-1
   const near=(hour?r[4]:r[0]).company[idx]
   const [n,w]=hour?r[4].hours[idx]:r[0].months[idx]
   if(q==='和谁打得最多')return {text:peerLine(near)||'没有可确认的同队群友。',count:n}
   if(q==='有群友同队多少局')return {text:n+' 局里，'+near.n+' 局有群友同队。',count:n}
   if(hour)return unsupported
   b={n,w}
 }else if(f.hero||f.lane||f.mate)b=r[f.hero?1:f.lane?2:3].rows.find(s=>s.name===(f.hero||f.lane||f.mate))
 if(!b)return unsupported
 if(!b.n)return {text:'这个范围里没有对局。',count:0}
 if(f.mate&&q==='各拿了几次 MVP')return {text:'你拿了 '+b.mvp+' 次，'+f.mate+' 拿了 '+b.theirs+' 次。',count:b.n}
 if(f.mate&&q==='一起打了多少天')return {text:'和 '+f.mate+' 一起打了 '+b.days+' 天。'}
 if(q==='MVP 次数')return {text:'拿到 '+b.mvp+' 次 MVP。',count:b.n}
 if(q==='场次')return {text:b.n+' 局。'}
 return {text:b.n+' 局，'+b.w+' 胜，胜率 '+ratio(b.w,b.n)+'。'+(b.mvp!=null?'你拿了 '+b.mvp+' 次 MVP。':''),count:b.n}
}
async function liveQuestion(q,ticket,answer){
 const client=controller=new AbortController(),timeout=setTimeout(()=>client.abort(),30000)
 let result=null,stream=''
 function receive(line){
   if(!line.trim()||ticket!==serial)return
   const packet=JSON.parse(line)
   if(packet.kind==='delta'&&packet.value){answer.classList.remove('writing');stream+=packet.value;replyText(answer,stream)}
   if(packet.kind==='done')result=packet.value
   if(packet.kind==='error')throw Error('server')
 }
 try{
  const response=await fetch('ask',{method:'POST',credentials:'omit',cache:'no-store',
   headers:{Authorization:queryAuth(),'Content-Type':'application/json'},
   body:JSON.stringify({q,scope:filters,turn}),signal:client.signal})
  if(!response.ok)throw Error(String(response.status))
  if(response.body?.getReader&&window.TextDecoder){
   const read=response.body.getReader(),decoder=new TextDecoder()
   let pending=''
   while(true){
    const {value,done}=await read.read()
    if(ticket!==serial){read.cancel().catch(()=>{});return}
    pending+=decoder.decode(value,{stream:!done})
    const lines=pending.split('\n');pending=lines.pop()
    lines.forEach(receive)
    if(done){if(pending)receive(pending);break}
   }
  }else (await response.text()).split('\n').forEach(receive)
  if(!result?.text)throw Error('empty')
  return result
 }finally{
   clearTimeout(timeout)
   if(controller===client)controller=null
 }
}
async function inquire(q,again=null){
 q=q.trim();if(!q||pendingReply)return
 const ticket=++serial
 const log=$('bodytext'),pair=again||document.createElement('div')
 pair.className='exchange'
 const question=document.createElement('div'),answer=document.createElement('div')
 question.className='mine';question.textContent=q
 answer.className='theirs writing';answer.setAttribute('aria-label','AI 正在回答')
 pair.replaceChildren(question,answer)
 if(!again){
   log.querySelectorAll('.tryAgain').forEach(el=>el.remove())
   log.append(pair);$('question').value=''
   if(log.childElementCount>30)log.firstElementChild.remove()
 }
 pendingReply={pair,q}
 $('send').disabled=true;chatBottom()
 try{
  const r=online?await liveQuestion(q,ticket,answer):offline(q,filters)
  if(ticket!==serial)return
  if(online)turn=r.turn||''
  answer.classList.remove('writing');answer.removeAttribute('aria-label')
  replyText(answer,r.text)
  const stamps=filters.match?[filters.match]:r.matches||[]
  if(!$('battle').open)for(const stamp of stamps){
    const g=book.at.get(stamp)
    if(!g)continue
    const link=makeButton(joinNotes(g.mode,g.time),()=>openBattle(g))
    link.className='chatRound'
    pair.append(link)
  }
  if(stamps.length)chatBottom()
  if(online)$('question').placeholder='接着问…'
 }catch(e){
  if(ticket===serial){
   answer.classList.remove('writing');answer.removeAttribute('aria-label')
   replyText(answer,e.message==='429'?'查询太快了，稍后再试。':['403','410'].includes(e.message)?'链接已失效，请重新获取年报。':e.message==='400'?'当前选项已失效，请移除后重试。':'这次没查到结果。')
   if(!['403','410','400'].includes(e.message)){
    const retry=makeButton('重试',()=>inquire(q,pair))
    retry.className='tryAgain';pair.append(retry);chatBottom()
   }
  }
 }finally{
  if(ticket===serial){pendingReply=null;$('send').disabled=false}
 }
}
$('ask').onclick=()=>{
 if(waiting())return
 if(!online&&canOpenAI){
   location.assign(sharing.url+'#ask.'+S.page+'.'+S.pick+'.'+Number(!!Object.keys(selection).length))
   return
 }
 openInquiry(selection)
}
$('askbox').addEventListener('close',()=>{if(!$('askbox').open)stopChat()})
function openInquiry(scope){
 if(waiting())return
 stopChat()
 const current=JSON.stringify(scope,Object.keys(scope).sort())
 if(current!==activeScope){
    activeScope=current;turn=''
    $('bodytext').replaceChildren()
    $('question').value=''
    $('question').placeholder=questionHint
 }
 filters={...scope};chips()
 $('inquiry').hidden=!online
 alignBox()
 if(!$('askbox').open)$('askbox').showModal()
 chatBottom()
 if(online)$('question').focus({preventScroll:true})
}
$('inquiry').onsubmit=e=>{e.preventDefault();if(online&&!$('send').disabled)inquire($('question').value)}
function resumeInquiry(){
 if(!shortLink)return
 const token=/^#round\.(\d{2})(\d{2})(\d{2})(\d{2})$/.exec(location.hash)
 if(token){
   history.replaceState(null,'',location.pathname+location.search)
   const time=token[1]+'.'+token[2]+' '+token[3]+':'+token[4]
   if(book.at.get(time))openInquiry({match:time})
   return
 }
 const match=/^#ask\.([0-9]{1,2})\.([0-9]{1,4})\.([01])$/.exec(location.hash)
 if(!match)return
 history.replaceState(null,'',location.pathname+location.search)
 const page=Number(match[1]),idx=Number(match[2]),a=D.sections
 const lengths=[1,12,24,a[1].rows.length,a[2].rows.length,min(5,a[3].rows.length),
  a[6].run.length,a[7].rows.length,a[8].rows.length,1,a[9].rows.length,a[10].games.length,a[3].rows.length]
 if(!order.includes(page)||idx>=lengths[page])return
 S=fresh(page?'direct':'');picks=defaults();picks[page]=idx
 enter(page,1,false)
 openInquiry(match[3]==='1'?selection:{})
}
start().then(resumeInquiry).catch(()=>{$('failure').hidden=false})
