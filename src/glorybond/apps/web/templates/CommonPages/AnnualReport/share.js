// Only the current report selection crosses the network. Chat, DOM and pixels stay local.
function shareSelection(){
 const answers=order.flatMap(p=>questionOrder[p]).map(k=>S.guesses[k]).filter(i=>i>=0)
 return {
   edition:shareEdition,page:S.page,pick:S.pick,mode:S.mode,answers,
   feedback:S.feedback?.review?'recap':S.feedback?'answer':'',
   detail:S.page===12&&!!S.bookDetail,uncovered:S.page===7&&!!S.revealed[S.pick],
   emphasis:S.page===3&&!!S.just,sound:soundOn
 }
}
let shareTimer
function shareNotice(text,delay=2600){
 const notice=$('shareNotice')
 clearTimeout(shareTimer)
 notice.textContent=text;notice.hidden=false
 if(delay)shareTimer=setTimeout(()=>{notice.hidden=true},delay)
}
async function sharePage(){
 const button=$('sharePage')
 if(!prepared||idle()||button.disabled||captureState||S.cross&&S.progress<.84)return
 const state=shareSelection()
 if(!online){
   if(!sharing||navigator.onLine===false)return shareNotice('联网后可分享至 QQ 群')
   // A local file has no site credentials. Restore this selection on the trusted origin.
   location.assign(sharing.url+'#view.'+btoa(JSON.stringify(state)))
   return
 }
 button.disabled=true
 button.setAttribute('aria-busy','true')
 shareNotice('正在生成群聊截图…',0)
 const stop=new AbortController(),timer=setTimeout(()=>stop.abort(),18000)
 try{
   const res=await fetch('share',{method:'POST',credentials:'same-origin',redirect:'error',
    headers:{'Content-Type':'application/json','Authorization':queryAuth(),'X-Annual-Action':'1'},
    body:JSON.stringify(state),signal:stop.signal})
   if(res.ok&&res.status===202){
     shareNotice('截图已提交，稍后在 QQ 群里查看')
   }else if(res.status===429)shareNotice('分享太快了，请稍等几秒')
   else if([403,409,410].includes(res.status))shareNotice('请重新打开年报后再分享')
   else shareNotice('截图分享失败，请稍后再试')
 }catch{
   shareNotice('未能确认发送结果，请先查看群聊')
 }finally{
   clearTimeout(timer)
   button.removeAttribute('aria-busy')
   button.disabled=false
 }
}
$('sharePage').onclick=sharePage

function restoreShareView(v){
 if(v.edition!==shareEdition||!validPick(v.page,v.pick)||!['','direct','quiz'].includes(v.mode))return false
 const keys=order.flatMap(p=>questionOrder[p])
 if(!Array.isArray(v.answers)||v.answers.length>keys.length||v.mode!=='quiz'&&v.answers.length)return false
 const state=fresh(v.mode)
 for(const [j,answer] of v.answers.entries()){
   const key=keys[j]
   if(!Number.isInteger(answer)||answer<0||answer>=questions[key].options.length)return false
   state.guesses[key]=answer
   markAnswer(state,questions,answer,key)
   if(key===10)state.pairAnswer=answer
 }
 const last=keys[v.answers.length-1],review=v.feedback==='recap'
 if(v.feedback&&(!v.answers.length||(review?!quizCaption(state,questions):!questionOrder[v.page].includes(last))))return false
 const before=S
 S=state
 if(!canEnter(v.page)){S=before;return false}
 if(v.page===7)S.revealed[v.pick]=!!v.uncovered
 picks=defaults();picks[v.page]=v.pick
 enter(v.page,1,false)
 if(v.feedback)S.feedback={key:last,review}
 if(v.page===12)S.bookDetail=!!v.detail
 if(v.emphasis&&v.page===3&&questions[last]?.correct===v.pick&&questionOrder[3].includes(last))S.just=questions[last].metric
 S.verseAt=null
 selectPoint();paint()
 return true
}
function resumeShareView(){
 if(!shortLink||!location.hash.startsWith('#view.'))return
 const fragment=location.hash.slice(6)
 history.replaceState(null,'',location.pathname+location.search)
 try{
   if(fragment.length<=1200&&restoreShareView(JSON.parse(atob(fragment)))){
     return shareNotice('点右上角分享至 QQ 群')
   }
 }catch{}
 shareNotice('年报已更新，请重新选一页')
}
// A private, network-free copy of the published HTML is rendered at phone size.
// Wait for the selected art, both fonts and the DOM quiz recap before exposing a frame.
async function renderShareFrame(v){
 if(!restoreShareView(v))throw Error('Invalid annual selection')
 const art=new Set()
 const parts=D.sections,i=S.pick
 const add=row=>{if(row?.icon)art.add('p'+row.icon)}
 if(S.page===0)add(parts[1].rows[0])
 if(S.page===3)add(parts[1].rows[i])
 if(S.page===5)parts[3].rows.slice(0,5).forEach(add)
 if(S.page===6)add(parts[6].run[i])
 if(S.page===7)add(parts[7].rows[i])
 if(S.page===8){add(parts[8].rows[i].first);add(parts[1].rows[0])}
 if(S.page===9)parts[1].rows.slice(0,3).forEach(add)
 if(S.page===10){const pair=parts[9].rows[i];add(pair);art.add('p'+pair.partner)}
 if(S.page===11)add(parts[10].games[i])
 currentQuestion()?.options.forEach(add)
 for(const key of art)fixedArt.add(key)
 const needed=Object.keys(files).filter(k=>{
   if(/^p\d+$/.test(k))return art.has(k)
   if(/^f\d+$/.test(k))return k==='f1'||S.page===4&&k==='f'+(4+i)
   return !k.startsWith('extra')&&!['floor','grove','mist','shade','units','unitAtlas'].includes(k)
 })
 await Promise.all([document.fonts.load('600 20px Year','王者荣耀'),
   document.fonts.load('400 20px ClientButton','竞猜模式浏览模式'),...needed.map(loadVisual)])
 if(needed.some(key=>!A[key]))throw Error('Missing annual media')
 if(S.page===7&&!waiting())prepareMask()
 $('sound').setAttribute('aria-pressed',String(v.sound))
 $('sharePage').disabled=false
 T=2;setSize();selectPoint()
 await document.fonts.ready
 paint()
 // The renderer discards this readiness strip before sending the picture.
 document.documentElement.dataset.captured='true'
}
