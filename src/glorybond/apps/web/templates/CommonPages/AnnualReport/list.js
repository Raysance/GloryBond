// Keep one gallery and one selection for rendering, accessible controls and follow-ups.
let heroOrder='n'
function showHeroes(){
 $('filterHero').value=''
 listHeroes()
 $('roster').showModal()
 $('rosterList').scrollTop=0
}
function listHeroes(){
 const filter=$('filterHero').value.trim()
 const rows=D.sections[1].rows
 const list=rows.map((p,i)=>[p,i]).filter(([p])=>p.name.includes(filter))
   .sort(([a,i],[b,j])=>b[heroOrder]-a[heroOrder]||i-j)
 const entries=list.map(([p,i])=>{
   const btn=makeButton('',()=>{
     $('roster').close()
     action(['pick',i])
   })
   const im=document.createElement('img')
   im.src=files[p.icon];im.alt='';im.width=48;im.height=48
   const tag=document.createElement('span'),sub=document.createElement('small')
   tag.textContent=p.name
   sub.textContent=heroOrder==='mvp'?p.mvp+' 次':heroOrder==='w'?p.w+' 胜':p.n+' 局'
   btn.dataset.key=p.icon
   btn.setAttribute('aria-current',String(i===S.pick))
   btn.setAttribute('aria-label',p.name+'，'+sub.textContent)
   btn.append(im,tag,sub)
   return btn
 })
 $('rosterList').replaceChildren(...entries)
 $('rosterList').scrollTop=0
 $('noHero').hidden=!!entries.length
 for(const opt of $('sortHeroes').children)opt.setAttribute('aria-pressed',String(opt.dataset.by===heroOrder))
}
$('filterHero').oninput=listHeroes
$('filterHero').onkeydown=e=>{if(e.key==='Enter'&&$('rosterList').childElementCount===1)$('rosterList').firstChild.click()}
for(const opt of $('sortHeroes').children)opt.onclick=()=>{heroOrder=opt.dataset.by;listHeroes()}
let mateOrder='n'
function showMates(){
 mateOrder='n'
 listMates()
 $('squadBook').showModal()
}
function listMates(){
 const rows=D.sections[3].rows
 const rated=p=>book.opponents.get(p.name)
 const eligible=(p,by)=>by==='rate'?p.n>=minimumShared:by==='power'?rated(p)?.n>=minimumShared:true
 const metric=p=>mateOrder==='rate'?p.w/p.n:mateOrder==='power'?rated(p).mean:p[mateOrder]
 const sorted=rows.filter(p=>eligible(p,mateOrder)).sort((a,b)=>metric(b)-metric(a)||b.n-a.n)
 $('mateList').replaceChildren(...sorted.map((p,index)=>{
  const btn=makeButton('',()=>{
    $('squadBook').close()
    const i=rows.indexOf(p)
    if(S.page===12){action(['pick',i]);S.bookDetail=true;paint();return}
    if(book.all.length)return openRounds({mate:p.name})
    if(i<5)action(['pick',i])
    openInquiry({mate:p.name})
  })
  const rank=document.createElement('small'),names=document.createElement('span'),summary=document.createElement('strong')
  rank.textContent=two(index+1)
  names.textContent=p.name
  summary.textContent=mateOrder==='days'?p.days+' 天':mateOrder==='theirs'?p.theirs+' 次':
    mateOrder==='rate'?p.n+' 局  ·  '+ratio(p.w,p.n):
    mateOrder==='power'?rated(p).n+' 局  ·  '+rated(p).mean.toFixed(2):p.n+' 局  ·  '+p.w+' 胜'
  btn.append(rank,names,summary)
  btn.setAttribute('aria-label',p.name+'，'+summary.textContent+'，查看同队战绩')
  return btn
 }))
 $('mateList').scrollTop=0
 $('teamNote').textContent=mateOrder==='theirs'?'只统计同队时搭档拿到的 MVP，含败方。':
   mateOrder==='rate'?'按同队胜率排序，至少一起打过 '+minimumShared+' 局。':
   mateOrder==='power'?'按对手平均底蕴排序，至少有 '+minimumShared+' 局有效记录。':'点名字看同队战绩。'
 for(const opt of $('mateTab').children){
   opt.hidden=!rows.some(p=>eligible(p,opt.dataset.by))
   opt.setAttribute('aria-pressed',String(opt.dataset.by===mateOrder))
 }
}
for(const opt of $('mateTab').children)opt.onclick=()=>{mateOrder=opt.dataset.by;listMates()}
