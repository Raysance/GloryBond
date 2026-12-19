// First visit only. A restored selection or question goes straight to its destination.
function setupGuide(){
 const key='hok:2026-report:guide'
 const guide=$('guide'),body=$('guideBody'),focus=$('guideFocus')
 const rows=Array.from($('guideTools').children)
 const position=()=>{
   if(!guide.open)return
   const nav=world.querySelector('nav').getBoundingClientRect()
   const compact=S.page!==0||guide.clientHeight<480
   guide.toggleAttribute('data-compact',compact)
   if(compact)return
   const left=nav.left,top=nav.top,ask=$('ask').getBoundingClientRect()
   Object.assign(body.style,{width:nav.width+'px',marginTop:top+'px'})
   Object.assign(focus.style,{left:(ask.left-left-3)+'px',height:(nav.height+6)+'px'})
   for(const row of rows){
     const button=$(row.dataset.tool).getBoundingClientRect()
     row.style.setProperty('--anchor',button.left-left+button.width/2+'px')
   }
 }
 const open=()=>{
   if(guide.open||idle()||captureState)return
   $('guideDone').textContent=S.page?'返回战报':'知道了'
   guide.showModal()
   world.setAttribute('data-guiding','')
   guide.focus()
   position()
   guide.scrollTop=0
   try{localStorage.setItem(key,'1')}catch{}
 }
 const ask=rows[0]
 if(!canOpenAI){
   ask.querySelector('b').textContent='离线汇总'
   ask.querySelector('span').textContent='看本页统计'
 }
 rows[1].hidden=$('sharePage').hidden
 if(!online)rows[1].querySelector('span').textContent='联网后分享至 QQ 群'
 $('guideReading').firstElementChild.hidden=!book.all.length
 guide.addEventListener('close',()=>world.removeAttribute('data-guiding'))
 $('guideDone').onclick=()=>guide.close()
 $('guideOpen').onclick=open
 $('guideAgain').onclick=()=>{$('menu').close();open()}
 window.addEventListener('resize',position)
 document.fonts?.ready.then(position)
 if(typeof ResizeObserver==='function'){
   const observer=new ResizeObserver(position)
   for(const row of rows)observer.observe($(row.dataset.tool))
 }
 if(shortLink&&/^#(view|round|ask)\./.test(location.hash))return
 try{if(localStorage.getItem(key)==='1')return}catch{}
 open()
}
