// A side swipe stays on the current page, even if it curls up at the end.
function trackAxis(path,dx,dy){
 const x=Math.abs(dx),y=Math.abs(dy),distance=Math.hypot(x,y)
 path.far=Math.max(path.far||0,distance)
 path.lateral=Math.max(path.lateral||0,x)
 if(!path.axis&&Math.max(x,y)>=9){
   if(x>=.8*y)path.axis='x'
   else if(y>=2.5*x)path.axis='y'
   else path.axis='diagonal'
 }
 if(path.axis==='y'&&x>=14&&x>.55*y)path.axis='diagonal'
 return path.axis
}
function finishGesture(path,dx,dy,sameButton=false){
 const axis=trackAxis(path,dx,dy)
 if(path.far<(sameButton?13:8))return 'tap'
 if(axis==='x'&&Math.abs(dx)>=34)return 'pan'
 if(axis==='y'&&path.lateral<=32&&Math.abs(dy)>=68&&Math.abs(dy)>2.6*path.lateral)return 'turn'
 return 'cancel'
}
// A trackpad sends both axes and an inertial tail. One burst must not change chapters twice.
function wheelGesture(wheel,e,now){
 const unit=e.deltaMode===1?18:e.deltaMode===2?500:1
 const dx=(e.shiftKey&&!e.deltaX?e.deltaY:e.deltaX)*unit,dy=e.shiftKey?0:e.deltaY*unit
 if(wheel.at==null||now-wheel.at>300){
   Object.assign(wheel,{dx:0,dy:0,x:0,y:0,axis:'',done:false})
 }
 wheel.at=now
 if(wheel.done)return null
 wheel.dx+=dx;wheel.dy+=dy;wheel.x+=Math.abs(dx);wheel.y+=Math.abs(dy)
 if(!wheel.axis&&wheel.x+wheel.y>=11){
   if(wheel.x>=.68*wheel.y)wheel.axis='x'
   else if(wheel.y>=2.8*wheel.x)wheel.axis='y'
   else wheel.axis='diagonal'
 }
 if(wheel.axis==='x'&&Math.abs(wheel.dx)>=36){
   wheel.done=true;return {kind:'pan',direction:Math.sign(wheel.dx)}
 }
 if(wheel.axis==='y'&&wheel.x>Math.max(8,wheel.y*.4))wheel.axis='diagonal'
 if(wheel.axis==='y'&&Math.abs(wheel.dy)>=(e.deltaMode?48:76)&&wheel.y>=2.8*wheel.x){
   wheel.done=true;return {kind:'turn',direction:Math.sign(wheel.dy)}
 }
 return null
}

// A canvas tap is handled on pointerup. Its compatibility click can land on
// a newly opened dialog, or on the avatar that has just moved to the centre.
function guardCanvasClicks(doc){
 let until=0
 // A fresh press is always independent. Some WebViews report detail=0
 // for touch clicks, including the click following a replaced button.
 for(const type of ['pointerdown','keydown'])doc.addEventListener(type,()=>{until=0},true)
 doc.addEventListener('click',e=>{
   if(!until||performance.now()>until)return
   until=0
   e.preventDefault()
   e.stopImmediatePropagation()
 },true)
 return ()=>{until=performance.now()+600}
}
// Native toolbar buttons are outside the canvas gesture surface.
function protectControls(root){
 let press=null
 root.addEventListener('pointerdown',e=>{
   const button=e.target.closest('nav button,footer button')
   press=button?{button,id:e.pointerId,x:e.clientX,y:e.clientY}:null
 },true)
 const move=e=>{
   if(!press||press.id!==e.pointerId)return
   if(Math.hypot(e.clientX-press.x,e.clientY-press.y)>=9||e.type==='pointercancel')press.drag=true
   if(e.type!=='pointermove')press.until=performance.now()+600
 }
 for(const type of ['pointermove','pointerup','pointercancel'])root.addEventListener(type,move,true)
 root.addEventListener('click',e=>{
   if(!press?.drag||!e.detail&&!e.pointerType||performance.now()>press.until)return
   if(press.button===e.target.closest('button')){
     e.preventDefault();e.stopImmediatePropagation();press=null
   }
 },true)
}
