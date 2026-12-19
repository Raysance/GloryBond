const vertexCode=`
precision highp float;
attribute vec3 packedPoint;
attribute vec2 texcoord;
attribute vec2 flags;
uniform vec3 cam,rightDir,upDir,backDir;
uniform vec2 zoom;
uniform float tick,span;
varying vec2 uv;
varying vec3 worldP;
varying vec2 lighting;
varying float distanceZ;
void main(){
 vec3 p=packedPoint*(1./160.);
 float k=flags.x;
 float shade=flags.y*(1./255.);
 if(k>.5 && k<2.5){
  float w=smoothstep(-.3,2.6,p.y)*(k<1.5?.144:.052);
  p.xz+=w*vec2(sin(tick*1.8+p.x*.7+p.z*.57),sin(tick*1.1+p.z*.89));
 }
 uv=texcoord;
 lighting=vec2(k,shade);
 worldP=p;
 vec3 d=p-cam;
 float z=dot(-backDir,d);
 distanceZ=z;
 gl_Position=vec4(vec2(dot(rightDir,d),dot(upDir,d))*zoom,z*1.0033389-2.0033389,z);
 if(k>8.5)gl_Position=vec4(p.xy,.999999,1.);
}`
const fragmentCode=`
precision highp float;
uniform sampler2D floorTex,groveTex,mistTex,shadeTex;
uniform vec3 cam,rightDir,upDir,backDir;
uniform vec2 zoom;
uniform float tick,span;
varying vec2 uv;
varying vec3 worldP;
varying vec2 lighting;
varying float distanceZ;
vec3 daylight=vec3(.99,.939,.785);
vec3 air=vec3(.765,.861,.938);
float cloud(vec2 p){return texture2D(mistTex,fract(p)).r;}
vec3 river(vec3 base,vec2 pos,vec3 mask){
 vec2 uvw=pos*.055;
 vec4 a=texture2D(mistTex,fract(uvw+vec2(tick*.018,-tick*.009)));
 vec4 b=texture2D(mistTex,fract(uvw.yx*1.47+vec2(-tick*.014,tick*.022)+a.gb*.053));
 vec2 n=(a.gb+b.gb-1.);
 float caustic=pow(max(0.,(a.a*.57+b.a*.43-.42)/.58),1.72);
 float light=smoothstep(.49,.94,n.x+.19*n.y);
 float ring=length((pos+vec2(29.3,37.3))*vec2(1.,1.02));
 float seal=(1.-smoothstep(1.,5.6,ring))*(.5+.5*cos(ring*3.-tick*2.55));
 // The bed already carries the water colour. Keep the shallow bank warmer
 // and account for the common terrain exposure applied after this pass.
 vec3 bent=texture2D(floorTex,clamp(uv+n*.0011,0.,1.)).rgb;
 vec3 bed=mix(base,bent,.38);
 float depth=smoothstep(.15,.94,mask.b);
 vec3 c=bed*vec3(.71,.65,.69)+mix(vec3(.226,.231,.19),vec3(.155,.177,.213),depth);
 c+=vec3(.022,.032,.036)*n.x+vec3(.046,.069,.062)*caustic;
 c+=daylight*light*.105+vec3(.04,.058,.06)*seal;
 return mix(base,c,mask.g);
}
void main(){
 float k=lighting.x;
 vec2 q=uv;
 vec3 ray=worldP-cam;
 if(k>8.5){
  ray=rightDir*((uv.x*2.-1.)/zoom.x)+upDir*((uv.y*2.-1.)/zoom.y)-backDir;
  vec2 f=vec2(.5+.38*sin(3.2*uv.x+backDir.x+cam.x*.001),.43+.37*cos(2.65*uv.y+backDir.x*.8));
  vec3 bg=texture2D(groveTex,(vec2(5.,6.)+.02+.96*f)/8.).rgb;
  float fog=cloud(uv*vec2(.91,1.16)+vec2(tick*.003,backDir.x*.13));
  gl_FragColor=vec4(mix(air,bg*.71+.26,.39)+.128*fog,1.);
  return;
 }
 if(abs(k-3.)<.5)q=(vec2(256.,1280.)+4.+248.*fract((uv-.5)*16.))*(1./2048.);
 vec4 s=k<.5?texture2D(floorTex,q):texture2D(groveTex,q);
 if(s.a<.32) discard;
 float sun=lighting.y;
 vec3 c=s.rgb;
 vec2 pos=worldP.xz;
 float wind=cloud(.005*pos+vec2(.003*tick,-.006*tick));
 if(k<.5){
  vec3 field=texture2D(shadeTex,uv).rgb;
  if(field.g>.02)c=river(c,pos,field);
  c*=1.34;
  c*=1.-field.r*vec3(.87,.74,.55);
 }else if(k<1.5){
  c=c*vec3(1.42,1.03,1.98)*(.74+.95*sun)+vec3(.015,.058,.073);
  c+=vec3(.168,.092,.027)*smoothstep(1.32,3.24,worldP.y);
 }else{
  c*=.78+sun*.8;
  if(k<2.5)c=c*vec3(1.06,1.08,1.04)+vec3(.038,.052,.039);
  if(k>4.5){
   bool blue=abs(k-5.)<.5||abs(k-7.)<.5;
   vec3 hue=blue?vec3(.016,.652,1.):vec3(.978,.15,.09);
   float crown=smoothstep(6.64,8.62,worldP.y);
   if(k>6.5)crown=smoothstep(1.94,6.12,worldP.y);
   c=mix(c,c*hue+.24*hue,.44*crown+.052);
   c+=hue*crown*(.27+.14*sin(tick*2.3+pos.x*.23));
   if(!blue)c*=vec3(.99,.736,.766);
  }
 }
 c*=mix(vec3(.859,.924,.993),vec3(1.126,1.078,1.035),smoothstep(-.08,1.06,wind));
 c+=vec3(.009,.018,.037);
 float val=dot(c,vec3(.29,.59,.12));
 c=mix(vec3(val),c,1.072);
 c*=mix(vec3(.965,.992,1.034),vec3(1.061,1.036,.968),smoothstep(.14,.86,val));
 float farFog=smoothstep(.01,.96,(distanceZ-span)/max(50.,span*.53));
 float lowFog=smoothstep(.08,21.,-worldP.y);
 float fog=max(farFog*.63,lowFog*.91);
 vec3 fogColor=mix(air,daylight,smoothstep(.2,.97,wind)*.46);
 c=mix(c,fogColor,fog);
 if(cam.y>41.){
  float h=min(76.,cam.y-5.);
  vec2 drift=(cam.xz+ray.xz*((h-cam.y)/min(-.05,ray.y)))*.009+vec2(-.003*tick,.0013*tick);
  float cover=cloud(drift)*.84+.16*cloud(2.34*drift+.23);
  float alpha=smoothstep(.44,.97,cover)*smoothstep(41.,88.,cam.y);
  float fringe=smoothstep(.14,.55,length((pos-vec2(.0,6.))*.005));
  c=mix(c,vec3(.991,.992,.958),alpha*(.27+.55*fringe));
 }
 gl_FragColor=vec4(c,1.);
}`
// One private, offline report. Decode the quantized stage in four WebGL 1 batches.
// Neighboring vertices were delta-packed by component before block compression.
function sceneBatches(base64){
 let source=base64
 if(typeof source==='string'){
   const binary=atob(base64);source=new Uint8Array(binary.length)
   for(let i=0;i<binary.length;i++)source[i]=binary.charCodeAt(i)
 }
 const length=new DataView(source.buffer).getUint32(0,true)
 if(length<12||length>8500000)throw Error('地图尺寸异常')
 const bytes=new Uint8Array(length)
 let i=4,p=0
 function count(n){
  if(n===15){let add;do{if(i>=source.length)throw Error('地图分段不完整');add=source[i++];n+=add}while(add===255)}
  return n
 }
 while(i<source.length){
  const token=source[i++],plain=count(token>>4)
  bytes.set(source.subarray(i,i+plain),p);p+=plain;i+=plain
  if(i===source.length)break
  const distance=source[i++]|source[i++]<<8,run=count(token&15)+4
  if(!distance||distance>p||p+run>length)throw Error('地图分段错误')
  for(let end=p+run;p<end;p++)bytes[p]=bytes[p-distance]
 }
 if(p!==length)throw Error('地图数量异常')
 const header=new DataView(bytes.buffer)
 p=0
 function number(){let n=header.getUint32(p,true);p+=4;return n}
 function column(out,offset,step,size){
  let value=0
  for(let j=0;j<size;j++){
   const q=bytes[p+j]+(bytes[p+j+size]<<8)
   value+=(q>>>1)^-(q&1);out[offset+j*step]=value
  }
  p+=2*size
 }
 const n=number(),batches=[]
 for(let j=0;j<n;j++){
  const nv=number(),ni=number()
  if(nv>65535||ni>1000000||ni%3)throw Error('地图索引无效')
  const vertices=new Uint16Array(nv*6),indices=new Uint16Array(ni)
  for(let k=0;k<6;k++)column(vertices,k,6,nv)
  column(indices,0,1,ni)
  batches.push({vertices,indices})
 }
 if(p!==length)throw Error('地图数据不完整')
 return batches
}
function glValley(){
 if(!A.grove||!A.floor||!A.mist||!A.shade)return null
 const canvas=document.createElement('canvas')
 const gl=canvas.getContext('webgl',{alpha:false,antialias:true,depth:true,stencil:false,preserveDrawingBuffer:false})
 if(!gl||gl.getParameter(gl.MAX_TEXTURE_SIZE)<2048)return null
 let pr,loc,attrs,batches,dead=false
 let drawUnitsGL=null
 const textures=['floor','grove','mist','shade']
 function init(){
  function shader(type,code){
   let s=gl.createShader(type);gl.shaderSource(s,code);gl.compileShader(s)
   if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s))
   return s
  }
  pr=gl.createProgram()
  gl.attachShader(pr,shader(gl.VERTEX_SHADER,vertexCode));gl.attachShader(pr,shader(gl.FRAGMENT_SHADER,fragmentCode))
  gl.linkProgram(pr)
  if(!gl.getProgramParameter(pr,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(pr))
  gl.useProgram(pr);gl.enable(gl.DEPTH_TEST)
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL,false)
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,false)
  textures.forEach((name,i)=>{
   const tex=gl.createTexture()
   gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,tex)
   gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,A[name])
   for(const a of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,a,gl.CLAMP_TO_EDGE)
   gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR)
   gl.generateMipmap(gl.TEXTURE_2D)
   gl.uniform1i(gl.getUniformLocation(pr,name+'Tex'),i)
  })
  function upload(type,values){
   const buf=gl.createBuffer()
   gl.bindBuffer(type,buf);gl.bufferData(type,values,gl.STATIC_DRAW);return buf
  }
  batches=sceneBatches(document.getElementById('relief')._value||document.getElementById('relief').textContent.trim()).map(({vertices,indices})=>({
    v:upload(gl.ARRAY_BUFFER,vertices),e:upload(gl.ELEMENT_ARRAY_BUFFER,indices),n:indices.length
  }))
  attrs=['packedPoint','texcoord','flags'].map(x=>gl.getAttribLocation(pr,x))
  for(const at of attrs)gl.enableVertexAttribArray(at)
  loc=Object.fromEntries(['cam','rightDir','upDir','backDir','tick','zoom','span'].map(x=>[x,gl.getUniformLocation(pr,x)]))
  if(gl.getError()!==gl.NO_ERROR)throw Error('无法初始化立体场景')
  try{drawUnitsGL=typeof createUnitRenderer==='function'?createUnitRenderer(gl):null}
  catch{drawUnitsGL=null}
 }
 init()
 canvas.addEventListener('webglcontextlost',e=>{
   e.preventDefault();dead=true
   loadLaneStills()
 })
 canvas.addEventListener('webglcontextrestored',()=>{try{init();dead=false}catch{dead=true}})
 let budget=982000,previous=0,late=0
 return (v,w,h,t)=>{
   if(dead||gl.isContextLost())return null
   const elapsed=t-previous;previous=t
   if(elapsed>0&&elapsed<.19)late=elapsed>.066?late+1:max(0,late-1)
   if(late>=5&&budget>392000){budget=max(392000,round(budget*.66));late=0}
   let pixel=min(2.35,sqrt(budget/(w*h)))
   let a=round(w*pixel),b=round(h*pixel)
   if(canvas.width!==a||canvas.height!==b){canvas.width=a;canvas.height=b}
   gl.viewport(0,0,a,b);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT)
   for(const key of ['cam','rightDir','upDir','backDir'])gl.uniform3fv(loc[key],v[key])
   gl.uniform2f(loc.zoom,v.focus*2/w,v.focus*2/h)
   gl.uniform1f(loc.tick,t);gl.uniform1f(loc.span,v.dist)
   for(const batch of batches){
    gl.bindBuffer(gl.ARRAY_BUFFER,batch.v);gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,batch.e)
    gl.vertexAttribPointer(attrs[0],3,gl.SHORT,false,12,0)
    gl.vertexAttribPointer(attrs[1],2,gl.UNSIGNED_SHORT,true,12,6)
    gl.vertexAttribPointer(attrs[2],2,gl.UNSIGNED_BYTE,false,12,10)
    gl.drawElements(gl.TRIANGLES,batch.n,gl.UNSIGNED_SHORT,0)
   }
   if(drawUnitsGL)drawUnitsGL(v,w,h,t)
   return canvas
 }
}
const smooth=x=>{x=C(x,0,1);return x*x*(3-2*x)}
// Time, look in X/Y/Z, heading, distance, elevation and bank, in the scene's
// own coordinate system. +Z is down the map. Blue starts in the southwest.
const coverTime=.46,routeSeconds=[6.5,5,7.5,7.5,9.5],orbitSeconds=30
const flightStart=[0,-4,1,-3,.02,222,1.09,0]
const dive=[.121,-33,2,29,-.39,113,1.15,-.028]
const gate=[.245,-64.3,2.4,64.3,-.69,61,1.02,-.018]
// After reaching farm, follow the river to mid and come back through the
// friendly red jungle. Neighbouring keys keep velocity continuous at the seam.
const farm=[69.4,1.75,72.25,-1.77,35.5,.87,0]
const leaveFarm=[61.5,1.9,63,-1.68,37,.89,.006]
const joinFarm=[58,1.85,78.5,-1.58,37,.9,-.007]
const patrol=[
 [-1.8,...joinFarm],[0,...farm],[1.8,...leaveFarm],
 [5.5,42,2.2,45,-1.28,39,.93,.009],
 [9.5,21,2.1,26,-.94,39,.93,.004],
 [13,2,1.85,3,-.7,37,.88,-.003],
 [14.5,-7,1.85,8,-.68,37,.88,-.004],
 [17.5,-5,2.1,31,-.93,39,.94,-.007],
 [20.5,3,2,52,-1.17,39,.94,-.005],
 [24,25,2,71,-1.42,39,.93,-.003],
 [orbitSeconds-1.8,...joinFarm],[orbitSeconds,...farm],[orbitSeconds+1.8,...leaveFarm]
]
const railKeys=[
 [flightStart,dive,gate,
  [.34,-60,2,60,-.8,59,.94,-.017],
  [.54,-38,2.3,38,-.79,51,.90,.013],
  [.73,-16,2.6,16,-.66,47,.89,.027],
  [.86,-6,2.4,7,-.28,45,.941,.011],
  [1,-.35,1.6,2.25,.276,43,.967,0]],
 // Spawn to farm first. Continue straight into the patrol without a stop.
 [flightStart,
  [.11,-40,1.7,40,-.38,96,1.04,-.024],
  [.207,-64,2.4,64,-.71,52,.816,-.022],
  [.32,-49,2.3,74,-1.12,46,.796,-.014],
  [.49,-18,2.2,77.7,-1.43,43,.787,-.006],
  [.66,15,2.15,78.2,-1.54,41,.81,.01],
  [.82,44,2,78.6,-1.55,39,.858,.006],
  [.91,60,1.9,73.8125,-1.6,37,.89,-.006],
  [1,...farm],[1+1.8/routeSeconds[1],...leaveFarm]],
 [flightStart,dive,gate,
  [.33,-74,2.4,53,-.4,60,1.07,.026],
  [.45,-77.2,2.8,29,-.08,58,1.06,.013],
  [.62,-78,3,-9,.025,54,.98,-.007],
  [.78,-78.3,2.8,-48,-.09,49,.95,-.026],
  [.9,-76,2,-65.7,-.20,45,.956,-.018],
  [1,-70.9,1.65,-69.9,.318,43,.976,0]],
 [flightStart,dive,gate,
  [.33,-53,2.4,74,-1.12,60,1.07,-.026],
  [.45,-29,2.8,77.2,-1.48,58,1.06,-.013],
  [.62,9,3,78,-1.59,54,.98,.007],
  [.78,48,2.8,78.3,-1.48,49,.95,.026],
  [.9,65.7,2,76,-1.37,45,.956,.018],
  [1,69.9,1.65,70.9,-1.89,43,.976,0]],
 [flightStart,dive,gate,
  [.34,-36,2.2,59,-1,65,1,-.024],
  [.47,4,2,52,-.8,52,.94,.035],
  [.56,-6,2,34,-.25,60,1.04,.027],
  [.66,-26,2,24,.09,67,1.1,.022],
  [.76,-50,2,17,.26,58,.94,-.018],
  [.843,-56,2,-8,.01,59,1,-.031],
  [.9,-52,2,-14,-.31,52,.89,-.019],
  [1,-42,1.55,1.5,-.41,46,.853,0]]
]
// Shape-preserving cubic interpolation keeps the look point on each lane.
// At corners it eases only the reversing axis without stopping the entire rig.
function railPose(rows,u){
 let n=1
 while(n<rows.length-1&&u>rows[n][0])n++
 const a=rows[n-1],b=rows[n],span=b[0]-a[0],q=C((u-a[0])/span,0,1)
 const v=q*(1-q),left=v*(1-q),right=v*q
 function slope(j,k){
  if(j<=0||j>=rows.length-1)return 0
  const l=rows[j-1],o=rows[j],r=rows[j+1]
  const d=(o[k]-l[k])/(o[0]-l[0]),e=(r[k]-o[k])/(r[0]-o[0])
  return d*e>0?2*d*e/(d+e):0
 }
 const result=[]
 for(let k=1;k<a.length;k++)
  result.push(mix(a[k],b[k],smooth(q))+span*(left*slope(n-1,k)-right*slope(n,k)))
 return result
}
function routePose(i,seconds=0){
 return i===1?railPose(patrol,seconds%orbitSeconds):railKeys[i].at(-1).slice(1)
}
function flight(p,i,theta,t,from=i,blend=1,roamTime=0,source=null){
 const x=C((p-coverTime)/(1-coverTime),0,1),u=smooth(blend),hop=sin(PI*u)
 const end=x<1?railPose(railKeys[i],x):routePose(i,roamTime)
 const last=source||routePose(from)
 const pose=u>=1?end:end.map((v,j)=>j===3?last[j]+u*Math.atan2(sin(v-last[j]),cos(v-last[j])):mix(last[j],v,u))
 const river=i===1||from===1
 pose[4]+=(river?16:56)*hop;pose[5]=min(1.37,pose[5]+(river?.072:.24)*hop)
 const [tx,h,tz,turn,dist,pitch,roll]=pose
 const look=[tx,h,tz]
 const yaw=turn+theta*.72+.027*sin(.7*t)*(1-smooth(x/.24))*u
 const backDir=[sin(yaw)*cos(pitch),sin(pitch),cos(yaw)*cos(pitch)]
 const right=[cos(yaw),0,-sin(yaw)],up=[-sin(yaw)*sin(pitch),cos(pitch),-cos(yaw)*sin(pitch)]
 const rightDir=right.map((v,j)=>v*cos(roll)+up[j]*sin(roll))
 const upDir=up.map((v,j)=>v*cos(roll)-right[j]*sin(roll))
 const cam=look.map((u,j)=>u+dist*backDir[j])
 const focus=600
 function project(q){
   const dot=v=>v[0]*(q[0]-cam[0])+v[1]*(q[1]-cam[1])+v[2]*(q[2]-cam[2])
   const f=-focus/dot(backDir)
   return [200+f*dot(rightDir),350-f*dot(upDir)]
 }
 return {cam,rightDir,upDir,backDir,dist,focus,project,look,pose,
  routeProgress:x,laneIndex:i,roamTime,routeSeconds:routeSeconds[i],cover:p<=coverTime}
}

