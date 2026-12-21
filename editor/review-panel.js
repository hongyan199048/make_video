// Each revision keeps its own playback position, draft and browser storage key.
function createReview(host, all, index){
const data=all[index];
const root=host.attachShadow({mode:'open'});
root.innerHTML=`
<header><h2>审片</h2><select id="revision" aria-label="审片版本"></select><small id="version"></small><button id="focus">专注审片</button><button id="import">导入意见</button><input id="open" type="file" accept=".json" hidden><button id="export">导出意见</button></header>
<main><section>
<div class="stage card"><nav><div id="versions" class="group"></div>
<select id="compare" aria-label="同步对比"><option value="">同步对比</option></select></nav>
<div class="deck" id="deck"><div id="surface"><video id="film" playsinline preload="auto"></video><canvas id="ink"></canvas></div><video id="other" muted playsinline hidden></video></div>
<div class="bar"><button id="prev"></button><button id="play"></button><button id="next"></button><span id="clock"></span>
<select id="speed" aria-label="倍速"><option value="0.5">0.5×</option><option value="1" selected>1×</option><option value="1.5">1.5×</option><option value="2">2×</option></select>
<button id="mute"></button><button id="full"></button></div></div>
<div class="timeline card"><div class="heading"><h3>时间轴</h3>
<button id="loop-shot" class="jump">循环本镜</button><button id="handles" class="jump">前后 1 秒</button>
<button id="in" class="jump">设 A</button><button id="out" class="jump">设 B</button><button id="cancel" class="jump">清除</button><small id="range"></small></div>
<div id="tracks"><div id="strip"></div><div id="subs"></div><div id="marks"></div><canvas id="wave" width="1200" height="38"></canvas><div id="audio"></div><div id="issues"></div><div id="cursor"></div></div>
</div>
</section>
<aside class="card"><div class="heading"><b id="shot" class="shot-id"></b><h2 id="section"></h2><button class="jump" id="story">回分镜</button></div>
<p id="desc"></p><p id="info"></p><p id="levels"></p><p id="warn"></p><hr>
<h2>看片意见 <small id="count"></small></h2>
<div class="actions" id="tools"><select id="shape" aria-label="批注工具"><option value="point">定位点</option><option value="ellipse">画圈</option><option value="rect">画框</option><option value="arrow">箭头</option><option value="label">文字</option></select><button id="undo" class="jump">撤销标记</button><small>拖动绘制</small></div>
<textarea id="text" rows="3" aria-label="看片意见" placeholder="点击画面标记位置，或直接写意见"></textarea>
<div class="actions"><button id="add" class="primary">记在当前帧</button><small>⌘ / Ctrl + Enter</small></div>
<p id="notice">意见保存在当前浏览器，导出后可交给剪辑助手。</p><div id="notes"></div></aside></main>
`;
root.prepend(document.getElementById('controls').cloneNode(true),document.getElementById('review-style').content.cloneNode(true));
const el=id=>root.getElementById(id),v=el('film'),o=el('other'),ctx=el('wave').getContext('2d');
function control(id,key,text){
 const b=el(id);
 b.title=text;
 b.setAttribute('aria-label',text);
 b.replaceChildren(icon(key,18));
}
control('prev','prev','上一帧');
control('next','next','下一帧');
control('play','play','播放');
control('mute','mute','静音');
control('full','full','全屏');
for(const key of ['import','export'])el(key).prepend(icon(key,15));
el('story').prepend(icon('back',14));
const key='tv2/'+data.project+'/'+data.version+'/'+data.files[0].sha256;
const label=f=>(f.tag.includes('EN')?'海外':'国内')+' · '+f.tag.slice(0,2);
const store=reviewBook(data);
let marker=null,comments=[],current=0,buttons=[],frames=[],cache=-1;
try{comments=store.comments??(session.boot?[]:JSON.parse(localStorage.getItem(key)||'[]'))}catch{el('notice').textContent='无法读取本地记录，请及时导出'}
if(session.boot)el('notice').textContent='意见自动保存到本期草稿。点画面标位置，或拖动画框。';
el('focus').onclick=()=>{
 const on=document.body.classList.toggle('focus-review');
 el('focus').textContent=on?'退出专注':'专注审片';window.scrollTo(0,0)
};
el('focus').textContent=document.body.classList.contains('focus-review')?'退出专注':'专注审片';
el('version').textContent=(data.preview?'粗剪':'双语候选')+' · '+data.duration.toFixed(1)+' s';
function btn(parent,title,fn){let b=document.createElement('button');b.textContent=title;b.onclick=fn;parent.append(b);return b}
function shotAt(t){let i=data.shots.findIndex(s=>t<s.end);return i<0?data.shots.length-1:i}
function seek(t){clearDrawing();v.pause();v.currentTime=Math.min(Math.max(0,t),data.duration-1/30);sync(true);draw()}
function select(i,t=v.currentTime||0){
 clearDrawing();current=i;el("deck").classList.toggle("landscape",data.files[i].tag.startsWith("横版"));v.pause();v.src=data.files[i].file;v.currentTime=t;v.playbackRate=+el('speed').value;
 buttons.forEach((b,k)=>{b.classList.toggle('active',i===k);b.setAttribute('aria-pressed',String(i===k))});cache=-1;marker=null;draw()
}
data.files.forEach((f,i)=>{buttons.push(btn(el('versions'),label(f),()=>select(i)));el('compare').add(new Option(label(f),String(i)))});
function segment(track,title,from,to,fn){
 const b=btn(el(track),title,fn||(()=>seek(from)));
 b.style.left=100*from/data.duration+'%';
 b.style.width=100*(to-from)/data.duration+'%';
 b.title=title;return b;
}
data.shots.forEach((s,i)=>{
 const b=segment('strip',s.id,s.start,s.end);
 if(data.studio)b.style.backgroundImage='linear-gradient(transparent,#000a),url("'+asset(data,'shot-'+i+'.jpg')+'")';
 b.title=s.id+' · '+s.note;frames.push(b)
});
function layers(){
 el('subs').replaceChildren();el('marks').replaceChildren();
 for(const c of editBook(data).cues)if(!c.off)segment('subs',c.zh,c.start,c.end);
 for(const m of data.studio?.marks||[])segment('marks',m.tag+' 圈注',m.start,m.end);
 const fx=session.fields['choices:'+options.batch]?.fx,effect=data.studio?.effect;
 const s=data.shots.find(s=>s.id===effect?.shot);
 if(s&&fx&&fx!=='X0'&&data.version===options.version){
  const at=fx==='X2'?effect.at||[0,s.end-s.start]:[0,s.end-s.start];
  segment('marks',fx+' 试选',s.start+at[0],s.start+at[1])
 }
 if(!el('marks').children.length)el('marks').textContent='无额外动效';
}
layers();
for(const [k,values] of Object.entries(data.studio?.tracks||{})){
 if(k==='nat')continue;
 const c=node('canvas',null,el('audio'));c.width=1200;c.height=38;c.title=trackLabels[k];
 const a=c.getContext('2d');a.fillStyle=k==='music'?'#658ba3':'#988152';
 values.forEach((x,i)=>{const h=Math.sqrt(x)*34;a.fillRect(i*1200/values.length,19-h,1,2*h)});
 c.onclick=e=>seek(data.duration*e.offsetX/c.clientWidth);
}
function waveNames(){
 for(const e of root.querySelectorAll('.wave-label'))e.remove();
 const tracks=el('tracks');
 for(const c of [el('wave'),...el('audio').children]){
  const l=node('span',c.title||'前景',tracks,'wave-label');
  l.style.top=(c.getBoundingClientRect().top-tracks.getBoundingClientRect().top)+'px'
 }
}
new ResizeObserver(waveNames).observe(el('tracks'));
let loopStart=null,loopEnd=null;
function range(a,b){
 loopStart=a;loopEnd=b;
 el('range').textContent=a==null?'':a.toFixed(2)+' – '+(b==null?'…':b.toFixed(2))+' s';
 if(a!=null&&b!=null){seek(a);v.play().catch(()=>{})}
}
function repeat(pad){
 const s=data.shots[shotAt(v.currentTime+.00001)];
 range(Math.max(0,s.start-pad),Math.min(data.duration,s.end+pad))
}
el('loop-shot').onclick=()=>repeat(0);el('handles').onclick=()=>repeat(1);
el('in').onclick=()=>range(v.currentTime,null);
el('out').onclick=()=>{if(v.currentTime>(loopStart||0)+.04)range(loopStart||0,v.currentTime)};
el('cancel').onclick=()=>range(null,null);
function sync(force=false){if(o.hidden||!o.readyState)return;if(force||Math.abs(o.currentTime-v.currentTime)>.08)o.currentTime=v.currentTime;o.playbackRate=v.playbackRate;if(v.paused)o.pause();else if(o.paused)o.play().catch(()=>{})}
el('compare').onchange=e=>{let k=e.target.value;o.pause();o.hidden=k==='';el('deck').classList.toggle('two',!o.hidden);if(!o.hidden){o.src=k.startsWith('base')?data.files[+k.slice(4)].compare:data.files[+k].file;o.onloadedmetadata=()=>sync(true)}};
data.files.forEach((f,i)=>{if(f.compare)el('compare').add(new Option(f.tag+' · 去字幕','base'+i))});
el('mute').onclick=()=>{v.muted=!v.muted;control('mute',v.muted?'silent':'mute',v.muted?'打开声音':'静音')};
el('full').onclick=()=>el('deck').requestFullscreen();
const ink=el('ink'),pen=ink.getContext('2d');
let shapes=[],drag=null,inkTime=-1;
function positionInk(){
 if(!v.videoWidth)return;
 const k=Math.min(v.clientWidth/v.videoWidth,v.clientHeight/v.videoHeight);
 ink.width=v.videoWidth;ink.height=v.videoHeight;
 ink.style.width=v.videoWidth*k+'px';ink.style.height=v.videoHeight*k+'px';paint()
}
function paint(){
 pen.clearRect(0,0,ink.width,ink.height);
 pen.strokeStyle=pen.fillStyle='#ffda24';pen.lineWidth=6;pen.shadowColor='#000b';pen.shadowBlur=5;
 pen.lineCap='round';
 for(const m of shapes){
  const {x,y,u,w,type}=m;pen.beginPath();
  if(type==='ellipse')pen.ellipse((x+u)/2,(y+w)/2,Math.abs(x-u)/2,Math.abs(y-w)/2,0,0,Math.PI*2);
  else if(type==='rect')pen.rect(x,y,u-x,w-y);
  else if(type==='arrow'){
   const a=Math.atan2(w-y,u-x);pen.moveTo(x,y);pen.lineTo(u,w);
   for(const dir of [-.5,.5]){pen.moveTo(u,w);pen.lineTo(u-36*Math.cos(a+dir),w-36*Math.sin(a+dir))}
  }else{
   pen.arc(x,y,12,0,Math.PI*2);
   if(type==='label'){pen.font='bold 44px sans-serif';pen.fillText(m.label||el('text').value||'写下意见',Math.min(x+15,ink.width*.6),Math.max(48,y),ink.width*.4)}
  }
  pen.stroke()
 }
}
function clearDrawing(){
 shapes=[];drag=null;marker=null;inkTime=-1;paint();
 el('text').placeholder='点击画面标记位置，或直接写意见'
}
function pos(e){
 const r=ink.getBoundingClientRect();
 return [Math.max(0,Math.min(ink.width-1,Math.round((e.clientX-r.left)*ink.width/r.width))),
         Math.max(0,Math.min(ink.height-1,Math.round((e.clientY-r.top)*ink.height/r.height)))]
}
ink.onpointerdown=e=>{
 if(!v.videoWidth)return;v.pause();ink.setPointerCapture(e.pointerId);
 const [x,y]=pos(e);inkTime=v.currentTime;marker={x,y,time:inkTime};
 drag={x,y,u:x,w:y,type:el('shape').value};shapes.push(drag);paint()
};
ink.onpointermove=e=>{if(drag){[drag.u,drag.w]=pos(e);paint()}};
ink.onpointerup=e=>{
 if(!drag)return;
 [drag.u,drag.w]=pos(e);
 if(Math.hypot(drag.u-drag.x,drag.w-drag.y)<5&&drag.type!=='label')drag.type='point';
 drag=null;paint();el('text').placeholder='已标记画面，请写下修改意见';el('text').focus({preventScroll:true})
};
ink.onpointercancel=()=>{drag=null};
el('text').oninput=paint;el('undo').onclick=()=>{shapes.pop();marker=null;paint()};
function screenshot(){
 if(!shapes.length)return null;
 const c=document.createElement('canvas');c.width=Math.round(540*v.videoWidth/Math.max(v.videoWidth,v.videoHeight));
 c.height=Math.round(540*v.videoHeight/Math.max(v.videoWidth,v.videoHeight));
 const ctx=c.getContext('2d');ctx.drawImage(v,0,0,c.width,c.height);ctx.drawImage(ink,0,0,c.width,c.height);
 try{return c.toDataURL('image/jpeg',.8)}catch{return null}
}
v.onloadedmetadata=positionInk;
new ResizeObserver(positionInk).observe(el('surface'));
v.onpause=()=>{control('play','play','播放');sync(true)};
v.onplay=()=>{clearDrawing();control('play','pause','暂停');sync(true)};v.onseeked=()=>{sync(true);draw()};v.ontimeupdate=()=>sync();
v.onerror=()=>el('notice').textContent='找不到视频，请确认分镜旁边保留了审片文件夹和对应版本的 MP4。';
el('prev').onclick=()=>seek((Math.round(v.currentTime*30)-1)/30);
el('next').onclick=()=>seek((Math.round(v.currentTime*30)+1)/30);
el('play').onclick=()=>v.paused?v.play():v.pause();
el('speed').onchange=e=>v.playbackRate=+e.target.value;
el('wave').onclick=e=>seek(data.duration*e.offsetX/e.currentTarget.clientWidth);
function draw(){
 let t=v.currentTime||0, i=shotAt(t+.00001),s=data.shots[i];el('clock').textContent=t.toFixed(2)+' / '+data.duration.toFixed(2);
 if(cache!==i){cache=i;frames.forEach((b,k)=>b.classList.toggle('active',i===k));el('shot').textContent=s.id;el('section').textContent=s.section;
 el('desc').textContent=s.note;el('info').textContent=s.start.toFixed(2)+' – '+s.end.toFixed(2)+' s · '+s.source.split('/').pop()+(s.inpoint==null?'':' · 入点 '+s.inpoint+' s');
 el('levels').textContent='前景 '+s.fore+' / 音乐 '+s.music+' dBFS · 最强窗口 '+s.peak+' s';el('warn').textContent=s.warnings.join('。')}
 el('cursor').style.left=100*t/data.duration+'%';ctx.clearRect(0,0,1200,64);let x=1200*t/data.duration;data.wave.forEach((a,j)=>{ctx.fillStyle=j<x?'#bd9400':'#a4aaa5';let h=Math.max(1,Math.sqrt(a)*32);ctx.fillRect(j,19-h,1,2*h)});ctx.fillStyle='#191b1b';ctx.fillRect(x,0,2,64)
}
function tick(){if(!v.paused){if(loopEnd!=null&&v.currentTime>=loopEnd-.01)v.currentTime=loopStart;draw();requestAnimationFrame(tick)}}
v.onended=()=>{if(loopEnd!=null){v.currentTime=loopStart;v.play().catch(()=>{})}};v.addEventListener('play',tick);
function recall(n){
 range(null,null);select(n.variant,n.time);
 shapes=structuredClone(n.shapes||[]);inkTime=n.time;paint();
 if(n.range){[loopStart,loopEnd]=n.range;el('range').textContent=n.range.join(' – ')+' s'}
}
function notes(){
 el('notes').replaceChildren();el('issues').replaceChildren();
 el('count').textContent=comments.filter(n=>n.status!=='已确认').length+' 待确认 / '+comments.length+' 条';
 comments.sort((a,b)=>a.time-b.time).forEach((n,i)=>{
  const d=node('div',null,el('notes'),'comment');
  btn(d,n.time.toFixed(2)+' s · '+n.shot+' · '+label(data.files[n.variant]),()=>recall(n));
  btn(d,'删除',()=>{comments.splice(i,1);save()});
  node('div',(n.range?'['+n.range.join(' – ')+' s] ':'')+n.text,d);
  if(n.snapshot?.startsWith('data:image/jpeg;base64,')){
   const img=node('img',null,d);img.src=n.snapshot;img.alt='批注截图';img.onclick=()=>recall(n)
  }
  selectField(d,'处理状态',['待修改','已修改，待复审','已确认'],n.status||'待修改',value=>{n.status=value;save()});
  const pin=segment('issues','●',n.time,n.time+.1,()=>recall(n));pin.title=n.text;
  if(n.status==='已确认')pin.className='resolved'
 });
 if(!comments.length)el('issues').textContent='暂无意见'
}
function save(){
 store.comments=comments;session.save();
 if(!session.boot)try{localStorage.setItem(key,JSON.stringify(comments))}catch{el('notice').textContent='请及时导出意见'}
 notes()
}
el('text').onfocus=()=>v.pause();
el('add').onclick=()=>{
 const text=el('text').value.trim();if(!text)return;
 v.pause();const t=v.currentTime;
 if(Math.abs(inkTime-t)>.04)clearDrawing();
 for(const item of shapes)if(item.type==='label'&&!item.label)item.label=text;
 paint();
 comments.push({time:+t.toFixed(3),frame:Math.min(Math.round(data.duration*30)-1,Math.floor(t*30+.001)),
  point:marker?[marker.x,marker.y]:null,shot:data.shots[shotAt(t+.00001)].id,variant:current,tag:data.files[current].tag,
  text,status:'待修改',shapes,snapshot:screenshot(),range:loopEnd==null?null:[+loopStart.toFixed(3),+loopEnd.toFixed(3)]});
 clearDrawing();el('text').value='';save()
};
el('text').onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey))el('add').click()};
el('export').onclick=()=>{let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify({project:data.project,version:data.version,stamp:data.stamp,comments},null,2)],{type:'application/json'}));a.download='看片意见_'+data.version+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)};
document.addEventListener('keydown',e=>{
 if(e.code==='Escape'&&document.body.classList.contains('focus-review')&&!host.hidden)el('focus').click();
 if(host.hidden||document.getElementById('p-review').hidden||e.composedPath()[0].matches('textarea,select,button,input'))return;
 if(e.code==='BracketLeft'||e.code==='BracketRight'){
  const i=shotAt(v.currentTime+.0001)+(e.code==='BracketLeft'?-1:1);
  if(data.shots[i])seek(data.shots[i].start)
 }
 if(['Space','ArrowLeft','ArrowRight'].includes(e.code)){e.preventDefault();el(({Space:'play',ArrowLeft:'prev',ArrowRight:'next'})[e.code]).click()}
});
el('story').onclick=()=>showShot(data.shots[shotAt(v.currentTime+.00001)].id);
el('import').onclick=()=>el('open').click();
el('open').onchange=async e=>{
 const file=e.target.files[0]; if(!file)return;
 try{
  const doc=JSON.parse(await file.text());
  if(doc.project!==data.project||doc.version!==data.version||doc.stamp!==data.stamp||
    !Array.isArray(doc.comments)||doc.comments.some(n=>!Number.isFinite(n.time)||n.time<0||n.time>data.duration||
     !Number.isInteger(n.variant)||!data.files[n.variant]||typeof n.text!=='string'||(n.snapshot!=null&&typeof n.snapshot!=='string')||
     (n.shapes&&(!Array.isArray(n.shapes)||n.shapes.some(m=>![m.x,m.y,m.u,m.w].every(Number.isFinite))))||
     (n.range&&(!Array.isArray(n.range)||n.range.length!==2||!n.range.every(Number.isFinite)||n.range[1]<=n.range[0]))||(n.point&&!Array.isArray(n.point))))throw Error();
  const seen=new Set(comments.map(n=>JSON.stringify(n)));
  for(const n of doc.comments)if(!seen.has(JSON.stringify(n))){comments.push(n);seen.add(JSON.stringify(n))}
  el('notice').textContent='已合并同版本意见，共 '+comments.length+' 条。';save();
 }catch{el('notice').textContent='无法导入，请核对项目、版本和意见文件。'}
 el('open').value='';
};
all.forEach((r,i)=>el('revision').add(new Option(r.version,i)));
el('revision').value=index;
el('revision').onchange=e=>{const next=+e.target.value;e.target.value=index;openReview(next)};
select(0);notes();
return {
 pause(){v.pause();o.pause()},
 at(t,i){range(null,null);select(i??current,t)},
 refresh(){layers();positionInk();el('focus').textContent=document.body.classList.contains('focus-review')?'退出专注':'专注审片'},
 jump(id){const s=data.shots.find(s=>s.id===id);if(s){seek(s.start);return true}return false}
};
}
