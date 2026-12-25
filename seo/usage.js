/* Aggregate counters only. The endpoint accepts public catalog IDs and enums. */
(()=>{
'use strict';
const pref='ol.stats.off';
function disabled(){
 try{return location.origin!=='https://openlevantine.org'||window.top!==window||
   navigator.webdriver||navigator.globalPrivacyControl||navigator.doNotTrack==='1'||
   localStorage.getItem(pref)==='1'||sessionStorage.getItem('ol.test')==='1'}
 catch{return true}
}
if(new URLSearchParams(location.search).has('ol-test')){try{sessionStorage.setItem('ol.test','1')}catch{}return}
if(disabled())return;
const queue=new Map();
let timer;
function flush(){
 clearTimeout(timer);timer=null;
 if(disabled()){queue.clear();return}
 if(!queue.size)return;
 const body=JSON.stringify([...queue.values()]);queue.clear();
 fetch('https://stats.openlevantine.org/collect',{method:'POST',credentials:'omit',
   headers:{'Content-Type':'text/plain'},referrerPolicy:'no-referrer',redirect:'error',
   body,keepalive:true}).catch(()=>{});
}
function count(key,item){
 if(!item||disabled())return;
 const k=key+'|'+item;
 if(!queue.has(k))queue.set(k,[key,item,0]);
 if(++queue.get(k)[2]>=20||queue.size>=16)flush();
 else if(!timer)timer=setTimeout(flush,4500)
}
addEventListener('pagehide',flush);
document.addEventListener('visibilitychange',()=>{if(document.hidden)flush()});
addEventListener('storage',()=>{if(disabled())queue.clear()});
// Existing Cloudflare visitor beacon follows the same opt-out.
const tag=document.currentScript;
if(tag?.dataset.beacon){
 const s=document.createElement('script');s.type='module';s.src='https://static.cloudflareinsights.com/beacon.min.js';
 s.dataset.cfBeacon=tag.dataset.beacon;document.head.append(s)
}
const course=location.pathname.match(/^\/Lesson-(\d\d)-Course\.html$/);
if(course){
 const id=String(+course[1]),audio=document.getElementById('audio');
 count('lesson_open',id);
 if(!audio)return;
 // Keep only chapter indexes and a completion flag in this tab. Never send clip IDs.
 const chapters=[...document.querySelectorAll('section.chapter')].filter(c=>c.querySelector('button[data-clip]'));
 const last=chapters.length-1,key='ol.dli.v2.'+id;
 let state={};
 try{state=JSON.parse(sessionStorage.getItem(key))||{}}catch{}
 const seen=new Set(Array.isArray(state.seen)?state.seen.filter(i=>Number.isInteger(i)&&i>=0&&i<=last):[]);
 let finished=!!state.finished,pending=null,main=false;
 function save(){
  try{sessionStorage.setItem(key,JSON.stringify({seen:[...seen],finished}))}catch{}
 }
 document.addEventListener('click',e=>{
  const b=e.target.closest('button[data-clip]');if(!b||!e.isTrusted)return;
  pending={index:chapters.indexOf(b.closest('section.chapter')),clip:b.dataset.clip}
 },true);
 audio.addEventListener('emptied',()=>{main=false});
 audio.addEventListener('playing',()=>{
  if(!pending||disabled())return;
  const {index,clip}=pending;pending=null;
  main=index>=0&&index===last&&clip==='vocabulary-all';
  if(!seen.size)count('lesson_start',id);
  count('lesson_audio',id);
  if(index<0||seen.has(index))return;
  seen.add(index);save();count('lesson_frame',id);
  for(const p of [50,75,90]){
   if(seen.size===Math.ceil(chapters.length*p/100))count('lesson_'+p,id)
  }
 });
 audio.addEventListener('ended',()=>{
  if(disabled()||finished||!main||seen.size*10<chapters.length*9)return;
  // Media played ranges exclude skipped gaps and merge repeated passages.
  const {played,duration}=audio;
  if(!Number.isFinite(duration)||duration<=0)return;
  let seconds=0;
  for(let i=0;i<played.length;i++)seconds+=played.end(i)-played.start(i);
  if(seconds<duration*.98)return;
  finished=true;save();count('lesson_complete',id)
 });
 return
}
if(!document.querySelector('#main')||typeof findWords!=='function'||location.pathname.startsWith('/blog/'))return;
let submitted=false,lastEntry='',lastRoute='',sound='unknown';
const identifier=i=>heads[i]?.[6];
function search(){
 const value=document.querySelector('#query')?.value.trim();
 if(!value||!lexReady||submitted)return;
 submitted=true;
 const hits=findWords(value,6),q=norm(value).replace(/^to /,''),t=typedReading(value);
 let type='other';
 if(/[ء-ي]/.test(value))type='ar';
 else if(/[235679ḥḵšʕʔḡžṣḍṭẓ]/i.test(value))type='latin';
 else if(hits.length){
  const [,readings,words]=searchData[hits[0].i];
  const english=words.some(w=>w===q||w.startsWith(q+' '));
  const roman=readings.some(w=>readingScore(t,w)>=109);
  if(english!==roman)type=english?'en':'latin'
 }
 count('search',type+(hits.length?'_hit':'_miss'))
}
document.addEventListener('input',e=>{if(e.target.id==='query')submitted=false},true);
document.addEventListener('submit',e=>{
 if(e.target.id!=='search')return;
 submitted=false;
 if(lexReady)search();else if(typeof lexRequest!=='undefined'&&lexRequest)lexRequest.then(search).catch(()=>{})
},true);
let pendingSource='entry',activeWord=null;
document.addEventListener('click',e=>{
 if(!e.isTrusted)return;
 const b=e.target.closest('[data-act]'),a=b?.dataset.act,v=b?.dataset.v;
 const link=e.target.closest('a');
 if(link?.matches('.hitLink,#suggest a'))search();
 if(link?.getAttribute('href')?.includes('#dictionary?id='))pendingSource=link.closest('.entryText,.sideentry')?'related':'entry';
 if(a==='token'||a==='sense'){
  if(route==='read'&&(readEditing||window.getSelection()?.toString()))return;
  const [line,index,sense=0]=v.split(':').map(Number);
  const match=listOfHits.get(line)?.[index]?.matches?.[sense];
  if(match){
   activeWord=identifier(match.i);
   if(route==='watch'){count('video_word',activeEpisode().video);count('watch_word',activeWord)}
   else if(route==='read')count('read_word',activeWord)
  }
 }
 if(['say','clip','phraseAudio'].includes(a)){
  sound=(a==='say'?identifier(+v):a==='phraseAudio'?recordedPhraseAlias(v)?.id:
     route==='dictionary'?identifier(selected):activeWord)||'unknown';
  count('sound_click',sound)
 }
},true);
wordAudio.addEventListener('playing',()=>count('sound_play',sound));
wordAudio.addEventListener('error',()=>{if(wordAudio.src)count('sound_fail',sound)});
document.addEventListener('change',e=>{
 const key=e.target.dataset.switch;
 if(route==='watch'&&['roman','english'].includes(key))count('switch',key+(e.target.checked?'_on':'_off'))
});
function page(){
 if(lastRoute!==route){lastRoute=route;count('view',route)}
 const current=route==='dictionary'&&document.getElementById('entry')&&lexReady?identifier(selected):'';
 if(current&&current!==lastEntry){count(pendingSource,current);pendingSource='entry'}
 lastEntry=current;
}
addEventListener('hashchange',()=>{submitted=false;page()});
page();if(typeof lexRequest!=='undefined')lexRequest?.then(page).catch(()=>{});
let player,previous,video,elapsed=0,covered,done;
function once(event){if(!done.has(event)){done.add(event);count('video_'+event,video)}}
function sample(){
 if(route!=='watch'||!media||!ready||!playing||watchSaving){previous=null;return}
 if(media!==player){
   player=media;video=activeEpisode().video;previous=null;elapsed=0;covered=new Set();done=new Set()
 }
 if(player.getPlayerState()!==1){previous=null;return}
 const now=player.getCurrentTime(),duration=player.getDuration(),prev=previous;previous=now;
 once('start');if(prev==null||now<=prev||now-prev>1.6||!duration)return;
 elapsed+=now-prev;if(elapsed>=30)once('30s');
 for(let tick=Math.floor(prev*4);tick<Math.floor(now*4);tick++)covered.add(tick);
 for(const p of [25,50,75,90])if(covered.size*25>=duration*p)once(String(p))
}
setInterval(()=>{try{sample()}catch{previous=null}},450);
window.olReplay=()=>{if(route==='watch'&&displayed>=0)count('video_repeat',activeEpisode().video)};
})();