// In browsers that cannot create a GL context, a locally encoded pass uses the
// same camera and actual scene. The stills remain available if autoplay fails.
let descent=null
const canPlayRoute=video=>video.canPlayType?.('video/mp4; codecs="avc1.4D401F"')
function prepareDescent(){
 if(reduce||descent)return
 const player=document.createElement('video'),src=$('descent')
 if(!src?.textContent.trim()||!canPlayRoute(player))return
 player.muted=true;player.playsInline=true;player.preload='auto'
 player.setAttribute('playsinline','');player.setAttribute('webkit-playsinline','')
 player.src=src.textContent.startsWith('assets/')?src.textContent.trim():'data:video/mp4;base64,'+src.textContent.trim()
 player.addEventListener('error',()=>{if(descent===player)descent=null},{once:true})
 descent=player
}
function launchDescent(){
 // The builder embeds the clip for this player's primary lane.
 if(reduce)return false
 prepareDescent()
 if(!descent)return false
 try{
  if(descent.currentTime>.08)descent.currentTime=0
  const playing=descent.play()
  playing?.catch(e=>{if(e.name!=='AbortError'&&S.movie&&S.launch)action('skip')})
  return true
 }catch{return false}
}
function pauseDescent(){
 if(descent&&!descent.paused)descent.pause()
}
// In a non-GL view, load only the current lane's action loop. The approach
// clip never repeats and an unsupported video leaves the landing still visible.
let ambientFilm=null,ambientLane=-1
const blockedLoops=new Set()
function pauseAmbient(){
 if(ambientFilm&&!ambientFilm.paused)ambientFilm.pause()
}
function playAmbient(lane){
 if(reduce||lane===4||blockedLoops.has(lane))return
 if(!ambientFilm||ambientLane!==lane){
   pauseAmbient()
   const raw=lane===1?$('roaming')?.textContent:JSON.parse($('duels')?.textContent||'{}')[lane]
   const video=document.createElement('video')
   if(!raw?.trim()||!canPlayRoute(video)){blockedLoops.add(lane);return}
   video.muted=true;video.loop=true;video.playsInline=true
   video.setAttribute('playsinline','');video.setAttribute('webkit-playsinline','')
   video.addEventListener('error',()=>{
     blockedLoops.add(lane)
     if(video===ambientFilm)ambientFilm=null
   },{once:true})
   video.src=raw.startsWith('assets/')?raw.trim():'data:video/mp4;base64,'+raw.trim()
   ambientFilm=video;ambientLane=lane
 }
 try{ambientFilm.play()?.catch(e=>{if(e.name!=='AbortError')blockedLoops.add(lane)})}
 catch{blockedLoops.add(lane)}
}
