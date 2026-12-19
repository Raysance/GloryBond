// The hourly chart, teammate book and calendar always open directly.
function reportQuestions(report,opponents=new Map()){
 const a=report.sections,chapters=new Set([...report.personal,...report.shared])
 const questions={},heroes=a[1].rows,mates=a[3].rows
 function add(page,correct,detail={}){
  if(chapters.has(page)&&Number.isInteger(correct)&&correct>=0)questions[page]={correct,...detail}
 }
 const first=a[0].first,run=a[6],duo=a[9],squad=a[10].games.at(-1)
 const find=(list,name)=>list.find(v=>v.name===name)||{name}
 if(first?.choices.length===3)add(1,first.choices.indexOf(first.name),{
    title:'今年第一局，你选了谁？',options:first.choices.map(name=>find(heroes,name)),
    detail:[first.mode,first.time].filter(Boolean).join('  ·  ')
 })
 const trio=heroes.slice(0,3)
 const scores=trio.filter(h=>h.n>0&&Number.isFinite(h.score)).map(h=>({...h,score:+h.score.toFixed(2)}))
 const bestScore=unique(scores,'score')?.[0]
 if(chapters.has(3)&&bestScore)questions.heroScore={
   page:3,metric:'score',recap:'谁的场均评分最高？',title:'出场最多的三位英雄里，谁的场均评分最高？',
   options:scores,correct:scores.indexOf(bestScore),
   detail:'出场 '+bestScore.n+' 局，场均评分 '+bestScore.score.toFixed(2)
 }
 const records=trio.filter(h=>h.n>=10&&Number.isFinite(h.w)).map(h=>({...h,rate:+(h.w*100/h.n).toFixed(2)}))
 const mostWins=unique(records,'rate')?.[0]
 if(mostWins)add(3,records.indexOf(mostWins),{title:'出场最多的三位英雄里，用谁时胜率最高？',
    metric:'rate',recap:'用谁时胜率最高？',options:records,detail:mostWins.w+' 胜 '+(mostWins.n-mostWins.w)+' 负，胜率 '+mostWins.rate.toFixed(2)+'%'})
 const streak=streakQuestion(run.run)
 if(streak)add(6,streak.correct,streak)
 if(duo.choice.length){
   const pair=duo.rows[duo.featured]
   add(10,duo.choice.indexOf(pair.mate),{title:'你拿'+pair.hero+'，谁选了'+pair.other+'？',
      options:duo.choice.map(name=>find(mates,name)),detail:'你们用这对组合打了 '+pair.n+' 局，赢了 '+pair.w+' 局'})
 }
 if(squad&&squad.picks.length>2&&squad.picks.filter(p=>p.mvp).length===1){
   const people=[report.gameName,...(a[10].names||[])]
   add(11,squad.picks.findIndex(p=>p.mvp),{title:'这一局，谁拿了 MVP？',recap:squad.time+' 的 MVP',
     options:squad.picks.map((p,i)=>({name:people[i],icon:p.icon,hero:p.name})),
     detail:[squad.mode,squad.time].filter(Boolean).join('  ·  ')})
 }
 function unique(rows,metric){
  const ranked=rows.slice().sort((x,y)=>y[metric]-x[metric])
  return ranked.length>=3&&ranked[0][metric]>ranked[1][metric]?ranked:null
 }
 function cards(page,kind,title,hint,answer,others,detail,target){
  const pool=[]
  for(const row of others){
   if(row.name!==answer.name&&!pool.some(r=>r.name===row.name))pool.push(row)
   if(pool.length===2)break
  }
  if(pool.length!==2)return
  const correct=(report.summary.n+page*7+answer.name.codePointAt(0))%3
  pool.splice(correct,0,answer)
  add(page,correct,{kind,title,hint,options:pool,detail,target})
 }
 const metrics=[['days','谁和你同队的天数最多？',b=>'有 '+b.days+' 天一起打过'],
                ['n','谁和你一起打得最多？',b=>'一起打了 '+b.n+' 局']]
 for(const [field,title,caption] of metrics){
   const ranked=unique(mates,field)
   if(!ranked)continue
   const first=ranked[0],idx=mates.indexOf(first)
   if(idx>=5)continue
   cards(5,'mate',title,'',first,ranked,caption(first),idx)
   if(questions[5]&&first.common?.mode){
     questions[5].clue='你们一起打过 '+first.common.count+' 局'+first.common.mode
   }
   break
 }
 const picks=trio.filter(row=>row.n>=10&&Number.isFinite(row.mvp))
 const top=unique(picks.map(row=>({...row,rate:+(100*row.mvp/row.n).toFixed(2)})),'rate')
 if(top&&a[7].rows.length){
   const best=top[0]
   cards(7,'hero', '用谁拿 MVP 的比例最高？','只比较今年出场最多的三位英雄',
      best,top,best.n+' 局里拿了 '+best.mvp+' 次 MVP',0)
 }
 if(chapters.has(5)){
   addComparisons(questions,5,'wins',mates.map(m=>({
     ...m,sample:m.n,value:Number((100*m.w/m.n).toFixed(2))
   })),report.summary.n)
   for(const [index,metric] of ['carryWins','carryLosses'].entries()){
     const ranked=unique(mates.filter(m=>Number.isInteger(m[metric])),metric)
     if(!ranked||ranked[0][metric]<=0)continue
     const won=metric==='carryWins',answer=ranked[0]
     const options=ranked.slice(1,3)
     const correct=(report.summary.n+index+answer.name.codePointAt(0))%3
     options.splice(correct,0,answer)
     const recap=won?'你被谁带飞最多？':'你被谁吃分最多？'
     questions[metric]={
       page:5,kind:'comparison',metric,correct,recap,counted:true,
       title:(won?'赢下':'输掉')+'的对局里，'+recap,
       hint:won?'队友评分全队第一，你排第四或第五':'你评分全队第一，队友排第四或第五',
       detail:won?'一起赢了 '+answer.w+' 局，你被带飞了 '+answer[metric]+' 次':
         '一起输了 '+(answer.n-answer.w)+' 局，你被吃分了 '+answer[metric]+' 次',
       options:options.map(m=>({...m,value:m[metric],sample:m.n}))
     }
   }
   const rated=mates.filter(m=>opponents.has(m.name)).map(m=>{
     const {mean,n}=opponents.get(m.name)
     return {...m,sample:n,value:Number(mean.toFixed(2))}
   })
   addComparisons(questions,chapters.has(11)?11:5,'rival',rated,report.summary.n)
 }
 return questions
}
function streakQuestion(run){
 if(run.length<3)return
 const lanes=['中路','游走','发育路','对抗路','打野']
 const counts=lanes.map(name=>({name,n:run.filter(g=>g.lane===name).length}))
 const pair=counts.filter(v=>v.n).sort((a,b)=>b.n-a.n).slice(0,2)
 if(pair.length!==2||!run.every(g=>lanes.includes(g.lane)))return
 const [a,b]=pair.sort((x,y)=>lanes.indexOf(x.name)-lanes.indexOf(y.name))
 return {
   title:a.name+'和'+b.name+'，哪边赢得多？',
   options:[a.name+'更多',b.name+'更多','一样多'].map(name=>({name})),
   detail:a.name+' '+a.n+' 局，'+b.name+' '+b.n+' 局',correct:a.n===b.n?2:a.n>b.n?0:1
 }
}
// Compare all eligible teammates. Ties are checked at the same precision the player sees.
const minimumShared=10
function addComparisons(pool,page,metric,rows,seed){
 const ranked=rows.filter(m=>m.sample>=minimumShared&&Number.isFinite(m.value)).sort((a,b)=>b.value-a.value)
 if(ranked.length<3)return
 const win=metric==='wins'
 for(const low of [false,true]){
   const sorted=low?ranked.slice().reverse():ranked
   const answer=sorted[0]
   if(answer.value===sorted[1].value)continue
   const end=low?'最低':'最高'
   // Prefer different plausible alternatives, without giving away the opposite extreme.
   const middle=sorted.slice(1,sorted.length>3?-1:undefined)
   const options=[middle[0],middle[Math.ceil(middle.length/2)]]
   const correct=(seed+(win?1:2)+(low?2:0)+answer.name.codePointAt(0))%3
   options.splice(correct,0,answer)
   const value=answer.value.toFixed(2)+(win?'%':'')
   pool[metric+(low?'Low':'High')]={
     page,metric,kind:'comparison',correct,options,
     recap:(win?'和谁同队胜率':'跟谁打，对手底蕴')+end+'？',
     title:'和谁同队时，'+(win?'胜率':'对手的平均底蕴')+end+'？',
     hint:win?'和你打满 '+minimumShared+' 局的队友，共 '+ranked.length+' 位':
       '同队时至少有 '+minimumShared+' 局底蕴记录，共 '+ranked.length+' 位队友',
     detail:win?answer.w+' 胜 '+(answer.n-answer.w)+' 负，胜率 '+value:
       answer.sample+' 局，对手平均底蕴 '+value
   }
 }
}
function chapterQuestions(pool,chapters){
 return Object.fromEntries(chapters.map(page=>{
   const keys=Object.keys(pool).filter(k=>pool[k].page===page)
   if(pool[page])keys.push(page)
   return [page,keys]
 }))
}
function pendingQuestion(page=S.page){
 return questionOrder[page]?.find(key=>S.guesses?.[key]===-1)
}
function currentQuestion(){
 return questions[S.feedback?.key??pendingQuestion()]
}
function quizResult(answers){
 const marked=Object.values(answers).filter(x=>typeof x==='boolean')
 const total=marked.length,right=marked.filter(Boolean).length
 return {total,right,accuracy:total?Math.round(100*right/total)+'%':'—'}
}
function quizCaption(state,pool){
 if(state.mode!=='quiz')return ''
 const score=quizResult(state.answers)
 if(!score.total||score.total!==Object.keys(pool).length)return ''
 return '猜对 '+score.right+' / '+score.total+' 题 · 正确率 '+score.accuracy
}
function quizAnswers(state,pool,chapters,sequence){
 if(!quizCaption(state,pool))return []
 return chapters.flatMap(page=>sequence[page].map(key=>{
   const q=pool[key]
   const title=key===6?'连胜时，'+q.title:q.recap||q.title
   return {title,answer:q.options[q.correct].name,right:state.answers[key]}
 }))
}
function syncQuizAnswers(outcome){
 const recap=$('quizRecap'),menu=$('menuResult')
 recap.hidden=!(outcome&&S.feedback)
 menu.hidden=!outcome
 if(!outcome){
   if(recap.childElementCount){recap.replaceChildren();menu.replaceChildren()}
   return
 }
 if(recap.childElementCount)return
 const score=quizResult(S.answers)
 menu.append(node('span','','竞猜回顾'),node('small','',score.right+' / '+score.total+' 题'))
 const totals=node('div','recapGrade')
 totals.append('猜对 ',node('strong','',score.right),' / '+score.total+' 题',node('i'),'正确率 ',node('strong','',score.accuracy))
 const columns=node('div','recapColumns')
 columns.append(node('span','','题目'),node('span','','正确答案'),node('span','','结果'))
 const list=node('ol','quizList')
 list.classList.toggle('dense',score.total>10)
 list.tabIndex=0
 for(const item of quizAnswers(S,questions,order,questionOrder)){
   const row=node('li',item.right?'right':'wrong')
   const result=node('span','recapMark')
   result.append(node('span','sr',item.right?'答对':'答错'))
   row.append(node('span','',item.title),node('strong','',item.answer),result)
   list.append(row)
 }
 recap.append(node('h2','','竞猜回顾'),totals,columns,list)
 // On short screens the just-answered question must still be visible.
 list.scrollTop=list.scrollHeight
}
function markAnswer(state,questions,value,key=state.page){
 const q=questions[key]
 if(!q||value<0||Object.hasOwn(state.answers,key))return
 state.answers[key]=value===q.correct
}
function comparisonQuestion(q){
 const win=q.metric==='wins',phase=ease(revealPhase())
 copy(()=>{
   chapterLine(q.counted?'默契搭档':win?'同队胜率':'对手底蕴',87)
   const [context,prompt]=q.title.split('，')
   txt(context+'，',200,145,21,ink,600)
   txt(prompt,200,188,31,royal,725,'center','Year',352)
   txt(q.hint,200,232,14.5,muted,570,'center','Year',346)
 })
 q.options.forEach((row,j)=>{
   const id='guessRank'+j,x=80+120*j,y=338
   lead(()=>{
     ctx.save()
     const progress=ease(C(phase*1.4-.12*j,0,1))
     ctx.translate(x,y+16*(1-progress))
     ctx.globalAlpha*=.5+.5*progress
     haze(0,2,75,121,'#f8feffed')
     avatar(row.icon,0,0,39,false,id)
     txt(row.name,0,72,18,ink,710,'center','Year',109)
     txt(win||q.counted?'同队 '+row.n+' 局':row.sample+' 局有记录',0,100,13.5,teal,585,'center','Year',110)
     ctx.restore()
     stop(id,x,365,115,185,row.name,['resolve',j])
   },x,y,j-1)
 })
 copy(()=>questionCount(576),1)
}
function extraQuestion(q){
 if(q.kind==='comparison')return comparisonQuestion(q)
 copy(()=>{
  chapterLine(q.kind==='mate'?'默契搭档':'高光时刻',88)
  txt(q.title,200,148,23.5,ink,690,'center','Year',354)
  txt(q.hint||q.clue||'',200,190,15.8,teal,565,'center','Year',350)
 })
 q.options.forEach((row,j)=>{
  const key='guessExtra'+j,x=80+120*j,y=363
  lead(()=>{
   ctx.save()
   ctx.translate(x,y+pressure(key)*4)
   if(q.kind==='hero'){
    panelArt(row.icon,-61,-119,110,242,13,1.035,false,.386)
    darkText(()=>txt(fullName(row.name),-3,88,17,'#fff9df',660,'center','Year',98))
   }else{
    haze(0,4,72,128,'#ebf5fff0')
    avatar(row.icon,0,-32,38,false,key)
    txt(row.name,0,40,18,ink,710,'center','Year',109)
    txt('常用'+fullName(row.hero),0,73,12.6,muted,570,'center','Year',107)
   }
   ctx.restore()
   stop(key,x,y,115,246,row.name,['resolve',j])
  },x,y,j-1)
 })
 copy(()=>questionCount(596),1)
}
function verdictText(q){
 const pick=S.guesses[S.feedback.key],answer=q.options[q.correct].name
 return (pick===q.correct?'答对了，'+answer:'答错了。你选了'+q.options[pick].name+'，正确答案是'+answer)+'。'+q.detail
}
function verdictMark(x,y,r,good){
 ctx.save();ctx.translate(x,y);ctx.scale(r,r)
 circle(0,0,1,good?'#01786e':'#bd4545','#fffef6',.095)
 ctx.lineCap='round';ctx.lineJoin='round'
 if(good)stroke([[-.49,.01],[-.14,.37],[.53,-.35]],'#fff',.17)
 else for(const d of [-1,1])stroke([[-.36,d*.36],[.36,-d*.36]],'#fff',.17)
 ctx.restore()
}
// Every answer has one stable reveal, with a mark on both the pick and the correct choice.
function quizReview(q){
 const key=S.feedback.key,pick=S.guesses[key],good=pick===q.correct
 if(quizCaption(S,questions)){
   copy(()=>call('toData',200,614,164,S.feedback.review?'返回战报':S.page===7?'看高光时刻':'看战绩','showData',true),1)
   return
 }
 const phase=ease(revealPhase()),tone=good?teal:'#b33f41',answer=q.options[q.correct]
 const heroes=[1,3,7].includes(S.page),streak=S.page===6,count=q.options.length
 const small=count>3
 copy(()=>{
   haze(200,130,238,148,good?'#b4efdfbb':'#ffdad5aa')
   const lift=(1-phase)*8
   verdictMark(200,107+lift,28+3*phase,good)
   txt(good?'答对了':'答错了',200,171+lift,32,tone,760)
   txt(q.title,200,215,17.8,ink,630,'center','Year',348)
 })
 q.options.forEach((row,j)=>{
   const correct=j===q.correct,chosen=j===pick,step=360/count
   const x=200+(j-(count-1)/2)*step,y=heroes?344:338,mark=correct?teal:'#b33f41'
   lead(()=>{
     ctx.save()
     ctx.translate(x,y+10*(1-phase))
     if(!correct&&!chosen)ctx.globalAlpha*=.62
     if(heroes){
       panelArt(row.icon,-53,-92,100,186,9,1.04,correct,.36)
       darkText(()=>txt(fullName(row.name),-1,64,16,'#fff',680,'center','Year',93))
     }else if(streak){
       const val=row.name
       haze(0,0,66,86,correct?'#a3edda':chosen?'#ffd3c8':'#fbfcfd')
       txt(val,0,0,19,correct||chosen?mark:ink,660,'center','Year',109)
     }else{
       const r=small?26:37
       if(row.icon)avatar(row.icon,0,-13,r,correct)
       if(correct||chosen)circle(0,-13,r+3,null,mark,2)
       txt(row.name,0,45,small?14:17,ink,685,'center','Year',step-9)
       if(row.hero&&q.kind!=='comparison')txt(fullName(row.hero),0,72,12.6,muted,560,'center','Year',step-7)
     }
     if(correct||chosen){
       verdictMark(heroes?33:streak?0:small?19:29,heroes?-76:streak?-47:small?-32:-40,small?11:14,correct)
     }
     ctx.restore()
     const datum=q.counted?row.value+' 次':q.metric==='score'?row.score.toFixed(2)+' 分':
         q.kind==='comparison'?row.value.toFixed(2)+(q.metric==='wins'?'%':''):
         row.rate!=null&&heroes?row.rate.toFixed(2)+'%':''
     if(datum)timeNumber(datum,x,heroes?463:421,21,correct?teal:muted)
     if(q.kind==='comparison')txt((q.counted?'同队 ':'')+row.sample+' 局',x,451,13,muted,555)
   },x,y)
 })
 copy(()=>{
   if(streak){
     const games=D.sections[6].run
     const visible=games.slice(0,14),gap=min(42,319/visible.length)
     visible.forEach((v,j)=>avatar(v.icon,200+(j-(visible.length-1)/2)*gap,426,min(17,gap*.45),false))
   }
   const line=good?'正确答案  '+answer.name:'你选了 '+q.options[pick].name+'，正确答案是 '+answer.name
   txt(line,200,514,18,ink,680,'center','Year',352)
   txt(q.detail,200,552,15,teal,590,'center','Year',350)
   call('toData',200,614,164,waiting()?'下一题':S.page===7?'看高光时刻':'看战绩','showData',true)
 },1)
}
function chapterContent(){
 const q=currentQuestion()
 if(S.feedback)quizReview(q)
 else if(q?.kind)extraQuestion(q)
 else acts[S.page]()
}
function questionCount(y){
 const total=Object.keys(questions).length,n=Object.keys(S.answers).length+1
 txt('第 '+n+' 题  /  共 '+total+' 题',200,y,13.5,muted,560)
}
