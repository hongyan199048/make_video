const colorPresets={'原始':[0,0,0,0],'自然':[3,4,5,1],'冷调工业风':[-1,13,-12,-16],'暖调':[4,3,8,17],'电影感':[-3,18,-15,5]};
const gradeKeys=['brightness','contrast','saturation','warmth'];
const trackLabels={nat:'原声',music:'配乐',voice:'口播',sfx:'音效'};
function editBook(v){
 const f=reviewBook(v);
 f.mix??={};f.grade??={brightness:0,contrast:0,saturation:0,warmth:0};
 f.cues??=structuredClone(v.studio?.cues||v.shots.filter(s=>s.sub||s.sub_en).map(s=>({
   start:+(s.start+.15).toFixed(3),end:+(s.end-.15).toFixed(3),zh:s.sub,en:s.sub_en,shot:s.id,h:1030,v:1550})));
 return f;
}
function styleOf(v){
 return (v.version===options.version&&session.fields['choices:'+options.batch]?.sub)||v.studio?.style||'H';
}
function setVideo(video,src,time){
 video.pause();
 video.onloadedmetadata=()=>{video.currentTime=Math.min(time||0,video.duration-.02)};
 video.src=src;
}
function renderTools(parent,v,dir,display){
 const row=node('div',null,parent,'flex preview-bar'),status=node('small','',row);
 const b=button(row,'生成预览',async()=>{
  b.disabled=true;status.textContent='准备预览…';
  try{
   const edits=editBook(v);
   const resp=await session.post('preview',{version:v.version,stamp:v.stamp,tag:dir(),style:styleOf(v),
    grade:edits.grade,mix:edits.mix,cues:edits.cues});
   if(!resp.ok)throw Error('预览忙或请求失败，请稍后重试');
   watch(await resp.json());
  }catch(e){status.textContent=e.message;b.disabled=false}
 },'primary');
 function watch(job){
  b.disabled=job.status==='running';
  if(job.status==='running'){
   status.textContent='正在合成 '+job.percent+'%';
   setTimeout(()=>fetch('preview').then(r=>r.json()).then(watch).catch(()=>{status.textContent='服务离线';b.disabled=false}),800);
  }else if(job.status==='ready'){
   status.replaceChildren();
   button(status,'播放合成预览',()=>display(job.file+'?job='+job.id),'jump');
  }else if(job.status==='error')status.textContent=job.error;
 }
 if(!session.boot||!v.studio){b.disabled=true;status.textContent=!session.boot?'生成预览需打开本机服务':'先生成本期工作台分轨';return}
 fetch('preview').then(r=>r.json()).then(job=>{if(job.version===v.version)watch(job)}).catch(()=>{});
 node('small','合成当前画幅的双语字幕、调色和分轨。开头、特效及替换曲目单独试选。',parent);
}
function creative(){
 if($('creative-tabs'))return;
 const host=$('p-sb'),v=reviews[0],original=[...host.children];
 const nav=node('div',null,host,'flex module-nav');nav.id='creative-tabs';host.prepend(nav);
 const trial=node('div',null,host,'creative-tools');trial.hidden=true;
 const b1=button(nav,'样式与开头',()=>show(false),'primary');
 const b2=button(nav,'调色与混音',()=>show(true));
 let made=false;
 function show(tools){
  if(tools!==trial.hidden)return;
  host.querySelectorAll('video').forEach(m=>m.pause());
  for(const el of original)el.classList.toggle('conceal',tools);
  trial.hidden=!tools;b1.classList.toggle('primary',!tools);b2.classList.toggle('primary',tools);
  if(tools&&!made){made=true;if(v?.studio)gradePanel(trial,v);else node('div','生成审片底片和分轨后可调色、混音。',trial,'doc')}
 }
}
function gradePanel(host,v){
 const d=editBook(v),grid=node('div',null,host,'edit-grid');
 const stage=box(grid,''),controls=box(grid,'调色');
 const header=node('div',null,stage,'row-box');
 const mode=node('strong',v.version+' · 实时试听',header);
 const filters=node('div',null,stage);
 filters.innerHTML='<svg width="0" height="0" style="position:absolute"><filter id="grade-tint" color-interpolation-filters="sRGB"><feComponentTransfer><feFuncR type="linear"/><feFuncB type="linear"/></feComponentTransfer></filter></svg>';
 const [red,blue]=filters.querySelector('feComponentTransfer').children;
 const video=node('video',null,stage,'sample');video.controls=true;video.playsInline=true;
 let dir='h',rendered=false,solo='',ctx;
 const tracks={};
 const base=()=>v.files.find(f=>f.tag===(dir==='h'?'横版':'竖版'))?.compare;
 function reset(){
  rendered=false;mode.textContent=v.version+' · 实时试听';setVideo(video,base(),video.currentTime);
  video.muted=!!Object.keys(tracks).length;style();
 }
 selectField(header,'画幅',['横版','竖版'],'横版',x=>{dir=x==='横版'?'h':'v';reset()});
 button(header,'回到底片',reset,'jump');
 const choices=node('div',null,controls,'flex presets'),sliders={};
 for(const [label,arr] of Object.entries(colorPresets))button(choices,label,()=>{
  gradeKeys.forEach((k,i)=>{d.grade[k]=arr[i];sliders[k].value=arr[i]});style();session.save()
 },'jump');
 function style(){
  if(rendered){reset();return}
  const g=d.grade;
  red.setAttribute('intercept',g.warmth/300);blue.setAttribute('intercept',-g.warmth/300);
  video.style.filter='brightness('+(1+g.brightness/100)+') contrast('+(1+g.contrast/100)+') saturate('+(1+g.saturation/100)+') url(#grade-tint)';
  for(const x of choices.children)x.classList.toggle('primary',gradeKeys.every((k,i)=>colorPresets[x.textContent][i]===g[k]));
  for(const [k,input] of Object.entries(sliders))input.nextSibling.textContent=d.grade[k];
 }
 function slider(label,min,max,value,fn){
  const r=node('label',null,controls,'slider');node('span',label,r);const x=node('input',null,r);
  x.type='range';x.min=min;x.max=max;x.value=value;
  const num=node('output',value,r);x.oninput=()=>{num.textContent=x.value;fn(+x.value);session.save()};return x;
 }
 gradeKeys.forEach((k,i)=>sliders[k]=slider(['亮度','对比度','饱和度','冷暖'][i],-30,30,d.grade[k],n=>{d.grade[k]=n;style()}));
 node('h2','分轨混音 · dB',controls);
 let silent=false;
 const mute=button(controls,'静音试听',()=>{silent=!silent;mute.textContent=silent?'恢复声音':'静音试听';gains()},'jump');
 const info=node('small','仅显示本期已有音轨。实时调色和响度为近似效果，以合成预览为准。',controls);
 function gains(){
  for(const [key,t] of Object.entries(tracks)){
   const level=silent||solo&&solo!==key?0:Math.pow(10,(d.mix[key]||0)/20);
   if(t.gain)t.gain.gain.value=level;else t.audio.volume=Math.min(1,level);
   t.b.classList.toggle('primary',solo===key);
  }
 }
 for(const key of Object.keys(v.studio.tracks)){
  const audio=new Audio(asset(v,key+'.wav'));audio.preload='auto';
  const x=slider(trackLabels[key],-60,session.boot?12:0,d.mix[key]||0,n=>{d.mix[key]=n;if(rendered)reset();gains()});
  const b=button(x.parentNode,'独听',e=>{e.preventDefault();solo=solo===key?'':key;gains()},'jump');
  tracks[key]={audio,b};audio.onerror=()=>info.textContent='分轨缺失，请检查工作台目录。';
 }
 function sync(play){
  for(const {audio} of Object.values(tracks)){
   if(rendered||!play){audio.pause();continue}
   if(Math.abs(audio.currentTime-video.currentTime)>.075)audio.currentTime=video.currentTime;
   audio.playbackRate=video.playbackRate;
   if(audio.paused)audio.play().catch(()=>{});
  }
 }
 video.onplaying=()=>{
  host.parentNode.querySelectorAll('video').forEach(m=>{if(m!==video)m.pause()});
  if(session.boot&&!ctx){
   ctx=new AudioContext();
   for(const t of Object.values(tracks)){
    t.gain=ctx.createGain();ctx.createMediaElementSource(t.audio).connect(t.gain).connect(ctx.destination);
   }
  }
  ctx?.resume();gains();sync(true)
 };
 video.ontimeupdate=video.onseeked=()=>sync(!video.paused&&!video.seeking&&video.readyState>=3);
 video.onpause=video.onwaiting=video.onseeking=()=>sync(false);
 video.onvolumechange=()=>{if(!rendered&&Object.keys(tracks).length&&!video.muted)video.muted=true};
 renderTools(stage,v,()=>dir,src=>{
  rendered=true;mode.textContent='合成预览 · 上次生成';video.style.filter='';video.muted=false;setVideo(video,src,0);video.play().catch(()=>{})
 });
 reset();gains();
}
function checkText(c){
 if(c.off)return [];
 const list=[];
 if(!c.zh.trim()||!c.en.trim())list.push('中英字幕未配齐');
 if(c.end-c.start<.05)list.push('起止时间无效');
 if(c.zh.length/Math.max(.1,c.end-c.start)>8||c.en.length/Math.max(.1,c.end-c.start)>23)list.push('文字密度高');
 for(const term of ['SIM','PCB','TF','4G','USB']){
  const re=new RegExp('\\b'+term+'\\b','i');
  if(re.test(c.zh)!==re.test(c.en))list.push(term+' 两种语言不一致')
 }
 if(c.h>1040||c.v>1570||c.h<280||c.v<400)list.push('字幕接近画面边缘');
 const nums=s=>(s.match(/\d+(?:\.\d+)?/g)||[]).join(',');
 if(nums(c.zh)&&nums(c.en)&&nums(c.zh)!==nums(c.en))list.push('数字不一致');
 return list;
}
function captions(){
 const host=$('p-caption');host.replaceChildren();
 const v=reviews[revision];
 if(!v){node('div','生成审片版本后可校对双语字幕。',host,'doc');return}
 const d=editBook(v),grid=node('div',null,host,'edit-grid');
 const stage=box(grid,''),list=box(grid,'字幕校对 · '+v.version);
 let dir='h',rendered=false;
 const bar=node('div',null,stage,'flex');
 const screen=node('div',null,stage,'sub-screen'),film=node('video',null,screen);
 film.controls=true;film.playsInline=true;
 const safe=node('div',null,screen,'safe-guide');node('span','平台控件预留区 · 示意',safe);
 const overlay=node('div',null,screen,'draft-sub');const zh=node('strong',null,overlay),en=node('span',null,overlay);
 function load(){
  rendered=false;screen.classList.toggle('vertical',dir==='v');
  const file=v.files.find(x=>x.tag===(dir==='h'?'横版':'竖版'));
  if(file?.compare)setVideo(film,file.compare,film.currentTime);
  else{rendered=true;setVideo(film,file?.file||v.files[0].file,film.currentTime)}
 }
 selectField(bar,'校对画幅',['横版','竖版'],'横版',x=>{dir=x==='横版'?'h':'v';load()});
 button(bar,'安全区',()=>safe.hidden=!safe.hidden,'jump');
 button(bar,'草稿底片',load,'jump');
 node('small','字幕位置按底边像素计算。底片上即时预览文字和位置，样式以合成预览为准。',stage);
 renderTools(stage,v,()=>dir,src=>{rendered=true;overlay.hidden=true;setVideo(film,src,film.currentTime);film.play().catch(()=>{})});
 if(session.boot){
  const spelling=node('div',null,stage,'spell');
  button(spelling,'检查英文拼写',async()=>{
   result.textContent='检查中…';
   try{
    const response=await session.post('spell',{text:d.cues.filter(c=>!c.off).map(c=>c.en).join(' ')});
    const {words}=await response.json();result.replaceChildren();
    if(!words){result.textContent='本机词典未安装，使用浏览器拼写提示';return}
    if(!words.length){result.textContent='词典未提示异常，专有名词仍需核对。';return}
    node('small','以下词不在本地词典中，点击定位。',result);
    for(const w of words){
     const c=d.cues.find(c=>!c.off&&c.en.includes(w));if(!c)continue;
     button(result,w,()=>{const row=entries.find(x=>x[0]===c);row[1].scrollIntoView({block:'center'});row[1].querySelector('[lang=en-US]').focus()},'jump');
    }
   }catch{result.textContent='请检查本机词典或服务状态。'}
  },'jump');
  const result=node('div',null,spelling,'flex');
 }
 const entries=[];
 function update(){
  const time=film.currentTime;
  const active=d.cues.find(c=>!c.off&&c.start<=time&&time<c.end);
  overlay.hidden=rendered||!active;
  if(active){
   zh.textContent=active.zh;en.textContent=active.en;
   overlay.style.bottom=(100-100*active[dir]/(dir==='v'?1920:1080))+'%';
  }
  for(const [c,entry] of entries)entry.classList.toggle('live',c===active);
 }
 film.ontimeupdate=film.onseeked=update;
 for(const s of v.shots){
  let cues=d.cues.filter(c=>c.shot===s.id);
  if(!cues.length){
   const c={shot:s.id,start:s.start+.15,end:s.end-.15,zh:'',en:'',h:1030,v:1550,off:true};
   d.cues.push(c);cues=[c];
  }
  for(const c of cues){
   const entry=node('div',null,list,'cue');entries.push([c,entry]);
   const head=node('div',null,entry,'flex');
   const seek=()=>{film.pause();film.currentTime=Math.max(0,+c.start+.06);update()};
   button(head,s.id+'  ▶',seek,'jump');
   const l=node('label',null,head),off=node('input',null,l);off.type='checkbox';off.checked=!!c.off;l.append(' 隐藏此条');
   const note=node('small',null,head);
   const fields=node('div',null,entry,'cue-fields');
   function validate(){
    const warnings=checkText(c);
    if(!c.off&&(c.start<0||c.end>v.duration||d.cues.some(a=>a!==c&&!a.off&&a.start<c.end&&a.end>c.start)))warnings.push('超时或重叠');
    note.textContent=warnings.join(' · ');note.className='studio-warn';
    fields.hidden=c.off;
   }
   function change(){session.save();validate();update()}
   off.onchange=()=>{c.off=off.checked;change()};
   for(const k of ['zh','en']){
    const x=field(fields,k==='zh'?'中文':'English','textarea',c[k],t=>{c[k]=t;change()});
    x.lang=k==='zh'?'zh-CN':'en-US';x.spellcheck=true;x.rows=2;
    x.onfocus=()=>{if(rendered)load();seek()};
   }
   const times=node('div',null,fields,'cue-time');
   for(const [id,label] of Object.entries({start:'开始秒',end:'结束秒',h:'横版 Y',v:'竖版 Y'})){
    const x=field(times,label,'number',+c[id].toFixed(3),n=>{c[id]=+n;change()});
    x.step=['h','v'].includes(id)?1:.01;x.min=0;x.max=id==='h'?1080:id==='v'?1920:v.duration;
   }
   validate();
  }
 }
 d.cues.sort((a,b)=>a.start-b.start);load();update();
}
function qualityRows(v){
 const result=[];
 for(const s of v.shots)for(const w of s.warnings){
  result.push({text:w,time:w.includes('音乐')?s.peak:s.start,tag:w.includes('裁切')?'竖版':'横版'});
 }
 const hints=v.studio?.qc||[],qr=hints.filter(x=>x.text.includes('二维码'));
 result.push(...hints.filter(x=>!x.text.includes('二维码')),...v.studio?.visual?.issues||[]);
 if(qr.length)result.push({time:qr[0].time,text:'二维码形状候选 · '+qr.length+' 个抽样点（含纹理误报）',tag:qr[0].tag,qr});
 for(const c of editBook(v).cues)for(const issue of checkText(c))result.push({text:'字幕草稿 · '+issue,time:c.start});
 for(const text of ['逐镜复核设备编号、私人信息和禁用原声','检查手部动作、字幕遮挡与竖屏安全区','逐句核对中英文语义、技术名词与拼写'])
  result.push({text,manual:true,time:0});
 return result.map(item=>({...item,id:[item.tag,item.time,item.text].join('|')}));
}
function quality(){
 const host=$('p-check');host.replaceChildren();const v=reviews[revision];
 if(!v){node('div','生成审片后会在这里汇总质检项。',host,'doc');return}
 const data=reviewBook(v),states=data.checks??={},items=qualityRows(v);
 const main=box(host,'质检中心 · '+v.version);
 node('p','自动提示供人工复核。'+(v.studio?'逐帧缩小检测黑帧、闪烁和清晰度，每半秒检查疑似二维码，检测首条成片的静音和突变。':'本版只有镜头表检查。')+' 不自动判定隐私或翻译是否合格。',main,'src');
 if(v.studio?.visual)node('p',v.studio.visual.note,main,'src');
 const bar=node('div',null,main,'flex');
 const filters=['全部','待复核','确认正常','需要修改','忽略'];
 const status=selectField(bar,'检查结果',filters,'全部',show);
 const count=node('small',null,bar);
 const list=node('div',null,main);
 function show(){
  let n=0;list.replaceChildren();
  for(const item of items){
   const value=states[item.id]||'待复核';
   if(status.value!=='全部'&&value!==status.value)continue;
   n++;
   const shot=v.shots.find(s=>item.time<s.end)||v.shots.at(-1);
   const r=rowBox(list,item.text,item.manual?'全片 · 人工复核':shot.id+' · '+(item.tag||'字幕')+' · '+item.time.toFixed(2)+' s');
   if(item.qr){
    const details=node('details',null,r.firstChild);node('summary','逐帧核对',details);
    const links=node('div',null,details,'flex');
    for(const hit of item.qr)button(links,hit.tag+' '+hit.time+'s',()=>pickReview(revision,null,hit.time,v.files.findIndex(f=>f.tag===hit.tag)),'jump');
   }
   const controls=node('div',null,r,'flex');
   selectField(controls,'复核状态',filters.slice(1),value,x=>{states[item.id]=x;session.save();show()});
   button(controls,'定位',()=>pickReview(revision,shot.id,item.time,Math.max(0,v.files.findIndex(f=>f.tag===item.tag))),'jump');
  }
  count.textContent=n+' / '+items.length+' 项';
 }
 show();
 if(v.reports.length){
  const details=box(host,'渲染报告');for(const text of v.reports)node('p',text,details);
 }
}
