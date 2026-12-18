// Still key art is kept as a single print, with a face anchor for narrow crops.
// Only the camera and the whole print move. Art does not identify the skin played.
const faces={"105":[0.48,0.4174],"106":[0.509,0.4165],"107":[0.49,0.4165],"108":[0.45,0.4173],"109":[0.539,0.4176],"110":[0.5,0.4163],"111":[0.49,0.4166],"112":[0.5,0.4176],"113":[0.49,0.4165],"114":[0.45,0.417],"115":[0.51,0.4174],"116":[0.504,0.4175],"117":[0.552,0.4167],"118":[0.509,0.4165],"119":[0.51,0.417],"120":[0.49,0.4175],"121":[0.48,0.4164],"123":[0.49,0.4165],"124":[0.49,0.4166],"125":[0.509,0.4174],"126":[0.507,0.4177],"127":[0.51,0.4164],"128":[0.51,0.4173],"129":[0.485,0.4175],"130":[0.474,0.417],"131":[0.51,0.4168],"132":[0.515,0.4624],"133":[0.49,0.4175],"134":[0.52,0.4174],"135":[0.513,0.4177],"136":[0.51,0.417],"137":[0.46,0.4175],"138":[0.524,0.4176],"139":[0.54,0.4176],"140":[0.49,0.4172],"141":[0.5,0.4173],"142":[0.507,0.4172],"144":[0.495,0.4171],"146":[0.502,0.3863],"148":[0.5,0.4166],"149":[0.52,0.4169],"150":[0.49,0.4177],"151":[0.505,0.4175],"152":[0.515,0.4165],"153":[0.5,0.4171],"154":[0.51,0.4174],"155":[0.55,0.4175],"156":[0.52,0.4171],"157":[0.501,0.4177],"159":[0.49,0.4168],"162":[0.495,0.4167],"163":[0.5,0.4171],"166":[0.453,0.4176],"167":[0.5,0.4168],"168":[0.491,0.417],"169":[0.545,0.4165],"170":[0.51,0.4168],"171":[0.49,0.417],"172":[0.524,0.4169],"173":[0.499,0.4174],"174":[0.534,0.4165],"175":[0.495,0.4174],"176":[0.515,0.4166],"177":[0.51,0.417],"178":[0.49,0.4167],"179":[0.504,0.4175],"180":[0.519,0.4169],"182":[0.304,0.366],"183":[0.49,0.4167],"184":[0.519,0.4176],"186":[0.5,0.4171],"187":[0.47,0.4174],"188":[0.516,0.4166],"189":[0.5,0.4163],"190":[0.488,0.4172],"191":[0.53,0.4318],"192":[0.49,0.4175],"193":[0.5,0.417],"194":[0.475,0.4175],"195":[0.493,0.4217],"196":[0.49,0.4174],"197":[0.503,0.4173],"198":[0.5,0.4165],"199":[0.51,0.4165],"312":[0.462,0.476],"501":[0.503,0.4164],"502":[0.505,0.4168],"503":[0.52,0.4178],"504":[0.49,0.4167],"505":[0.502,0.417],"506":[0.503,0.4177],"507":[0.5,0.4165],"508":[0.52,0.4169],"509":[0.502,0.4171],"510":[0.49,0.4172],"511":[0.504,0.417],"513":[0.51,0.4173],"514":[0.498,0.4163],"515":[0.486,0.4171],"517":[0.48,0.4173],"518":[0.502,0.417],"519":[0.503,0.4173],"521":[0.49,0.4165],"522":[0.5,0.4174],"523":[0.506,0.4177],"524":[0.49,0.4178],"525":[0.48,0.417],"527":[0.49,0.4164],"528":[0.5,0.4167],"529":[0.5,0.417],"531":[0.47,0.4166],"533":[0.495,0.4176],"534":[0.5,0.4163],"536":[0.52,0.4176],"537":[0.515,0.4171],"538":[0.51,0.4164],"540":[0.49,0.4166],"542":[0.49,0.4171],"544":[0.495,0.4165],"545":[0.48,0.4174],"547":[0.51,0.4163],"548":[0.5,0.4172],"549":[0.48,0.4169],"550":[0.497,0.4174],"558":[0.5,0.4172],"563":[0.6195,0.399],"564":[0.5,0.4165],"577":[0.47,0.4169],"581":[0.49,0.4165],"582":[0.49,0.4165],"583":[0.49,0.4164],"584":[0.49,0.4164],"585":[0.49,0.4164],"646":[0.505,0.417]}
function printAt(id,x,y,w,h,ax=.5,ay=.425,zoom=1){
 const image=A['p'+id]
 if(!image){
   // A new roster may have a client portrait but no verified full-size original.
   ctx.save();ctx.beginPath();ctx.rect(x,y,w,h);ctx.clip()
   rect(x,y,w,h,fade('#243760','#366d92',x,y,x+w,y+h))
   icon('space',x+w/2,y+h/2,max(w,h*1.5),max(h,w*.8),.51)
   const cx=x+w*ax,cy=y+h*ay,r=min(79,w*.32,h*.25)
   if(A[id])avatar(id,cx,cy,r,true)
   else star(cx,cy,r*.51,'#f4deb2')
   ctx.restore();return
 }
 if(!image||w<=0||h<=0)return
 const [fx,fy]=faces[id]||[.5,.42],s=max(w/image.width,h/image.height)*max(zoom,1)
 const sw=min(w/s,image.width),sh=min(h/s,image.height)
 const sx=C(image.width*fx-sw*ax,0,image.width-sw)
 const sy=C(image.height*fy-sh*ay,0,image.height-sh)
 ctx.drawImage(image,sx,sy,sw,sh,x,y,w,h)
}
function blade(x,y,w,h,tilt=0){
 return [[x+tilt,y],[x+w+tilt,y],[x+w,y+h-24],[x+w*.42,y+h],[x,y+h-10]]
}
function panelArt(id,x,y,w,h,tilt,weight=1,on=false,aim=.42){
 const p=blade(x,y,w,h,tilt)
 ctx.save()
 ctx.shadowColor='#09203e8a';ctx.shadowBlur=12;ctx.shadowOffsetY=7
 shape(p,'#1b3850','#e3be79',1.1)
 ctx.shadowColor='transparent';ctx.clip()
 const l=x+min(0,tilt)-1,r=w+abs(tilt)+2
 printAt(id,l,y,r,h,.5,aim,weight)
 rect(l,y,r,h,fade('#00143600','#071127c7',0,y+h*.46,0,y+h))
 rect(l,y,r,h*.26,fade('#09204356','#16223700',0,y,0,y+h*.26))
 if(on)rect(l,y,r,h,fade('#fff9d9bb','#fff6cd00',l,y,l+18,y+9))
 ctx.restore()
 shape(p,null,on?'#fff0b5':'#e8cf9a',on?1.85:1)
}
function glints(x,y,w,h,count=16){
 ctx.save();ctx.globalCompositeOperation='screen'
 for(let j=0;j<count;j++){
  const q=(j*.618+T*(j%4+2)*.008)%1,a=sin(j*81.2+T*.2)
  let r=.7+2*(.5+.5*sin(j*5.1+T*1.38))**2
  star(x+w*((j*.357+.04*a+.05)%1),y+h*(1-q),r,j%3?'#fff4c2ae':'#c0e9ffc1')
 }
 ctx.restore()
}
function inkTitle(title,x,y,z,angle=-.077){
 ctx.save()
 const f=fade('#fffef3','#ffe3b3',0,y-z*.44,0,y+z*.5)
 const progress=journey&&!journey.out?smooth((journey.u-.705)/.185):1
 if(progress<1){
   ctx.beginPath();ctx.rect(x-9,y-z*1.5,(title.length*z+22)*progress,z*3);ctx.clip()
 }
 ctx.shadowColor='#02102a99';ctx.shadowBlur=0;ctx.shadowOffsetY=3
 brush(title,x+1.5,y+1.9,z,'#725736',angle)
 ctx.shadowColor='transparent';brush(title,x,y,z,f,angle)
 ctx.restore()
}
function darkText(fn,blur=8){
 ctx.save();ctx.shadowColor='#021027c7';ctx.shadowBlur=0;ctx.shadowOffsetY=1.3
 fn();ctx.restore()
}
// A single wide curved edge, aligned across the image, rim and foreground light.
function edgePath(left,right,lower,open=1){
 const w=right-left
 ctx.beginPath();ctx.moveTo(left,lower-mix(10,7,open))
 ctx.bezierCurveTo(mix(left+w*.24,85,open),lower+mix(2,17,open),mix(left+w*.5,269,open),lower+mix(2,8,open),right,lower-mix(24,92,open))
}
function spread(id,bottom,option={}){
 const {left=200-W/2,right=200+W/2,from=350-H/2,flip=false,focus=.49,zoom=1,tone=.85,skyline=true,open=1}=option
 const w=right-left,h=bottom-from+30*open
 ctx.save()
 if(skyline){
  if(flip){ctx.translate(400,0);ctx.scale(-1,1)}
  edgePath(left,right,bottom,open)
  ctx.lineTo(right,from-3);ctx.lineTo(left,from-3);ctx.closePath();ctx.clip()
  if(flip){ctx.translate(400,0);ctx.scale(-1,1)}
 }else{ctx.beginPath();ctx.rect(left,from,w,h);ctx.clip()}
 const iw=min(w,max(510,h*(id==312?2.19:1.28))),ix=(left+right-iw)/2
 if(iw<w){
   rect(left,from,w,h,'#0d203e')
   icon('space',200,from+h/2,w,w,.44)
   haze(41,bottom-17,436,148,'#205e834d')
 }
 printAt(id,ix,from,iw,h,.5,focus,zoom)
 if(iw<w){
  for(const side of [-1,1]){
   const a=200+side*(iw/2),b=a-side*max(60,iw*.23)
   rect(min(a,b)-.2,from,abs(b-a)+.4,h,fade('#0d203e','#0d203e00',a,0,b,0))
   rect(min(a,a+side*(w-iw)/2)-.2,from,(w-iw)/2+.4,h,fade('#0d203e','#0d203e00',a,0,a+side*120,0))
  }
 }
 ctx.globalAlpha*=tone
 wash(from,from+133,'#071833ba','#0b193000')
 wash(bottom-207,bottom+25,'#07183100','#03132dfb')
 haze(41,bottom-57,264,124,'#08142cc4')
 ctx.restore()
 if(skyline){
  ctx.save()
  if(flip){ctx.translate(400,0);ctx.scale(-1,1)}
  if(open<1){
   edgePath(left,right,bottom,open)
   ctx.lineTo(right,from);ctx.lineTo(left,from);ctx.closePath()
   ctx.strokeStyle='#fde2ab';ctx.lineWidth=1.4*(1-open);ctx.stroke()
  }
  ctx.globalAlpha*=open
  edgePath(left,right,bottom+7,open)
  ctx.strokeStyle='#d5ab5996';ctx.lineWidth=.88;ctx.stroke()
  edgePath(left,right,bottom+2,open)
  ctx.strokeStyle=fade('#fff9d7','#e2b35e',23,bottom,356,bottom-38);ctx.lineWidth=1.6;ctx.stroke()
  ctx.restore()
 }
 ctx.save();ctx.globalAlpha*=smooth((open-.35)/.65)
 glints(200-min(W,580)/2,bottom-299,min(W,580),275);ctx.restore()
}
// Final print reunites the three most played heroes. Their physical positions
// stay fixed relative to the title even when the viewport is very wide.
function triptych(u=1){
 if(u<.395)return
 const lit=smooth((u-.645)/.17)
 const cast=D.sections[1].rows
 if(cast.length<3){if(u>.41)spread(cast[0].icon,394,{tone:1});return}
 const left=200-W/2,right=200+W/2,top=350-H/2,bottom=394,h=bottom-top+24
 const a=141,b=312,tilt=57
 ctx.save()
 edgePath(left,right,bottom)
 ctx.lineTo(right,top);ctx.lineTo(left,top);ctx.closePath();ctx.clip()
 ctx.save();ctx.globalAlpha*=lit;rect(left,top,W,h,'#0a1b33');ctx.restore()
 const panes=[
  [cast[1].icon,max(left,-173),a],
  [cast[2].icon,b-tilt,min(right,577)],
  [cast[0].icon,a-tilt,b]
 ]
 for(const [index,[id,l,r]] of panes.entries()){
  ctx.save()
  const k=1-ease((u-[.399,.434,.493][index])/.357)
  const side=index===1?1:-1
  if(k>0){
   const s=index===2?1-.73*k:1-.52*k
   ctx.translate(200+(index<2?side*(W*.67+66)*k:81*k),158+(index===2?-601:209)*k)
   ctx.rotate((index===2?.36:-side*.39)*k)
   ctx.scale(s,s)
   ctx.translate(-200,-158)
  }
  if(index===2)shape([[a,top],[b,top],[b-tilt,bottom+13],[a-tilt,bottom+13]])
  if(index===0)shape([[left,top],[a,top],[a-tilt,bottom+13],[left,bottom+13]])
  if(index===1)shape([[b,top],[right,top],[right,bottom+13],[b-tilt,bottom+13]])
  ctx.clip()
  const focus=[53,341,198][index],target=top*.31+[186,183,162][index]
  const z=index===2?1.075:1.017
  printAt(id,l,top,r-l,h,(focus-l)/(r-l),(target-top)/h,z)
  if(index<2){
    rect(l,top,r-l,h,index?'#280d3333':'#092d4437')
    const x=index?389:10,y=index?577:-173
    if(W>400)rect(min(x,y),top,abs(y-x),h,fade('#0a1b3300','#0a1b33',x,0,y,0))
  }
  ctx.restore()
 }
 ctx.globalAlpha*=lit
 for(const p of [a,b]){
   const q=fade('#ffeac45c','#f8da9666',p,top,p-tilt,bottom)
   q.addColorStop(.61,'#ffe5a6')
   stroke([[p,top],[p-tilt,bottom+13]],q,1.6)
 }
 wash(top,max(top+146,102),'#081834ed','#0b163100')
 wash(186,bottom+24,'#0a153100','#050f27')
 haze(200,352,267,96,'#091326d8')
 glints(0,125,400,220,26)
 ctx.restore()
 ctx.save();ctx.globalAlpha*=lit
 for(const d of [2,7]){
  edgePath(left,right,bottom+d)
  ctx.strokeStyle=d===2?'#edc375':'#d09a477a';ctx.lineWidth=d===2?1.8:.7;ctx.stroke()
 }
 ctx.restore()
 if(u>.586&&u<.839){
   const v=smooth((u-.586)/.253)
   for(const p of [a,b])shineAt(p-tilt*v,mix(top,bottom,v),41,pulse(v))
 }
}
