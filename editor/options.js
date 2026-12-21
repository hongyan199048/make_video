function createPicker(host, data){
 const labels={sub:'字幕样式',fx:'画面特效',music:'BGM 试听',opening:'开头试剪'};
 const storageKey='make-video:options:'+data.project+':'+data.batch;
 const groups=data.groups, drafts={}, last={}, tabs={};
 let kind='sub',active,orientation='h',shown=false,saved=true,muted=false;
 const items=k=>groups[k]?.items||[];
 const find=(k,id)=>items(k).find(row=>row.id===id);
 try{
  const old=session.fields['choices:'+data.batch]||JSON.parse(localStorage.getItem(storageKey)||'{}');
  for(const k of Object.keys(labels))if(find(k,old[k]))drafts[k]=old[k];
 }catch{saved=false}
 const top=node('div',null,host,'pick-top flex');
 const menu=node('div',null,top,'group');
 for(const [k,title] of Object.entries(labels)){
  const b=node('button',title,menu);b.prepend(icon(k));tabs[k]=b;
  b.onclick=()=>{if(kind!==k){kind=k;switchGroup()}};
 }
 const count=node('small',null,top);
 const download=node('button','导出选择',top);download.prepend(icon('export'));
 const empty=node('div',null,host,'doc');
 const layout=node('div',null,host,'pick-layout');
 const stage=node('div',null,layout,'card pick-stage');
 const bar=node('div',null,stage,'flex pick-bar');
 const title=node('strong',null,bar);
 const format=node('div',null,bar,'group');
 const wide=node('button','横版',format), tall=node('button','竖版',format);
 wide.prepend(icon('wide',15));tall.prepend(icon('tall',15));
 const screen=node('div',null,stage,'pick-screen');
 const video=node('video',null,screen);
 video.playsInline=true;video.loop=true;video.preload='auto';
 const controls=node('div',null,stage,'pick-controls flex');
 const play=node('button',null,controls);
 const progress=node('input',null,controls);progress.type='range';progress.min=0;progress.step=0.01;
 progress.setAttribute('aria-label','试选播放进度');
 const clock=node('span',null,controls);
 const sound=node('button',null,controls),full=node('button',null,controls);
 function symbol(button,key,hint){
  button.replaceChildren(icon(key));button.title=hint;button.setAttribute('aria-label',hint);
 }
 symbol(full,'full','全屏');
 function updatePlay(){symbol(play,video.paused?'play':'pause',video.paused?'播放':'暂停')}
 function updateTime(){
  progress.max=video.duration||1;progress.value=video.currentTime;
  clock.textContent=video.currentTime.toFixed(1)+' / '+(video.duration||0).toFixed(1)+'s';
 }
 function updateMute(){
  video.muted=!['opening','music'].includes(kind)||muted;
  sound.hidden=!['music','opening'].includes(kind);symbol(sound,video.muted?'silent':'mute',video.muted?'开启声音':'静音');
 }
 const start=()=>video.play().catch(()=>updatePlay());
 play.onclick=video.onclick=()=>video.paused?start():video.pause();
 sound.onclick=()=>{muted=!muted;updateMute()};
 full.onclick=()=>{if(video.requestFullscreen)video.requestFullscreen();else video.webkitEnterFullscreen?.()};
 progress.oninput=()=>{video.currentTime=+progress.value};
 video.onplay=()=>{document.querySelectorAll('#p-sb video').forEach(m=>{if(m!==video)m.pause()});updatePlay()};video.onpause=updatePlay;video.ontimeupdate=updateTime;
 const foot=node('div',null,stage,'pick-foot flex');
 const context=node('small',null,foot);
 const choose=node('button',null,foot);
 const list=node('div',null,layout,'pick-list');
 const summary=node('div',null,host,'pick-summary card');
 const chips=node('div',null,summary,'flex');
 const message=node('small',null,summary);message.setAttribute('role','status');
 function mark(b,on){
  b.classList.toggle('on',on);b.setAttribute('aria-pressed',String(on));
 }
 function sync(){
  const total=Object.keys(drafts).length;
  count.textContent='已选 '+total+' / '+Object.keys(labels).length;download.disabled=!total;
  chips.replaceChildren();
  for(const [k,title] of Object.entries(labels)){
   const choice=find(k,drafts[k]);
   const b=node('button',title+' · '+(choice?choice.id+' '+choice.name:'待选'),chips,'jump');
   if(choice)b.prepend('✓ ');
   b.onclick=()=>{kind=k;switchGroup(choice)};
  }
  message.textContent=session.boot?'选择将自动保存到本期草稿，成片保持原样。':(saved?'选择保存在本机浏览器。':'浏览器未保存，请及时导出。')+'导出后把文件发给 Claude，成片保持原样。';
  if(!active)return;
  for(const b of list.querySelectorAll('button')){
   mark(b,b.dataset.id===active.id);
   const selected=drafts[kind]===b.dataset.id;
   const badge=b.querySelector('.pick-flag');
   badge.textContent=selected?'✓ 已选':data.current[kind]===b.dataset.id?'本期使用':'';
   badge.classList.toggle('chosen',selected);
  }
  const selected=active.id===drafts[kind];
  choose.textContent=selected?'撤销选择':'选用 '+active.id;
  choose.classList.toggle('primary',!selected);
 }
 choose.onclick=()=>{
  if(drafts[kind]===active.id)delete drafts[kind];else drafts[kind]=active.id;
  session.fields['choices:'+data.batch]=drafts;session.save();
  if(!session.boot)try{localStorage.setItem(storageKey,JSON.stringify(drafts));saved=true}catch{saved=false}
  sync();
 };
 download.onclick=()=>{
  const choices={};
  for(const [k,id] of Object.entries(drafts)){
   const row=find(k,id);
   choices[k]={id,name:row.name,source:groups[k].label,track:row.file,credit:groups[k].credit};
  }
  const payload={project:data.project,version:data.version,batch:data.batch,choices};
  const url=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}));
  const a=document.createElement('a');a.href=url;a.download=data.project+'-剪辑选择.json';a.click();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
 };
 function preview(row,resume,from=0){
  active=row;last[kind]=row;
  const dir=row[orientation]?orientation:row.h?'h':'v';
  title.textContent=row.id+' · '+row.name;video.setAttribute('aria-label',title.textContent);
  format.hidden=!(row.h&&row.v);mark(wide,dir==='h');mark(tall,dir==='v');
  screen.classList.toggle('portrait',dir==='v');
  video.pause();
  video.onloadedmetadata=()=>{video.currentTime=from%video.duration;updateTime()};
  video.onerror=()=>{message.textContent='样片无法播放，请检查试选文件。'};
  video.src=row[dir];updateMute();updatePlay();sync();
  if(resume&&shown)start();
 }
 function resize(dir){
  if(dir===orientation)return;
  orientation=dir;preview(active,!video.paused,video.currentTime);
 }
 wide.onclick=()=>resize('h');tall.onclick=()=>resize('v');
 function switchGroup(selected){
  video.pause();active=null;
  for(const [k,b] of Object.entries(tabs))mark(b,kind===k);
  const rows=items(kind);
  empty.hidden=!!rows.length;layout.hidden=!rows.length;
  if(!rows.length){
   empty.textContent={sub:'粗剪完成后，在这里比较本期双语字幕。',fx:'选好要强调的镜头后，在这里比较原画和特效。',opening:'选好本期镜头后生成不同开头，试剪配置在试选.json。',music:'准备好有来源记录的配乐后，在这里带画面试听。'}[kind];
   sync();return;
  }
  context.textContent=groups[kind].label||labels[kind];
  list.replaceChildren();
  const head=node('div',null,list,'pick-list-head flex');
  node('h2',labels[kind],head);node('small',kind==='music'?'点击试听 · 同步切换':'点击预览 · 同步切换',head);
  for(const row of rows){
   const b=node('button',null,list,'pick-row');b.dataset.id=row.id;
   if(row.poster){
    const img=node('img',null,b);img.alt='';img.src=row.poster;
   }else{
    const sym=node('span',null,b,'pick-track');sym.append(icon(kind,22));
   }
   const txt=node('span',null,b,'pick-desc');
   node('strong',row.id+' · '+row.name,txt);node('small',row.note||'',txt);
   node('span',null,b,'pick-flag');
   b.onclick=()=>preview(row,['music','opening'].includes(kind)||!video.paused,video.currentTime);
  }
  if(groups[kind].credit)node('small',groups[kind].credit,list,'pick-credit');
  preview(selected||last[kind]||find(kind,drafts[kind])||find(kind,data.current[kind])||rows[0],!['music','opening'].includes(kind));
 }
 return {show(k){kind=k;switchGroup()},visible(on){
  if(shown===on)return;
  shown=on;
  if(!on)video.pause();else switchGroup();
 }};
}
