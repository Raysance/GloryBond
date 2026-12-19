// Light trail follows a curved path across the stage. Scene geometry stays live.
let leaving=null,held='',impulse=null,stagger=1
function pressure(id){
 if(!id)return 0
 if(held===id)return 1
 if(impulse?.id!==id||impulse.page!==S.page)return 0
 const t=(T-impulse.at)*17
 return t>=6?0:Math.exp(-t)*cos(t*1.48)
}
function activate(h,p){
 held=''
 if(!reduce)impulse={id:h.id,page:S.page,at:T,x:p?.x??h.x+h.w/2,y:p?.y??h.y+h.h/2}
 const val=Array.isArray(h.val)?h.val[0]:h.val
 if(!['guess','resolve','pair','next','replay','seeBook'].includes(val)&&!(S.page===3&&val==='pick'))strike(val==='save'||val==='uncover'?'confirm':'click')
 action(h.val)
}
function ripple(){
 if(!impulse)return
 const {x,y,page,at}=impulse,u=(T-at)/.48
 if(u>=1){impulse=null;return}
 if(u<0||page!==S.page)return
 ctx.save();ctx.globalAlpha=(1-u)**2
 let r=9+41*ease(u)
 haze(x,y,r*1.4,r*.84,'#fff7bfbd');circle(x,y,r,null,'#fffef6',2.4-u*2)
 circle(x,y,r*.92,null,'#56bfebd6',1)
 for(let j=0;j<9;j++){
   let a=j*TAU/9,k=r*(1+.31*sin(j*23)**2)
   star(x+k*cos(a),y+k*sin(a)-u*17,j%2?2:4,j%2?'#ffedba':'#fff')
 }
 ctx.restore()
}
function revealPhase(){
 return reduce||S.revealAt==null?1:C((T-S.revealAt)/(S.page===3&&S.just?1.05:.66),0,1)
}
// A camera move has independent blocking for the sky, the print and the type.
// Travel direction, altitude and banking are tied to the destination.
const cuts=[
 [1,-1,1.77],[-1,-1,1.86],[1,1,1.71],[-1,-1,1.96],[1,-1,1.88],
 [1,-1,1.92],[-1,1,1.78],[1,-1,1.85],[-1,-1,1.72],[1,1,2.03],[-1,1,1.97],[1,-1,1.86],[-1,-1,1.65]
]
let journey=null
// When a print extends past the viewport its three open edges dissolve into air.
// The illustrated lower rim stays sharp during the entire camera move.
let matte=null
function airborne(draw,weight,ground){
 const base=ctx,ratio=min(1,1180/base.canvas.height)
 const w=round(base.canvas.width*ratio),h=round(base.canvas.height*ratio)
 if(!matte||matte.width!==w||matte.height!==h){
   matte=document.createElement('canvas');matte.width=w;matte.height=h
 }
 ctx=matte.getContext('2d')
 try{
  ctx.save();ctx.setTransform(1,0,0,1,0,0);ctx.clearRect(0,0,w,h)
  ctx.setTransform(w/W,0,0,h/H,w*(.5-200/W),h*(.5-350/H))
  ctx.lineCap='round';ctx.lineJoin='round';draw()
  ctx.setTransform(1,0,0,1,0,0)
  ctx.globalCompositeOperation='destination-in'
  const t=min(1,weight*2.5)
  const gx=fade('#00000000','#00000000',0,0,w,0)
  gx.addColorStop(.001+.205*t,'#000');gx.addColorStop(.999-.205*t,'#000')
  const gy=fade('#00000000',ground?'#00000000':'#000000',0,0,0,h)
  gy.addColorStop(.001+.157*t,'#000');gy.addColorStop(.999-.153*t,'#000')
  rect(0,0,w,h,gx);rect(0,0,w,h,gy)
  ctx.restore()
 }finally{ctx=base}
 ctx.drawImage(matte,200-W/2,350-H/2,W,H)
}
function lead(draw,x=200,y=350,index=0){
 if(!journey){draw();return}
 const {out,u,d,alt}=journey
 const lag=index*.019*d
 const t=out?C((u-.022-lag)/.319,0,1):C((u-.425-lag)/.475,0,1)
 if(out?t>=1:t<=0)return
 ctx.save()
 if(out){
   const s=1/(1-.845*t*t),dive=s-1
   const dx=(x-200)*.4-d*(W*.82+32+index*17),dy=(y-350)*.22+alt*(H*.174-index*36)
   ctx.translate(x+dive*dx,y+dive*dy)
   ctx.rotate((-d*.217+index*.066)*t*t)
   ctx.scale(s,s)
 }else{
   // The incoming plate follows a bent path, then coasts the last few pixels.
   const k=(1-t)**2.72, bank=((index*.041+.253)*d)*k
   const s=1-.67*k-.27*(1-t)**1.75
   const tx=d*(W*.72+abs(index)*57)*k,ty=alt*(H*.295*k+56*sin(PI*t)*(1-t))
   ctx.translate(x+tx,y+ty)
   ctx.rotate(bank)
   ctx.transform(s*(1-.32*k),-.16*d*k*s,.1*d*k*s,s,0,0)
 }
 ctx.translate(-x,-y)
 const st=stagger;stagger=1
 const wide=[0,4,6,8,9,10,11].includes(S.page)||S.page===3&&!waiting()&&!S.feedback
 const factor=out?t*t:(1-t)**2.35
 try{
   if(wide&&factor>.007)airborne(draw,factor,S.page===0||S.page===4)
   else draw()
 }finally{ctx.restore();stagger=st}
}
function copy(draw,group=0){
 if(!journey){draw();return}
 const {out,u,d}=journey
 const t=out?C((u-.014*group)/.171,0,1):C((u-.711-.047*group)/.242,0,1)
 if(out?t>=1:t<=0)return
 ctx.save()
 const k=out?t*t:1-ease(t)
 const sway=(group?1:-1)*d
 ctx.translate(sway*k*(out?89:46),k*(group?1:-1)*(out?47:21))
 ctx.globalAlpha*=out?1-smooth(t):smooth(t*1.78)
 const st=stagger;stagger=out?1:t
 try{draw()}finally{ctx.restore();stagger=st}
}
function nightSky(u,d,alt,key){
 const left=200-W/2,top=350-H/2,btm=350+H/2
 rect(left,top,W,H,'#010b1c')
 ctx.save()
 const orbit=u-.43
 ctx.translate(200+orbit*18*d,350+orbit*27*alt)
 ctx.rotate(d*(.096-.36*orbit))
 ctx.translate(-200,-350)
 horizon('space',350,max(H,W)*1.42,.65*d*orbit,.82)
 haze(108+orbit*87,271,490,353,'#3467ab3e')
 haze(280-orbit*117,451,299,290,'#29427d37')
 ctx.restore()
 // Fixed stars and nearer fragments have different projected speeds.
 const drift=ease((u-.015)/.93)
 for(let i=1;i<=152;i++){
   const depth=1.52-((i*.75487766+.39*drift)%1)*1.282
   const x=200+W*((i*.6823278%1)-.5+d*(.47-drift)*.24)/depth
   const y=350+H*((i*.5698403%1)-.5+alt*(drift-.3)*.12)/depth
   if(x<left-16||x>left+W+16||y<top||y>btm)continue
   let r=(.32+(i*.245122%1)**3*.91)/depth
   let c=i%6?'#c8e8ffd5':'#ffdf9bd9'
   if(i%19===0){star(x,y,2.3*r,c);haze(x,y,6*r,6*r,'#b5d9ffc4')}
   else circle(x,y,r*.69,c)
 }
 // A distant lit horizon gives the moving camera a constant depth cue.
 const R=max(980,W*1.6),cx=200-d*W*(.36-orbit*.77)
 const yy=btm-H*(.107+.095*sin(PI*(u-.055)))+alt*44*orbit
 ctx.save();ctx.translate(cx,yy);ctx.rotate(d*(.059+.12*sin(PI*u)))
 const g=ctx.createRadialGradient(0,R,R-88,0,R,R+119)
 const warm=key!==2&&key!==7
 for(const [v,c] of [[0,'#101538'],[.37,'#251b32'],[.408,warm?'#ec9770':'#528ad9'],[.426,'#fff3d2'],[.44,warm?'#ffd995ea':'#94e9ffeb'],[.5,warm?'#eb996c69':'#6cbef889'],[.63,'#5886d444'],[1,'#3775da00']])g.addColorStop(v,c)
 rect(-2*W,-123,4*W,H*.8+245,g)
 haze(10,-6,206,85,warm?'#ffd694c3':'#85d5ffd1')
 haze(0,-4,104,34,'#fff6ceeb')
 icon('gleam',0,-1,350,56,.62)
 ctx.restore()
}
function ribbon(curve,t,k,tint){
 // Offset both edges along the local normal so the light narrows continuously.
 const samples=[]
 for(let j=0;j<=45;j++){
   const f=j/45,q=t-(f**1.27)*.346
   const [x,y]=curve(q),[a,b]=curve(q+.0015)
   const r=(1-f)**1.4/max(.0001,Math.hypot(y-b,x-a))
   samples.push([x,y,(y-b)*r,(a-x)*r])
 }
 const [x,y]=samples[0],[a,b]=samples[45]
 const widths=[31,19,11,6.75,4.5,2.25,.84]
 const power=[.05,.078,.118,.19,.31,.51,.97]
 for(let j=0;j<widths.length;j++){
  ctx.save();ctx.globalAlpha*=power[j]
  const path=[],end=[],w=widths[j]*k
  for(const [x,y,nx,ny] of samples){
   path.push([x+nx*w,y+ny*w]);end.push([x-nx*w,y-ny*w])
  }
  const c=j>=4?'#fffceb':tint
  const f=fade(c,c+'00',x,y,a,b)
  f.addColorStop(.4,c+'b8')
  shape(path.concat(end.reverse()),f)
  ctx.restore()
 }
}
function comet(curve,t,k,strength=1,golden=true){
 if(strength<=0||k<=0)return
 const [x,y]=curve(t),tint=golden?'#ffdb76':'#8bdeff'
 ctx.save();ctx.globalAlpha*=C(strength,0,1);ctx.globalCompositeOperation='screen'
 ribbon(curve,t,k,tint)
 for(let j=0;j<35;j++){
   const q=(j*.713+t*.79)%1,[a,b]=curve(t-.35*q)
   const r=(1-q)*k*(.53+(j*5.73%1)*1.5)
   star(a+sin(j*7.1)*q*k*54,b+cos(j*4.96)*q*k*42,r,j%4?tint:'#fff')
 }
 haze(x,y,57*k,50*k,tint+'a5');haze(x,y,23*k,21*k,tint+'ec')
 ctx.translate(x,y);ctx.rotate(.73+t*3.28)
 ctx.scale(k,k)
 ctx.save();ctx.shadowColor=tint;ctx.shadowBlur=9
 ctx.beginPath();ctx.moveTo(0,-14)
 ctx.quadraticCurveTo(2.5,-3.2,13,0);ctx.quadraticCurveTo(3.6,2.1,0,14)
 ctx.quadraticCurveTo(-2.5,3.3,-13,0);ctx.quadraticCurveTo(-3.8,-2.1,0,-14)
 ctx.fillStyle='#fffdea';ctx.fill();ctx.restore()
 star(0,0,19,'#ffffffe6')
 ctx.restore()
}
function crossing(u,d,alt,key){
 if(u<.17||u>=.918)return
 const a=(u-.17)/.748,high=alt<0,k=key%3
 // One spline, first behind the subject, then around its outside shoulder.
 const start=high?1:-1
 const curve=t=>{
  const x0=(-.71+1.54*t+.215*sin(1.9*PI*t-.21))*.97
  const y0=.59-1.09*t-.117*sin(2.54*PI*t+.53)
  const x1=-.66+1.48*t-.179*sin(2.4*PI*t-.05)
  const y1=.354+.147*sin(1.92*PI*t-1.21)-.745*t*t
  const x2=-.657+1.37*t+.168*sin(2*PI*t-.32)
  const y2=.51-.94*t+.148*sin(1.97*PI*t-1.1)
  return [200+d*W*[x0,x1,x2][k],350+H*start*[y0,y1,y2][k]]
 }
 const light=.61+1.05*sin(a*PI)**2+.1*sin(3*a*PI)
 comet(curve,a,light,smooth(a/.22)*(1-smooth((a-.77)/.226)),key!==7&&key!==2)
}
// Cache the landscape independently of the camera move and live particles.
// Landscapes are intentionally softer than the foreground and its type.
let backdrop=null,skyKey=''
function sky(page,t,amount=1){
 if(amount<=.001)return
 const base=ctx
 if(page===0||page===4){
   if(amount>=.99)skyArt(page,t)
   return
 }
 const factor=min(1,1250/max(base.canvas.width,base.canvas.height))
 const w=round(base.canvas.width*factor),h=round(base.canvas.height*factor)
 const key=[page,w,h,W,H].join('/')
 if(!backdrop||backdrop.width!==w||backdrop.height!==h){
    backdrop=document.createElement('canvas');backdrop.width=w;backdrop.height=h
    skyKey=''
 }
 if(skyKey!==key){
   ctx=backdrop.getContext('2d',{alpha:false})
   ctx.setTransform(w/W,0,0,h/H,w*(.5-200/W),h*(.5-350/H))
   try{skyArt(page,0);skyKey=key}finally{ctx=base}
 }
 ctx.save();ctx.globalAlpha*=amount
 ctx.drawImage(backdrop,200-W/2,350-H/2,W,H)
 skyLights(page,t);ctx.restore()
}
function travel(state,out,u,d,alt){
 const before=S
 S=state;journey={out,u,d,alt}
 try{
  sky(S.page,T,out?1-smooth((u-.025)/.264):smooth((u-.565)/.29))
  chapterContent()
 }finally{journey=null;S=before}
}
function playFrame(){
 if(S.feedback?.review){sky(3,T);quizReview(currentQuestion());return}
 const u=S.progress??1,old=leaving
 if(S.launch){leaving=null;sky(4,T);lanes();ripple();return}
 if(!S.cross||u>=1){
   leaving=null;sky(S.page,T);chapterContent();ripple();return
 }
 const [side,alt]=cuts[S.page],d=(S.direction||1)*side
 nightSky(u,d,alt,S.page)
 if(old&&u<.399){travel(old,true,u,d,alt);hits=[]}
 if(u>.372)travel(S,false,u,d,alt)
 if(u<.889)hits=[]
 crossing(u,d,alt,S.page)
}
