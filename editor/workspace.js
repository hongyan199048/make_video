const icons={
 opening:'M3 6h18v14H3zM3 10h18M7 6l3 4M13 6l3 4M10 13l5 2-5 2z',
 home:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 caption:'M2 5h20v14H2zM5 12h6m2 0h6M5 15h14',
 check:'M12 2l8 4v6q0 6-8 10-8-4-8-10V6zM8 12l3 3 5-6',
 release:'M12 16V3m-5 5 5-5 5 5M4 14v7h16v-7',
 stats:'M3 3v18h18M7 17v-5m5 5V7m5 10V4',
 zh:'M3 4h18v16H3z M3 10h18M9 10v10',
 en:'M3 5h10M8 3v2M5 9c1 3 3 5 6 7M11 5c0 5-3 10-8 12M12 21l5-12 5 12M14 17h6',
 cv:'M3 4h18v16H3zM3 16l5-5 5 5 3-3 5 5M16 8h.01M16 7a1 1 0 1 1 0 2 1 1 0 1 1 0-2',
 sh:'M8 5H5v16h14V5h-3M8 3h8v4H8zM8 13l3 3 5-5',
 media:'M3 5h7l2 3h9v12H3zM3 11h18',
 sb:'M3 6h5m4 0h9M3 12h11m4 0h3M3 18h3m4 0h11M8 4h4v4H8zM14 10h4v4h-4zM6 16h4v4H6z',
 sub:'M3 5h18v14H3zM6 12h5m2 0h5M6 15h12',fx:'M11 3q0 8 8 8-8 0-8 9 0-9-8-9 8 0 8-8zM19 2v5M16.5 4.5h5',
 music:'M9 17V5l11-2v12M9 9l11-2M9 17a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0M20 15a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0',
 review:'M3 4h18v14H3zM10 8l5 3-5 3zM8 21h8',
 film:'M3 4h18v16H3zM7 4v16M17 4v16M3 9h4M17 9h4M3 15h4M17 15h4',
 clock:'M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18M12 7v5l3 2',
 sound:'M3 10v4M7 6v12M12 3v18M17 6v12M21 10v4',
 wide:'M2 5h20v14H2z',tall:'M6 2h12v20H6z',copy:'M5 3h10l4 4v14H5zM9 11h6M9 15h6M14 3v5h5',
 play:'M6 4l13 8-13 8z',pause:'M8 5v14M16 5v14',prev:'M5 5v14M18 5l-10 7 10 7z',next:'M19 5v14M6 5l10 7-10 7z',
 full:'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5',mute:'M3 9h4l5-5v16l-5-5H3zM16 8q4 4 0 8M19 5q7 7 0 14',silent:'M3 9h4l5-5v16l-5-5H3zM16 9l6 6M22 9l-6 6',
 export:'M12 3v12m-4-4 4 4 4-4M4 15v5h16v-5',import:'M12 15V3M8 7l4-4 4 4M4 15v5h16v-5',back:'M20 12H4M10 6l-6 6 6 6'
};
function icon(key,size=17){
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
 for(const [k,v] of Object.entries({width:size,height:size,viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.8,'stroke-linejoin':'round','stroke-linecap':'round','aria-hidden':'true'}))svg.setAttribute(k,v);
 const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d',icons[key]);svg.append(path);return svg;
}
for(const item of document.querySelectorAll('[data-p],[data-icon]'))item.prepend(icon(item.dataset.p||item.dataset.icon));
for(const link of document.querySelectorAll('.chapters a')){
 const first=document.getElementById('seg'+link.dataset.segment)?.nextElementSibling;
 const pic=first?.querySelector('.frame img');
 if(pic)link.querySelector('.still').prepend(pic.cloneNode());
 else link.querySelector('.still').classList.add('empty');
}
const {clips,reviews,options,studio}=JSON.parse(document.getElementById('local-data').textContent);
const $=id=>document.getElementById(id);
const panels=new Map(), offsets=new Map();
let tab='',revision=0;
const rows=[...document.querySelectorAll('#p-zh tr[data-shot]')];
const stem=path=>path.replace(/\.[^/.]+$/,'');
const matches=(row,clip)=>row.dataset.source.split('|').some(path=>stem(path)==='素材/'+clip.folder+'/'+stem(clip.file));
function node(type,text,parent,cls){
 const n=document.createElement(type);
 if(text!=null)n.textContent=text;
 if(cls)n.className=cls;
 parent.append(n);return n;
}
function action(parent,text,fn){
 const b=node('button',text,parent,'jump');b.onclick=fn;return b;
}
function openReview(i,id){
 if(!reviews.length)return;
 panels.forEach(p=>{p.pause();p.host.hidden=true});
 revision=i;
 if(!panels.has(i)){
  const host=node('div',null,$('players'));
  panels.set(i,{host,...createReview(host,reviews,i)});
 }
 const panel=panels.get(i);
 panel.host.hidden=false;panel.refresh();
 if(id&&!panel.jump(id))$('review-msg').textContent='该版本没有镜头 '+id;
 else $('review-msg').textContent='';
}
function go(pg,id){
 if(!$( 'p-'+pg))return;
 if(tab!==pg)offsets.set(tab,window.scrollY);
 document.querySelectorAll('.page').forEach(x=>x.hidden=x.id!=='p-'+pg);
 document.body.classList.toggle('p-zh',pg==='zh');
 document.body.classList.toggle('reviewing',pg==='review');
 document.querySelectorAll('[data-p]').forEach(x=>{
  x.classList.toggle('on',x.dataset.p===(pg==='en'?'zh':pg));
  x.setAttribute('aria-pressed',String(x.classList.contains('on')));
 });
 if(pg!=='review')document.body.classList.remove('focus-review');
 $('lang').hidden=!['zh','en'].includes(pg);
 for(const b of $('lang').children)b.classList.toggle('on',b.dataset.lang===pg);
 if(tab!==pg)document.querySelectorAll('main.wrap video, main.wrap audio').forEach(m=>m.pause());
 if(pg==='sb'){creative();$('creative-tabs').firstChild.click();}
 picker.visible(pg==='sb');
 if(pg==='home')home();
 if(pg==='release')openRelease();
 if(pg==='stats')stats();
 if(pg==='check')quality();
 if(pg==='caption')captions();
 if(pg==='review')openReview(revision,id);
 else panels.forEach(p=>p.pause());
 tab=pg;
 if(location.hash!=='#'+pg)history.replaceState(null,'','#'+pg);
 window.scrollTo(0,offsets.get(pg)||0);
}
function hv(v,b){
 document.body.classList.toggle('v',!!v);
 b.parentNode.querySelectorAll('button').forEach(x=>x.classList.toggle('on',x===b))
}
function focusRow(row){
 row.scrollIntoView({block:'center'});
 row.animate([{background:'#ffe978'},{background:'transparent'}],{duration:1450})
}
function showShot(id){
 const row=rows.find(r=>r.dataset.shot===id);
 if(!row){$('review-msg').textContent='当前分镜不含此历史镜号 '+id;return}
 go('zh');focusRow(row);
}
function mediaCard(clip){
 const related=rows.filter(r=>matches(r,clip));
 const c=node('article',null,$('catalog'),'clip');
 c.dataset.search=[clip.file,clip.folder,...related.map(r=>r.dataset.shot)].join(' ').toLowerCase();
 c.dataset.used=related.length?'yes':'no';
 const head=node('div',null,c,'cliphead');
 node('strong',clip.file,head);
 node('span',clip.folder+' · '+clip.duration.toFixed(1)+' 秒',head);
 for(const r of related)action(head,'分镜 '+r.dataset.shot,()=>showShot(r.dataset.shot));
 if(!related.length)node('span','备用',head);
 const pics=node('div',null,c,'pics');
 for(const pic of clip.views||[]){
  const f=node('figure',null,pics),img=node('img',null,f);
  img.onload=()=>pics.classList.toggle('landscape',img.naturalWidth>img.naturalHeight);
  img.loading='lazy';img.alt='本机缩略图';img.src=pic.src;
  img.onerror=()=>{img.alt='缩略图不在本机'};
  node('figcaption',pic.time+' s',f);
 }
 node('p','候选片段　'+clip.candidates.map(([a,b])=>a+'–'+b+' s').join('　·　'),c);
 const sound=clip.blocked_audio?'原声禁用，未解码':'声音突变　'+(clip.audio_peaks.map(t=>t+' s').join('　')||'无明显上升沿');
 node('p',sound,c,clip.blocked_audio?'blocked':'');
 return c;
}
const cards=clips.map(mediaCard);
function filter(){
 const text=$('find').value.trim().toLowerCase(),used=$('usage').value;
 let count=0;
 for(const c of cards){
  c.hidden=!c.dataset.search.includes(text)||(used!==''&&used!==c.dataset.used);
  if(!c.hidden)count++;
 }
 $('count-clips').textContent=count+' / '+clips.length+' 条';
 $('no-results').hidden=count>0;
}
$('find').oninput=filter;$('usage').onchange=filter;
$('media-tools').hidden=!clips.length;
if(clips.length)filter();
else $('no-results').textContent='素材到齐并完成分析后，这里会显示候选片段。';
if(!reviews.length)$('review-msg').textContent='生成第一版粗剪后，在这里看片和写意见。';
for(const r of document.querySelectorAll('tr[data-shot]')){
 const sources=clips.flatMap((c,i)=>matches(r,c)?[i]:[]),id=r.dataset.shot;
 const cell=r.children[1];
 sources.forEach((clip,i)=>action(cell,sources.length>1?'素材 '+(i+1):'素材',()=>{
  $('find').value='';$('usage').value='';filter();go('media');focusRow(cards[clip])
 }));
 if(reviews.some(v=>v.shots.some(s=>s.id===id)))action(cell,'审片',()=>{
  if(!reviews[revision].shots.some(s=>s.id===id))revision=reviews.findIndex(v=>v.shots.some(s=>s.id===id));
  offsets.delete('review');go('review',id)
 });
}
document.querySelectorAll('[data-p]').forEach(b=>b.onclick=()=>go(b.dataset.p));
function route(){
 const hash=location.hash.slice(1);
 const match=/^(en-)?seg[0-9]+$/.exec(hash);
 if(match && $(hash)){
  const lang=match[1]?'en':'zh';
  if(tab!==lang)go(lang);
  $(hash).scrollIntoView();
 }else if(hash!==tab)go(hash||'home');
}
const session=studioSession(studio.name);
const picker=createPicker($('p-sb'),options);
initDocs();
for(const b of $('lang').children)b.onclick=()=>go(b.dataset.lang);
if(location.hash && ($('p-'+location.hash.slice(1))||$(location.hash.slice(1))))route();else go('home');
window.addEventListener('hashchange',route);
