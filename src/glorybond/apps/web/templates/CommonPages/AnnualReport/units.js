// Small units from the supplied client. Their own rigs have been sampled into
// local-space deformation tracks. No event, gameplay or live player state.
// Distances are measured back from the meeting point. Both armies use the
// same transverse offsets at the corner, so each front rank meets its mark.
function lanePosition(lane,side,d,flank){
 const k=Math.SQRT1_2
 if(!lane){
  const across=flank+side*4.14*Math.exp(-(((d-77)/7.3)**2))
  return {x:(across-d*side)*k,z:(across+d*side)*k,dx:k*side,dz:-k*side}
 }
 const s=lane===1?1:-1,horizontal=side!==s
 const angle=PI*(1-min(1,d/11))*.25
 const edge=-78.12+14*(1-cos(angle))+2.63*Math.exp(-(((d-118)/11)**2))
 const line=-64.12+max(0,d-11)-14*sin(angle)
 const x=s*(horizontal?line:edge),z=s*(horizontal?edge:line)
 const dx=s*(horizontal?-cos(angle):sin(angle)),dz=s*(horizontal?sin(angle):-cos(angle))
 // Ease the last few steps into facing pairs, keeping the rear rank back.
 const settle=1-smooth((d-6.8)/8.2),turn=-71.45*s
 const face=side*k,ax=mix(dx,face,settle),az=mix(dz,-face,settle)
 const norm=Math.hypot(ax,az)
 return {x:mix(x,turn-d*face,settle)-az*side*flank/norm,
         z:mix(z,turn+d*face,settle)+ax*side*flank/norm,
         dx:ax/norm,dz:az/norm}
}
function laneWave(lane,age,seconds){
 const wave=[],travel=lane?139:91
 for(let j=0;j<3;j++){
  const rear=j===2,stop=rear?6.6:1.42
  const meeting=(lane ? .787 : .739)*seconds
  const arrive=meeting+j*.115
  const run=(travel-stop)/(meeting-.173*seconds)
  const d=stop+max(0,arrive-age)*run
  if(d>=travel)continue
  const size=1.43*smooth((travel-d)/5.8)
  const flank=rear?0:(j===0?-1:1)*mix(1.53,.69,smooth((d-3)/18))
  for(const side of [1,-1]){
   const pos=lanePosition(lane,side,d,flank)
   const model=(rear?2:0)+(side<0?1:0)
   const elapsed=age-arrive
   wave.push({...pos,model,size,elapsed,side,j})
  }
 }
 return wave
}
// Two staggered duels. Atk3 reaches full extension on frame 13/28 for
// melee and 8/28 for ranged. Hit uses the other fighter's clock.
function laneCombat(o,model){
 if(o.elapsed<0||!model.strike)return
 const rear=o.j===2,first=o.side===(o.j===0?1:-1)
 const delay=rear?(o.side>0 ? .04 : .24):(first ? .015 : 1.015)
 const age=o.elapsed-delay,phase=(age%2+2)%2
 const blend=smooth(o.elapsed/.12)
 const strike=age>=0&&phase<model.swingTime
 const impact=13/28,hitAt=age+(first?-1:1)-impact
 const hit=hitAt%2
 if(strike){
  const t=phase/model.swingTime
  o.frame=t*(model.strike-1)
  o.weight=blend*smooth(t/.086)*smooth((1-t)/.093)
  if(rear){
   const travel=(phase-model.swingTime*8/28)/.32
   if(travel>=0&&travel<=1)o.bolt=travel
  }
 }else if(!rear&&hitAt>=0&&hit<model.hitTime){
  o.frame=model.strike+hit/model.hitTime*(model.reaction-1)
  o.weight=blend*smooth(hit/.067)*smooth((model.hitTime-hit)/.098)
  o.flash=smooth(1-hit/.13)
 }else{
  o.frame=0;o.weight=0
 }
 if(!rear&&!first){
  const boltAge=o.elapsed-(2-o.j)*.115-(o.j===0 ? .04 : .24)-(4/3)*8/28-.32
  if(boltAge>=0)o.flash=max(o.flash||0,.83*smooth(1-boltAge%2/.11))
 }
}

