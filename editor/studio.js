// The server writes only draft state. Existing file:// records stay available offline.
function studioSession(project){
 const boot=JSON.parse($('session')?.textContent||'null'),key='make-video:studio:'+project;
 const label=$('sync-state');
 let doc=boot||{fields:{}},dirty=false,writing=false,timer;
 try{if(!boot)doc.fields=JSON.parse(localStorage.getItem(key)||'{}')}catch{}
 const fields=doc.fields;
 label.textContent=boot?'本机服务':'离线模式';
 function post(url,data){
  return fetch(url,{method:'POST',headers:{'Content-Type':'application/json','X-Make-Video':boot.token},body:JSON.stringify(data)});
 }
 async function flush(){
  if(!boot||writing||!dirty)return;
  writing=true;dirty=false;
  let ok=false;
  try{
   const res=await post('save',{rev:doc.rev,fields});
   if(!res.ok)throw Error(res.status===409?'其他页面已修改，请导出备份后刷新':'保存失败，点击重试');
   doc.rev=(await res.json()).rev;ok=true;label.textContent='已存到项目';
  }catch(e){dirty=true;label.textContent=e.message;label.classList.add('studio-warn')}
  finally{writing=false;if(ok&&dirty)flush()}
 }
 function save(){
  label.classList.remove('studio-warn');
  if(!boot){
   try{localStorage.setItem(key,JSON.stringify(fields));label.textContent='已存浏览器'}
   catch{label.textContent='存储已满，请导出';label.classList.add('studio-warn')}
   return;
  }
  dirty=true;label.textContent='保存中…';clearTimeout(timer);timer=setTimeout(flush,180);
 }
 label.onclick=flush;
 window.addEventListener('beforeunload',e=>{if(dirty||writing){flush();e.preventDefault();e.returnValue=''}});
 document.addEventListener('visibilitychange',()=>{if(document.hidden)flush()});
 return {boot,post,fields,save,flush};
}
function button(parent,text,fn,cls=''){
 const b=node('button',text,parent,cls);b.onclick=fn;return b;
}
function field(parent,title,type,value,oninput){
 const l=node('label',null,parent,'field');node('span',title,l);
 const x=node(type==='textarea'?'textarea':'input',null,l);
 if(x.tagName==='INPUT')x.type=type;
 x.value=value??'';x.oninput=()=>oninput(x.value);return x;
}
function selectField(parent,title,values,current,fn){
 const s=node('select',null,parent);s.setAttribute('aria-label',title);
 values.forEach(v=>s.add(new Option(v,v)));s.value=current;s.onchange=()=>fn(s.value);return s;
}
function rowBox(host,title,sub){
 const d=node('div',null,host,'row-box');const txt=node('div',null,d);
 node('strong',title,txt);if(sub)node('small',sub,txt);return d;
}
function box(parent,title){
 const c=node('section',null,parent,'card module');if(title)node('h2',title,c);return c;
}
function downloadJson(data,name){
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
 a.download=name+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
}
function book(k,initial={}){return session.fields[k]??=initial}
function reviewKey(v){return v.version+'@'+v.stamp}
function reviewBook(v){return book(reviewKey(v))}
function asset(v,name){return '工作台/'+encodeURIComponent(v.version)+'/'+name}
function pickReview(i,shot,t,variant){
 offsets.delete('review');revision=i;go('review',shot);
 if(t!=null)panels.get(i).at(t,variant);
}
function copyButton(parent,title,get){
 const b=button(parent,title,async()=>{
  try{await navigator.clipboard.writeText(get());b.textContent='已复制'}
  catch{b.textContent='请手动复制'}
  setTimeout(()=>b.textContent=title,1600);
 },'jump');return b;
}
function projectList(){
 if(!session.boot){
  location.href='http://127.0.0.1:8765/p/'+encodeURIComponent(studio.name)+'/';return;
 }
 const d=node('dialog',null,document.body,'projects');d.onclose=()=>d.remove();
 const head=node('div',null,d,'row-box');node('h2','全部项目 · '+session.boot.projects.length,head);
 button(head,'关闭',()=>d.close(),'jump');
 const filter=node('input',null,d);filter.type='search';filter.placeholder='输入项目名或标题';filter.setAttribute('aria-label','搜索项目');
 const list=node('div',null,d);
 for(const p of session.boot.projects){
  const a=node('a',null,list,'row-box');a.href='/p/'+encodeURIComponent(p.name)+'/';
  const text=node('div',null,a);node('strong',p.title,text);node('small',p.name,text);
  node('small',p.name===studio.name?'当前项目':p.ready?'打开工作台':p.done.length?'已完成 '+p.done.length+' 个阶段':'筹备资料',a);
 }
 filter.oninput=()=>{for(const a of list.children)a.hidden=!a.textContent.toLowerCase().includes(filter.value.toLowerCase())};
 d.showModal();filter.focus();
}
function home(){
 const host=$('p-home');host.replaceChildren();
 const v=reviews[0],done=studio.done,labels=['策划','素材','口播','成片','发布','复盘'];
 const grid=node('div',null,host,'dash');
 const hero=node('div',null,grid,'card hero');
 const still=node('div',null,hero,'hero-image');
 const imgSrc=rows[0]?.querySelector('.frame img')?.src||document.querySelector('.covers img')?.src;
 if(imgSrc){const im=node('img',null,still);im.src=imgSrc;im.alt='本期画面'}
 else still.append(icon('film',46));
 if(v){const b=button(still,'打开审片',()=>go('review'),'hero-play');b.prepend(icon('play'))}
 const intro=node('div',null,hero,'intro');
 const title=node('div',null,intro,'flex');
 node('span',v?v.version+' · '+(v.preview?'粗剪':'审片候选'):'项目资料',title,'tag');
 node('small',v?v.shots.length+' 镜  /  '+v.duration.toFixed(1)+' 秒  /  '+v.files.length+' 条影片':studio.name,title);
 node('h2',studio.title,intro);
 const steps=node('div',null,intro,'steps');
 const next=labels.findIndex((_,i)=>!done.includes(i+1));
 labels.forEach((label,i)=>{
  const b=button(steps,label,()=>go(['zh','media','sh','review','release','stats'][i]),done.includes(i+1)?'done':i===next?'now':'');
  b.prepend(node('i',done.includes(i+1)?'✓':i+1,b));
 });
 node('small',done.length?'进度取自节目规划。新候选片单独审阅。':'尚无阶段确认记录',intro);
 const tasks=box(grid,'待处理');
 const pending=reviews.flatMap(r=>(reviewBook(r).comments||[]).filter(c=>c.status!=='已确认').map(c=>({c,r})));
 const q=v?qualityRows(v).filter(x=>!['确认正常','忽略'].includes(reviewBook(v).checks?.[x.id])).length:0;
 const todo=(title,desc,action)=>{const r=rowBox(tasks,title,desc);button(r,'查看',action,'jump')};
 if(v){
  todo('看片意见 · '+pending.length+' 条未确认',pending[0]?.c.text||'点画面标记，或在时间轴上选区间',()=>{
   if(!pending.length)return go('review');
   const {r,c}=pending[0];pickReview(reviews.indexOf(r),c.shot,c.time,c.variant)
  });
  todo('质检 · '+q+' 项待处理','按画幅和时间点逐项检查',()=>go('check'));
 }else todo('完善本期内容','查看文案与拍摄计划',()=>go('zh'));
 const uploaded=studio.releases.filter(p=>releaseInfo(p).status==='已发布').length;
 todo('发布记录 · '+uploaded+' / '+studio.releases.length,'核对视频、封面、署名及链接',()=>go('release'));
 if(uploaded)todo('跟踪发布表现','记录 48 小时和 7 天数据',()=>go('stats'));
 const settings=box(grid,'制作方案');
 const opts=session.fields['choices:'+options.batch]||{};
 for(const [k,t] of Object.entries({sub:'字幕',fx:'特效',music:'配乐',opening:'开头'})){
  const row=options.groups[k]?.items.find(x=>x.id===(opts[k]||options.current[k]));
  const r=rowBox(settings,t+' · '+(row?.name||'待选'),opts[k]?'试选偏好':row?'本期使用':'');
  button(r,'试选',()=>{go('sb');picker.show(k)},'jump');
 }
 const memo=box(grid,'项目备忘');
 const data=book('memo');
 field(memo,'本期目标、待补素材、修改要求','textarea',data.text,t=>{data.text=t;session.save()});
 const foot=node('div',null,memo,'flex');button(foot,'导出工作台草稿',()=>downloadJson({project:studio.name,fields:session.fields},studio.name+'-工作台草稿'));
 node('small',session.boot?'草稿写入本期 工作台/草稿.json':'离线编辑仅保存在此浏览器',foot);
}
function initDocs(){
 $('project-switch').onclick=projectList;
 if(!session.boot)$('project-switch').textContent='打开本机服务';
 const copies=book('copy',structuredClone(studio.copy));
 for(const k of ['zh','en']){
  const area=$('p-'+k),edit=node('details',null,area,'doc copy');
  node('summary',k==='zh'?'编辑文案草稿':'Edit publication draft',edit);
  const form=node('div',null,edit,'copy-body form-grid');
  for(const [id,t] of Object.entries({title:'标题',body:'简介',tags:'话题',credit:'署名'}))
   field(form,t,id==='body'?'textarea':'text',copies[k][id],value=>{copies[k][id]=value;session.save()});
  node('small','草稿会同步到发布中心。下方是原稿。',form);area.prepend(edit);
 }
 const cv=$('p-cv'),titles=box(cv,'标题备选');cv.prepend(titles);
 for(const k of ['zh','en']){
  for(const t of studio.copy[k].titles){
   const r=rowBox(titles,t);
   button(r,'用作草稿',()=>{copies[k].title=t;$('p-'+k+' .form-grid input').value=t;session.save();go('release');openRelease(k==='zh'?0:3)},'jump');
  }
 }
 if(titles.children.length===1)node('small','文案中的标题备选会显示在这里。',titles);
 for(const f of cv.querySelectorAll('figure')){
  const name=f.querySelector('figcaption').textContent;
  const b=button(f,'选为偏好',()=>{const list=book('covers');list[name]=!list[name];b.textContent=list[name]?'✓ 已选':'选为偏好';session.save()},'jump');
  if(book('covers')[name])b.textContent='✓ 已选';
 }
 const shotBox=box($('p-sh'),'拍摄进度'),shots=book('shoot');
 if(!rows.length)node('small','有分镜后可逐镜记录。',shotBox);
 for(const r of rows){
  const id=r.dataset.shot;
  const d=rowBox(shotBox,id+' · '+(reviews[0]?.shots.find(s=>s.id===id)?.note||r.dataset.source));
  selectField(d,id,['待拍','已拍','需补拍','跳过'],shots[id]||(clips.some(c=>matches(r,c))?'已拍':'待拍'),a=>{shots[id]=a;session.save()});
 }
 for(const [i,c] of cards.entries()){
  const marks=book('media'),k=clips[i].folder+'/'+clips[i].file;
  const bar=node('div',null,c,'flex');selectField(bar,'素材用途',['未标记','优选','备用','不用'],marks[k]||'未标记',v=>{marks[k]=v;session.save()});
 }
}
function releaseInfo(p){
 return book('release')[p.name]??={status:p.status,link:p.link,date:''};
}
let platform=0;
function openRelease(i=platform){
 platform=i;
 const host=$('p-release');host.replaceChildren();
 const nav=node('div',null,host,'flex module-nav');
 studio.releases.forEach((r,j)=>button(nav,r.name,()=>openRelease(j),i===j?'primary':''));
 const p=studio.releases[i],r=releaseInfo(p),c=book('copy')[i<3?'zh':'en'];
 const grid=node('div',null,host,'dash');
 const copy=box(grid,'发布文案 · 草稿'),record=box(grid,'发布记录');
 const title=()=>r.title??c.title;
 const body=()=>r.body??(p.name==='X'?c.body.split('\n')[0]:[c.body,c.tags].filter(Boolean).join('\n\n'));
 const post=()=>[body(),c.credit].filter(Boolean).join('\n\n');
 field(copy,'平台标题','text',title(),s=>{r.title=s;session.save()});
 field(copy,'平台正文与话题','textarea',body(),s=>{r.body=s;session.save()});
 node('p',c.credit||'请核对授权与署名要求',copy,'src');
 const actions=node('div',null,copy,'flex');copyButton(actions,'复制标题',title);copyButton(actions,'复制正文和署名',post);
 button(actions,'跟随文案草稿',()=>{delete r.title;delete r.body;session.save();openRelease()},'jump');
 const line=node('div',null,record,'flex');
 selectField(line,'发布状态',['待记录','待发布','曾推草稿','已发布'],r.status,x=>{r.status=x;session.save()});
 field(record,'发布日期','date',r.date,x=>{r.date=x;session.save()});
 field(record,'帖子链接','url',r.link,x=>{r.link=x;session.save()});
 for(const label of ['视频和画幅已核对','封面与标题已核对','文案、署名与隐私已检查']){
  const l=node('label',null,record,'check-line'),x=node('input',null,l);x.type='checkbox';x.checked=!!r[label];x.onchange=()=>{r[label]=x.checked;session.save()};l.append(label);
 }
 node('small','手动记录，不会向平台上传。',record);
 const assets=box(grid,'原发布清单 · '+p.name);
 if(!p.files.length)node('p','未找到已归档的交付文件。',assets,'src');
 for(const file of p.files){
  const a=node('a',null,assets,'file-link');a.href=(session.boot?'':'../')+'发布/'+encodeURIComponent(file);a.target='_blank';a.rel='noopener';
  if(file.endsWith('.png')){const img=node('img',null,a);img.src=a.href;img.alt='封面'}
  else a.append(icon('play'));
  a.append(file);
 }
 if(p.info){const d=node('details',null,assets);node('summary','查看原始记录',d);node('pre',p.info,d)}
 const preview=box(grid,'候选片 · 仅供核对');
 node('small','候选片与原发布记录分开保存，旧链接仍对应原片。',preview);
 const v=reviews[0],tag=['竖版','竖版','横版','横版_EN','横版_EN','竖版_EN'][i];
 const variant=v?.files.findIndex(f=>f.tag===tag);
 if(variant>=0){
  const a=rowBox(preview,v.version+' · '+tag);button(a,'看片',()=>pickReview(0,null,0,variant));
 }
}
function stats(){
 const host=$('p-stats');host.replaceChildren();
 const data=book('stats'),panel=box(host,'发布表现');
 node('small','按平台手动录入。百分比填 0–100，空白表示未统计。',panel);
 const wrap=node('div',null,panel,'table-scroll'),table=node('table',null,wrap,'metrics');
 const h=node('tr',null,table);
 for(const s of ['平台','观察期','播放量','3 秒留存 %','完播 %','点赞','评论','收藏','互动率','曝光','点击率 %','平均观看秒','涨粉'])node('th',s,h);
 const charts=node('div',null,panel,'chart-bars');
 function update(){
  charts.replaceChildren();const points=[];
  for(const tr of table.querySelectorAll('[data-key]')){
   const values=data[tr.dataset.key];
   const numbers=['likes','comments','saves'];
   tr.children[8].textContent=+values.views>0&&numbers.every(k=>values[k]!=null&&values[k]!=='')?
    (numbers.reduce((a,k)=>a+Number(values[k]),0)/values.views*100).toFixed(2)+'%':'—';
   if(values.views)points.push([tr.dataset.key,+values.views]);
  }
  const max=Math.max(1,...points.map(x=>x[1]));
  for(const [label,n] of points){
   const d=node('div',null,charts);node('small',label,d);const rail=node('div',null,d);
   node('i',null,rail).style.width=100*n/max+'%';node('b',n,d);
  }
 }
 for(const p of studio.releases)for(const period of ['48 小时','7 天']){
  const tr=node('tr',null,table),k=p.name+' · '+period;tr.dataset.key=k;
  const values=data[k]??={};
  node('td',p.name,tr);node('td',period,tr);
  for(const id of ['views','keep','finish','likes','comments','saves','reach','ctr','seconds','fans']){
   if(id==='reach')node('td','—',tr);
   const el=node('input',null,node('td',null,tr));el.type='number';el.min=0;el.setAttribute('aria-label',k+' '+id);
   if(['keep','finish','ctr'].includes(id)){el.max=100;el.step='any'}
   if(id==='seconds')el.step='any';if(id==='fans')el.removeAttribute('min');
   el.value=values[id]??'';
   el.oninput=()=>{if(el.validity.valid){values[id]=el.value;session.save();update()}};
  }
 }
 update();
 const retention=box(host,'留存掉点定位');
 node('small','仅在发布视频与所选时间轴一致时使用。输入留存明显下降的时间，回看对应镜头。',retention);
 if(reviews.length){
  const bar=node('div',null,retention,'flex');
  const cut=selectField(bar,'已发布视频对应的版本',['请选择时间轴',...reviews.map(r=>r.version)],'请选择时间轴',locate);
  const time=field(bar,'掉点秒数','number','',locate);time.min=0;time.step='.1';
  const found=node('div',null,retention);
  function locate(){
   found.replaceChildren();const r=reviews.find(v=>v.version===cut.value);
   if(!r||!time.value)return;
   const n=+time.value,shot=r.shots.find(s=>s.start<=n&&n<s.end);
   if(!shot){node('small','超出所选时间轴',found);return}
   const row=rowBox(found,shot.id+' · '+shot.note);
   button(row,'回看前 1 秒',()=>pickReview(reviews.indexOf(r),shot.id,Math.max(0,n-1),0),'jump');
  }
 }else node('p','本期暂无可用的时间轴。',retention);
 const notes=box(host,'经验与下期验证');
 field(notes,'留存变化、观众反馈、下期只验证哪一点','textarea',data.notes,t=>{data.notes=t;session.save()});
 button(notes,'导出复盘数据',()=>downloadJson({project:studio.name,data},studio.name+'-复盘'));
 if(studio.retrospective)node('pre',studio.retrospective,notes);
}
