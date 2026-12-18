// Client cues and one official voice line. Fetch nothing while muted.
let audio,master,soundOn=false,theme=null,toggleSerial=0,beatAt=-Infinity
let themeGain=null,voicePlayer=null,finaleCue=null
const buffers=new Map(),playing=new Set()
const volumes={click:.48,cancel:.48,switch:.39,confirm:.52,valley:.24,voice:.9}
function record(name){
 if(!sounds[name])return Promise.reject(Error('missing sound'))
 if(!buffers.has(name)){
   const file=sounds[name]
   let bytes
   if(file.startsWith('data:')){
     const binary=atob(file.slice(file.indexOf(',')+1)),b=new Uint8Array(binary.length)
     for(let i=0;i<binary.length;i++)b[i]=binary.charCodeAt(i)
     bytes=Promise.resolve(b.buffer)
   }else{
     bytes=fetch(file,{credentials:'same-origin'}).then(r=>{if(!r.ok)throw Error();return r.arrayBuffer()})
   }
   buffers.set(name,bytes.then(data=>new Promise((yes,no)=>audio.decodeAudioData(data,yes,no))).catch(e=>{buffers.delete(name);throw e}))
 }
 return buffers.get(name)
}
function balanceMusic(){
 if(!themeGain)return
 const now=audio.currentTime
 if(themeGain.cancelAndHoldAtTime)themeGain.cancelAndHoldAtTime(now)
 else themeGain.cancelScheduledValues(now)
 themeGain.setTargetAtTime(voicePlayer ? .045 : volumes.valley, now, voicePlayer ? .045 : .2)
}
function stopVoice(){
 if(!voicePlayer)return
 const node=voicePlayer
 voicePlayer=null
 node.stop()
 balanceMusic()
}
function playRecording(name,buffer){
 if(!soundOn||document.hidden||audio.state!=='running')return
 const node=audio.createBufferSource(),volume=audio.createGain()
 node.buffer=buffer;node.loop=name==='valley';volume.gain.value=volumes[name]
 node.connect(volume);volume.connect(master)
 if(node.loop){
   theme=node;themeGain=volume.gain
   if(voicePlayer)balanceMusic()
 }else if(name==='voice'){
   voicePlayer=node;balanceMusic()
 }else{
    if(playing.size>2)playing.values().next().value.stop()
    playing.add(node)
 }
 node.onended=()=>{
   if(voicePlayer===node){voicePlayer=null;balanceMusic()}
   playing.delete(node);node.disconnect();volume.disconnect()
 }
 node.start()
}
function warmFinaleVoice(){
 const cue=finaleCue
 if(!cue||cue.loading||cue.played||cue.buffer||!soundOn||document.hidden)return
 cue.loading=true
 record('voice').then(buffer=>{
   if(finaleCue===cue)cue.buffer=buffer
 }).catch(()=>{}).finally(()=>{cue.loading=false})
}
function soundPage(page){
 if(page!==9){finaleCue=null;stopVoice();return}
 if(!sounds.voice)return
 finaleCue??={played:false,loading:false,buffer:null}
 warmFinaleVoice()
}
// The same clock drives the lettering and the voice, including paused transitions.
function playFinaleVoice(){
 const cue=finaleCue
 if(!cue?.buffer||cue.played||!soundOn||audio.state!=='running'||document.hidden)return
 if(S.page!==9||(!reduce&&T<S.verseAt))return
 cue.played=true
 playRecording('voice',cue.buffer)
}
function strike(name='click'){
 if(!audio||!soundOn||document.hidden)return
 const serial=toggleSerial,now=performance.now()
 if(now-beatAt<85)return
 beatAt=now
 record(name).then(buffer=>{
   if(toggleSerial===serial&&performance.now()-now<510)playRecording(name,buffer)
 }).catch(()=>{})
}
function heroChime(){strike('confirm')}
function flySound(){strike('switch')}
function passSound(){strike('switch')}
function muteSound(){
 ++toggleSerial;soundOn=false
 if(theme){theme.stop();theme=null;themeGain=null}
 stopVoice()
 for(const node of playing)node.stop()
 playing.clear()
 $('sound').setAttribute('aria-pressed','false')
 $('sound').setAttribute('aria-label','开启声音')
}
$('sound').onclick=async()=>{
 if(soundOn){muteSound();return}
 const id=++toggleSerial
 try{
   if(!audio){
     audio=new (window.AudioContext||window.webkitAudioContext)()
     master=audio.createGain();master.connect(audio.destination)
   }
   soundOn=true
   if(audio.state!=='running')await audio.resume()
   if(id!==toggleSerial)return
   $('sound').setAttribute('aria-pressed','true');$('sound').setAttribute('aria-label','关闭声音')
   strike('click')
   warmFinaleVoice()
   for(const n of ['cancel','switch','confirm'])record(n).catch(()=>{})
   if(sounds.valley){
    const buffer=await record('valley').catch(()=>null)
    if(buffer&&id===toggleSerial&&!theme)playRecording('valley',buffer)
   }
 }catch{if(id===toggleSerial)muteSound()}
}
document.addEventListener('visibilitychange',()=>{
 if(!audio||!soundOn)return
 if(document.hidden){stopVoice();audio.suspend().catch(()=>{})}
 else audio.resume().then(()=>{
   warmFinaleVoice()
   if(!theme&&soundOn&&buffers.has('valley'))record('valley').then(b=>{if(!theme)playRecording('valley',b)}).catch(()=>{})
 }).catch(()=>{})
})
window.addEventListener('pagehide',muteSound)