function createUnitRenderer(gl){
 if(!A.unitAtlas)return null
 const savedProgram=gl.getParameter(gl.CURRENT_PROGRAM||0x8b8d)
 const savedActive=gl.getParameter(gl.ACTIVE_TEXTURE||0x84e0)
 const savedArray=gl.getParameter(gl.ARRAY_BUFFER_BINDING||0x8894)
 const savedIndex=gl.getParameter(gl.ELEMENT_ARRAY_BUFFER_BINDING||0x8895)
 const baseAttribs=['packedPoint','texcoord','flags'].map(k=>gl.getAttribLocation(savedProgram,k))
 const vert=`
 precision highp float;
 attribute vec3 basePoint,material,deltaA,deltaB,deltaC;
 uniform vec3 cam,rightDir,upDir,backDir,weights;
 uniform vec4 place,axis;
 uniform vec2 zoom;
 uniform float span;
 varying vec3 tex;
 varying float air;
 void main(){
   vec3 local=basePoint+weights.x*deltaA+weights.y*deltaB+weights.z*deltaC;
   vec2 aim=axis.xy;
   vec2 foot=place.xy+(aim*local.z+vec2(-aim.y,aim.x)*local.x)*place.z;
   vec3 d=vec3(foot.x,place.w+place.z*local.y,foot.y)-cam;
   if(axis.z>1.5)d=vec3(place.x,place.w,place.y)-cam+place.z*(rightDir*basePoint.x+upDir*basePoint.z);
   float z=dot(-backDir,d);
   gl_Position=vec4(vec2(dot(rightDir,d),dot(upDir,d))*zoom,z*1.0033389-2.0033389,z);
   tex=material;
   air=.61*smoothstep(.01,.96,(z-span)/max(50.,span*.53));
 }`
 const frag=`
 precision highp float;
 uniform sampler2D unitTex;
 uniform vec4 axis;
 uniform vec3 accent;
 varying vec3 tex;
 varying float air;
 void main(){
   if(axis.z>1.5){
     float r=length(tex.xz);
     vec3 c=mix(accent,vec3(1.,.98,.85),1.-smoothstep(.08,.43,r));
     gl_FragColor=vec4(c,axis.w*(1.-smoothstep(.12,1.,r))*(1.-air));
   }else if(axis.z>0.){
     float r=length(tex.xz);
     float shade=1.-smoothstep(.05,.79,r);
     float glow=1.-smoothstep(.0,1.,r);
     float edge=1.-smoothstep(.0,.066,abs(r-.73));
     float light=axis.w*(glow*.65+edge*.84);
     float alpha=(shade*.68+light*.74)*(1.-air);
     gl_FragColor=vec4(mix(vec3(.05,.103,.142),accent,min(1.,light*1.84)),min(.81,alpha));
   }else{
     vec3 c=texture2D(unitTex,tex.xy).rgb;
     c=c*(.55+tex.z*.96)+vec3(.015,.027,.046);
     c+=accent*(.123+.064*tex.z)+vec3(.06)*axis.w;
     c=mix(c,vec3(.818,.88,.935),air);
     gl_FragColor=vec4(c,1.);
   }
 }`
 const catalog=@@UNIT_INDEX@@
 // Quantized, component-major delta streams followed by indexed triangles.
 function unpack(){
  const raw=atob(unitGeometryBytes()),length=(raw.charCodeAt(0)|raw.charCodeAt(1)<<8|raw.charCodeAt(2)<<16|raw.charCodeAt(3)<<24)>>>0
  if(!length||length>900000)throw Error('场景单位数据异常')
  let src=4,pos=0
  const out=new Uint8Array(length)
  function count(value){
   if(value!==15)return value
   let part
   do{part=raw.charCodeAt(src++);value+=part}while(part===255)
   return value
  }
  while(src<raw.length){
   const cmd=raw.charCodeAt(src++),size=count(cmd>>4)
   if(pos+size>length||src+size>raw.length)throw Error('场景单位长度无效')
   for(let k=0;k<size;k++)out[pos++]=raw.charCodeAt(src++)
   if(src===raw.length)break
   const prev=raw.charCodeAt(src++)|raw.charCodeAt(src++)<<8,end=pos+4+count(cmd&15)
   if(!prev||prev>pos||end>length)throw Error('场景单位索引无效')
   for(;pos<end;pos++)out[pos]=out[pos-prev]
  }
  if(pos!==length)throw Error('场景单位片段缺失')
  return out
 }
 function upload(type,data){
  const b=gl.createBuffer()
  gl.bindBuffer(type,b);gl.bufferData(type,data,gl.STATIC_DRAW);return b
 }
 function frames(){
  const bytes=unpack(),signed=new Int8Array(bytes.buffer)
  let start=0
  const units=catalog.map(({n,origin,size,basis,birth,period,indices,actions,strike,swingTime,reaction,hitTime},id)=>{
   const poses=actions||birth
   const data=new Float32Array(6*n)
   function read(target,step,axis,f){
    let value=0
    for(let j=0;j<n;j++){
     value=(value+bytes[start++])&255
     target[j*step+axis]=f(value)
    }
   }
   for(let i=0;i<3;i++)read(data,6,i,v=>origin[i]+size[i]*(v/255))
   read(data,6,3,v=>((id%4)*128+1+v*(126/255))/512)
   read(data,6,4,v=>((id>>2)*128+1+v*(126/255))/512)
   read(data,6,5,v=>v/255)
   const offsets=new Float32Array((3+poses.length)*3*n)
   for(let i=0;i<basis.length;i++){
    const part=offsets.subarray(i*3*n)
    for(let j=0;j<3;j++)read(part,3,j,v=>((v<<24)>>24)*basis[i])
   }
   const keys=new Int8Array(16*3)
   for(let sample=0;sample<16;sample++)for(let j=0;j<basis.length;j++)keys[sample*3+j]=signed[start++]
   for(let i=0;i<poses.length;i++){
    const part=offsets.subarray((i+3)*3*n),key=poses[i]
    for(let j=0;j<3;j++)read(part,3,j,v=>((v<<24)>>24)*key[4]+key[j+1])
   }
   const tri=new Uint16Array(indices)
   let point=0
   for(let j=0;j<indices;j++){
    const val=bytes[start+j]|(bytes[start+indices+j]<<8)
    point+=(val>>>1)^-(val&1)
    if(point<0||point>=n)throw Error('场景单位顶点异常')
    tri[j]=point
   }
   start+=indices*2
   return {v:upload(gl.ARRAY_BUFFER,data),o:upload(gl.ARRAY_BUFFER,offsets),
    e:upload(gl.ELEMENT_ARRAY_BUFFER,tri),count:indices,step:n*12,keys,birth,period,strike,swingTime,reaction,hitTime}
  })
  if(start!==bytes.length)throw Error('场景单位顶点不完整')
  return units
 }
 let program,attrs,u,models,disc,good=true
 function init(){
  function shader(type,src){
   const s=gl.createShader(type)
   gl.shaderSource(s,src);gl.compileShader(s)
   if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s))
   gl.attachShader(program,s);gl.deleteShader(s)
  }
  program=gl.createProgram()
  shader(gl.VERTEX_SHADER,vert);shader(gl.FRAGMENT_SHADER,frag)
  gl.linkProgram(program)
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
  gl.useProgram(program)
  attrs=['basePoint','material','deltaA','deltaB','deltaC'].map(k=>gl.getAttribLocation(program,k))
  u=Object.fromEntries(['cam','rightDir','upDir','backDir','zoom','span','weights','place','axis','accent','unitTex'].map(k=>[k,gl.getUniformLocation(program,k)]))
  gl.activeTexture(gl.TEXTURE0+4)
  const texture=gl.createTexture()
  gl.bindTexture(gl.TEXTURE_2D,texture)
  gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,A.unitAtlas)
  for(const p of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,p,gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR)
  gl.generateMipmap(gl.TEXTURE_2D);gl.uniform1i(u.unitTex,4)
  models=frames()
  disc=upload(gl.ARRAY_BUFFER,Float32Array.from([-1,0,-1,1,0,-1,1,0,1,-1,0,-1,1,0,1,-1,0,1]))
  if(gl.getError()!==gl.NO_ERROR)throw Error('单位资源无法载入')
 }
 function restore(){
  gl.useProgram(savedProgram)
  gl.bindBuffer(gl.ARRAY_BUFFER,savedArray)
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,savedIndex)
 }
 try{init()}finally{gl.activeTexture(savedActive);restore()}
 const extra=attrs.filter(i=>!baseAttribs.includes(i))
 const azure=[.03,.515,1.],verm=[.976,.158,.035],neutral=[0,0,0]
 function bind(a,b,c){
  gl.bindBuffer(gl.ARRAY_BUFFER,a)
  gl.vertexAttribPointer(attrs[0],3,gl.FLOAT,false,b,c)
  gl.vertexAttribPointer(attrs[1],3,gl.FLOAT,false,b,c+12)
 }
 function mesh(o){
  const {model,x,z,scale,dx,dz,tint,cycle,entrance,lift}=o,m=models[model]
  gl.uniform4f(u.place,x,z,scale,lift)
  gl.uniform4f(u.axis,dx,dz,0,max((o.flash||0)*6,1-entrance))
  gl.uniform3fv(u.accent,tint)
  bind(m.v,24,0)
  gl.bindBuffer(gl.ARRAY_BUFFER,m.o)
  let a=0,b=1,c=2
  if(o.frame!=null){
   const lo=min(floor(o.frame),m.strike+(m.reaction||0)-2),frac=o.frame-lo
   a=3+lo;b=a+1
   c=m.strike+2
   gl.uniform3f(u.weights,(1-frac)*o.weight,frac*o.weight,1-o.weight)
  }else if(entrance<1&&m.birth.length){
   const q=43+entrance*21,f=m.birth
   let j=0
   while(j<f.length-2&&q>f[j+1][0])j++
   const amount=(q-f[j][0])/(f[j+1][0]-f[j][0])
   a=j+3;b=a+1
   gl.uniform3f(u.weights,1-amount,amount,0)
  }else{
   const curs=cycle*16,lo=(Math.floor(curs)&15)*3,hi=(lo+3)%48
   const f=curs-Math.floor(curs),w=m.keys
   gl.uniform3f(u.weights,w[lo]*(1-f)+w[hi]*f,w[lo+1]*(1-f)+w[hi+1]*f,w[lo+2]*(1-f)+w[hi+2]*f)
  }
  gl.vertexAttribPointer(attrs[2],3,gl.FLOAT,false,12,a*m.step)
  gl.vertexAttribPointer(attrs[3],3,gl.FLOAT,false,12,b*m.step)
  gl.vertexAttribPointer(attrs[4],3,gl.FLOAT,false,12,c*m.step)
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,m.e)
  gl.drawElements(gl.TRIANGLES,m.count,gl.UNSIGNED_SHORT,0)
 }
 function shadows(visible){
  gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA);gl.depthMask(0)
  gl.bindBuffer(gl.ARRAY_BUFFER,disc)
  for(const at of attrs)gl.vertexAttribPointer(at,3,gl.FLOAT,false,12,0)
  gl.uniform3f(u.weights,0,0,0)
  for(const {x,z,tint,shadow,light} of visible){
   gl.uniform4f(u.place,x,z,shadow,.018);gl.uniform4f(u.axis,0,1,1,light)
   gl.uniform3fv(u.accent,tint);gl.drawArrays(gl.TRIANGLES,0,6)
  }
  gl.depthMask(1);gl.disable(gl.BLEND);gl.blendFunc(gl.ONE,0)
 }
 function missiles(visible){
  if(!visible.some(o=>o.bolt!=null))return
  gl.enable(gl.BLEND);gl.blendFunc(gl.SRC_ALPHA,gl.ONE);gl.depthMask(0)
  gl.bindBuffer(gl.ARRAY_BUFFER,disc)
  for(const at of attrs)gl.vertexAttribPointer(at,3,gl.FLOAT,false,12,0)
  gl.uniform3f(u.weights,0,0,0)
  for(const {x,z,tint,dx,dz,bolt} of visible){
   if(bolt==null)continue
   gl.uniform3fv(u.accent,tint)
   for(let j=3;j>=0;j--){
    const t=max(0,bolt-.048*j),d=mix(1.73,7.95,t),cross=-1.53*t
    gl.uniform4f(u.place,x+dx*d-dz*cross,z+dz*d+dx*cross,.56-.087*j,1.54+.51*sin(t*PI))
    gl.uniform4f(u.axis,0,1,2,1-j*.22)
    gl.drawArrays(gl.TRIANGLES,0,6)
   }
  }
  gl.depthMask(1);gl.disable(gl.BLEND);gl.blendFunc(gl.ONE,0)
 }
 const dark=[.33,.05,.4],bright=[.17,.29,.48]
 const places=[
   // x,z, unit, world size, bearing, radius of contact shadow
   [-42.6,-.8,4,2.43,.51,4.68],[3.15,52,5,2.44,-.29,4.68],
   [-6,33,6,2.14,.34,2.62],[-8.6,33.4,7,1.74,.91,1.81],[-3.3,35.4,7,1.72,.52,1.81],
   [-50,18,8,1.98,-1.24,2.53],[-51.1,20.5,8,1.37,-1.58,1.76],
   [-19.5,59,9,1.99,.44,2.61],[27,58,10,2.06,-.86,2.61],
   [-58.9,-25.8,11,2.41,-.62,2.68],[-56.6,-28.4,11,1.77,-.88,1.72]
 ]
 let landing=0,clockAnchor=0,wasFlight=false,lastLane=-1,jungleStart=-12,previousTime=-1
 function collect(v,w,h,t){
  const visible=[]
  const route=v.laneIndex,progress=v.routeProgress,clip=v.routeSeconds
  if(progress<1){
   clockAnchor=t+(1-progress)*clip
   landing=clip
   wasFlight=true
   if(route===4)jungleStart=clockAnchor-clip
  }else{
   if(route===4&&lastLane!==4&&lastLane>=0&&t>previousTime&&!wasFlight)jungleStart=t-clip*.78
   wasFlight=false
  }
  lastLane=route;previousTime=t
  const now=t-clockAnchor
  function add(model,x,z,scale,dx,dz,shadow,seed,entrance=1,light=0,lift=0){
   if(!(scale>.025))return
   const py=scale*(model<4?.95:1.25)
   const depth=(v.cam[0]-x)*v.backDir[0]+(v.cam[1]-py)*v.backDir[1]+(v.cam[2]-z)*v.backDir[2]
   if(depth<3||depth>v.dist+95)return
   const [sx,sy]=v.project([x,py,z]),r=scale*(model>11?5:3)*v.focus/depth
   if(abs(sx-200)>w*.5+r||abs(sy-350)>h*.5+r)return
   const period=models[model].period,cycle=seed+now*(round(10/period)*.1)
   const tint=model<6?(model%2?verm:azure):model===12?dark:model===13?bright:neutral
   const o={model,x,z,scale,dx,dz,shadow,cycle,tint,entrance,light,lift}
   visible.push(o);return o
  }
  for(const side of [1,-1]){
   for(const [x,z,k,size,angle,shadow] of places){
    let birth=1,glow=0
    const buff=k===4||k===5
    if(buff){
     glow=.19+.085*sin(now*TAU*.4+x)
     if(route===4&&side===1){
      const start=(k===4?.852:.401)*clip,age=t-jungleStart-start
      birth=C(age/1.27,0,1)
      glow+=.7*Math.exp(-((age-.28)**2)/.14)
      if(age<-.85)continue
     }
    }
    add(k,x*side,z*side,size,side*sin(angle),side*cos(angle),shadow,x*4.13+z,birth,glow)
   }
  }
  add(12,-29,-37,2.93,.53,.848,6.8,.31,1,.22)
  add(13,29,37,2.38,-.55,.835,6.4,.53,1,.21)
  // Keep a single clock through camera changes. Skipping lands in combat.
  const span=landing||clip,age=span+(progress<1?now:max(0,now))
  for(let lane=0;lane<3;lane++){
   for(const part of laneWave(lane,age,span)){
    const {model,x,z,size,dx,dz,j,side}=part
    const o=add(model,x,z,size,dx,dz,size*1.07,.61*j+lane*.37+side*.23,1,0,.052)
    if(o){
     laneCombat(part,models[model])
     Object.assign(o,part)
    }
   }
  }
  return visible
 }

 function paint(view,width,height,t){
  const visible=collect(view,width,height,t)
  if(!visible.length)return
  gl.useProgram(program)
  for(const at of extra)gl.enableVertexAttribArray(at)
  for(const k of ['cam','rightDir','upDir','backDir'])gl.uniform3fv(u[k],view[k])
  gl.uniform2f(u.zoom,view.focus*2/width,view.focus*2/height)
  gl.uniform1f(u.span,view.dist)
  shadows(visible)
  for(const o of visible)mesh(o)
  missiles(visible)
 }
 return function drawUnitsGL(view,width,height,t){
  if(!good||view.cover)return
  try{paint(view,width,height,t)}
  catch{
   good=false
   gl.depthMask(1);gl.disable(gl.BLEND);gl.blendFunc(gl.ONE,0)
  }finally{
   for(const i of extra)gl.disableVertexAttribArray(i)
   restore()
  }
 }
}
function unitGeometryBytes(){return '@@UNIT_BYTES@@'}
