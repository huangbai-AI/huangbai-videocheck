const $=id=>document.getElementById(id),video=$('video'),input=$('comment');
let data=null,filter='all',noteTime=0,editing=null,draftId=null,polling=false,saving=false,lastCards='',toastTimer;
let KEY=null;
const online = document.documentElement.dataset.reviewMode === 'online';

const composerPreference = 'video-review:composer-collapsed';
const composer = $('composer');
const composerBody = $('composer-body');
const composerToggle = $('composer-toggle');
function setComposerCollapsed(collapsed) {
 composerBody.hidden = collapsed;
 composer.classList.toggle('is-collapsed', collapsed);
 composerToggle.setAttribute('aria-expanded', String(!collapsed));
 composerToggle.textContent = collapsed ? '展开输入框' : '收起输入框';
 try { localStorage.setItem(composerPreference, String(collapsed)); } catch {}
}
try { setComposerCollapsed(localStorage.getItem(composerPreference) === 'true'); } catch {}
composerToggle.onclick = () => setComposerCollapsed(!composerBody.hidden);


const fmt=t=>{const n=Math.round(t*100);return `${String(Math.floor(n/6000)).padStart(2,'0')}:${String(Math.floor(n/100)%60).padStart(2,'0')}.${String(n%100).padStart(2,'0')}`};
const esc=s=>String(s).replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));

const feishuDocumentUrl = /(https:\/\/(?:[a-z0-9-]+\.)?(?:feishu\.cn|larksuite\.com)\/(?:docx|wiki)\/[a-z0-9]+(?:#[a-z0-9_-]+)?)(?![a-z0-9_\/?#=&%-])/gi;
function renderComment(text) {
 const parts = String(text).split(feishuDocumentUrl);
 return parts.map((part, index) => {
  const safeText = esc(part);
  if (index % 2 === 0) return safeText;
  return `<a href="${safeText}" target="_blank" rel="noopener noreferrer">${safeText}</a>`;
 }).join('');
}

function sceneAt(t){let idx=data.segments.findIndex(r=>t>=r.start&&t<r.end);return idx<0?data.segments.length-1:idx}
function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,3000)}
function persistDraft(){if(!KEY)return;try{localStorage.setItem(KEY,JSON.stringify({text:input.value,time:noteTime,editing,draftId}));$('draft-state').textContent=input.value?'草稿已保存在本机':'暂停后自动定位'}catch{$('draft-state').textContent='草稿暂未保存，请勿关闭页面'}}
function restoreDraft(){try{const d=JSON.parse(localStorage.getItem(KEY));if(d?.text){input.value=d.text;noteTime=d.time;editing=d.editing;draftId=d.draftId;$('draft-state').textContent='已恢复上次草稿'}}catch{}updateComposer()}
function updateComposer(){ $('note-time').textContent=fmt(noteTime);$('submit').disabled=!input.value.trim()||saving||!data;$('submit').innerHTML=(online?(editing?'保存修改':'添加批注'):(editing?'保存并同步':'添加并同步'))+' <span>↗</span>';$('compose-title').textContent=editing?'编辑这条批注':'在此处添加批注';$('cancel-edit').hidden=!editing;$('capture').disabled=!!editing}
function track(){if(!data)return;const t=video.currentTime;$('seek').value=t;$('current').textContent=fmt(t);const i=sceneAt(t),r=data.segments[i];$('scene-index').innerHTML=`${String(i+1).padStart(2,'0')} <span>/ ${data.segments.length}</span>`;$('scene-time').textContent=`${fmt(r.start)} – ${fmt(r.end)}`;$('scene-text').textContent=r.text;if(!input.value&&!editing){noteTime=t;updateComposer()}}
function togglePlay(){if(video.paused)video.play().catch(()=>toast('请点击播放器开始播放'));else video.pause()}
function jump(t,focus=false){video.pause();video.currentTime=t;if(!input.value&&!editing){noteTime=t;updateComposer()}if(focus)input.focus();track()}
function capture(){
 setComposerCollapsed(false);
 video.pause();
 if(!editing){noteTime=video.currentTime;updateComposer();persistDraft();}
 input.focus();
}
function visibleNotes(){return data.comments.filter(n=>!n.deleted||n.version>n.synced_version)}
function render(){
 const notes=visibleNotes(),pending=notes.filter(n=>n.version>n.synced_version);$('count').textContent=notes.filter(n=>!n.deleted).length;$('pending-count').textContent=pending.length;
 const open = notes.filter(n => !n.deleted && !n.resolved);
 const resolved = notes.filter(n => !n.deleted && n.resolved);
 $('open-count').textContent = open.length;
 $('resolved-count').textContent = resolved.length;
 $('pending-filter').hidden = online;
 const hasError=pending.some(n=>n.status==='error');$('retry').hidden=!hasError;
 $('connection').className='connection'+(hasError||!data.health.connected?' error':'');$('connection').innerHTML='<i></i>'+esc(hasError?'等待重试':pending.length?'正在同步到飞书':data.health.connected?(online?'在线保存已就绪':'飞书已连接'):'飞书暂未连接');
 $('save-status').textContent=pending.length?`${pending.length} 条已保存在本机，${hasError?'等待重试':'正在同步到飞书'}。`:online?'批注在线保存，可随时导出':notes.length?'全部批注已同步到飞书，并已回读确认':'批注先保存在本机，再同步到飞书';
 const shown=({pending, open, resolved})[filter] || notes;const sig=JSON.stringify([shown,filter]);
 if(sig!==lastCards){lastCards=sig;const list=$('comment-list'),scroll=list.scrollTop;
 list.innerHTML=shown.length?shown.map(n=>{const status=n.deleted?'正在移除':n.status==='synced'?(online?'已保存':'已同步'):n.status==='error'?'待重试':n.status==='syncing'?'同步中':'已保存';return `<article class="comment-card" data-id="${n.id}"><div class="card-top"><button class="card-time" data-action="jump">${fmt(n.time)}</button><span class="card-row">第 ${n.row_index+1} 行</span><span class="sync-label ${n.status==='error'?'error':''}">${status}</span></div><p class="comment-text">${renderComment(n.text)}</p><p class="quote">${esc(data.segments[n.row_index].text)}</p>${n.error?`<p class="card-error">${esc(n.error)}</p>`:''}${!n.deleted?`<div class="card-actions"><div class="state-switch" role="group" aria-label="修改状态"><button data-action="open" aria-pressed="${!n.resolved}">未修改</button><button data-action="resolved" aria-pressed="${!!n.resolved}">已修改</button></div><button data-action="edit">编辑</button><button data-action="delete">删除</button></div>`:''}</article>`}).join(''):`<div class="empty"><span class="empty-icon">${filter==='resolved'?'✓':'＋'}</span><h2>${filter==='resolved'?'暂无已修改的批注':filter==='open'?'暂无未修改的批注':filter==='pending'?'所有批注都已同步':'停在这里，说说怎么改'}</h2><p>${filter!=='all'?'可切换上方分类查看其他批注。':(online?'暂停视频，在下方写下意见。<br>批注会带上时间，并保存到线上。':'暂停视频，在下方写下意见。<br>批注会带上时间，自动回到飞书。')}</p></div>`;list.scrollTop=scroll;
 $('markers').innerHTML=notes.filter(n=>!n.deleted).map(n=>`<button class="marker" style="left:${n.time/data.duration*100}%" data-time="${n.time}" title="${fmt(n.time)} ${esc(n.text.slice(0,50))}" aria-label="跳到 ${fmt(n.time)} 的批注"></button>`).join('');
 }
}
async function refresh(){if(polling)return;polling=true;try{const r=await fetch('api/state',{cache:'no-store'});if(!r.ok)throw Error();data=await r.json();if(!KEY){KEY='video-review:'+data.projectId+':draft';restoreDraft()}document.title=data.title+' · 逐帧';$('project-title').textContent=data.title;video.setAttribute('aria-label',data.title+'视频');$('doc-link').href=online?'report':data.documentUrl;$('duration').textContent=fmt(data.duration);$('seek').max=data.duration;render();updateComposer();track()}catch{$('connection').className='connection error';$('connection').innerHTML='<i></i>'+(online?'暂时无法连接':'本地服务暂未连接');$('save-status').textContent=online?'请刷新网页后重试，草稿仍在此浏览器中。':'请重新打开「启动逐帧.command」，草稿仍在此浏览器中。'}finally{polling=false}}
async function post(path,body){if(!data)throw Error('还未连接，请稍后重试');const res=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Review-Token':data.csrf},body:JSON.stringify(body)});const result=await res.json();if(!res.ok)throw Error(result.error||'保存未成功，请重试');return result}
async function submit(){if(saving||!input.value.trim())return;video.pause();saving=true;updateComposer();$('form-error').hidden=true;const text=input.value.trim();if(!draftId&&!editing)draftId=crypto.randomUUID().replaceAll('-','');persistDraft();try{await post('api/comments',{id:editing?.id||draftId,time:noteTime,text,...(editing?{version:editing.version}:{})});input.value='';editing=null;draftId=null;localStorage.removeItem(KEY);$('draft-state').textContent='暂停后自动定位';toast(online?'批注已在线保存':'已保存，正在同步到飞书');await refresh()}catch(e){$('form-error').textContent=e.message;$('form-error').hidden=false}finally{saving=false;updateComposer()}}
$('submit').onclick=submit;$('play').onclick=togglePlay;$('center-play').onclick=togglePlay;video.onclick=togglePlay;
video.addEventListener('play',()=>{$('play').textContent='Ⅱ';$('play').setAttribute('aria-label','暂停');$('center-play').classList.add('hidden')});
video.addEventListener('pause',()=>{$('play').textContent='▶';$('play').setAttribute('aria-label','播放');$('center-play').classList.remove('hidden');if(!input.value&&!editing){noteTime=video.currentTime;updateComposer()}});
video.addEventListener('timeupdate',track);video.addEventListener('seeked',track);video.addEventListener('error',()=>$('video-error').hidden=false);
$('seek').oninput=e=>{video.currentTime=+e.target.value;track()};$('back').onclick=()=>{video.currentTime=Math.max(0,video.currentTime-5);track()};$('forward').onclick=()=>{video.currentTime=Math.min(data.duration,video.currentTime+5);track()};
$('speed').onchange=e=>video.playbackRate=+e.target.value;$('mute').onclick=()=>{video.muted=!video.muted;$('mute').textContent=video.muted?'声音 关':'声音 开';$('mute').setAttribute('aria-label',video.muted?'取消静音':'静音')};$('fullscreen').onclick=()=>{const player=document.querySelector('.player');if(document.fullscreenElement)document.exitFullscreen();else player.requestFullscreen().catch(()=>{})};
$('capture').onclick=capture;input.onfocus=()=>{if(!input.value&&!editing){video.pause();noteTime=video.currentTime;updateComposer()}};input.oninput=()=>{updateComposer();persistDraft()};
$('cancel-edit').onclick=()=>{input.value='';editing=null;draftId=null;localStorage.removeItem(KEY);noteTime=video.currentTime;updateComposer()};
$('retry').onclick=async()=>{try{await post('api/retry',{});toast('正在重新同步');await refresh()}catch(e){toast(e.message)}};
document.querySelectorAll('.filter').forEach(b=>b.onclick=()=>{filter=b.dataset.filter;document.querySelectorAll('.filter').forEach(x=>x.classList.toggle('active',x===b));render()});
$('markers').onclick=e=>{if(e.target.dataset.time)jump(+e.target.dataset.time)};
$('comment-list').onclick=async e=>{const btn=e.target.closest('[data-action]'),card=e.target.closest('[data-id]');if(!btn||!card)return;const n=data.comments.find(x=>x.id===card.dataset.id);if(!n)return;
 if(btn.dataset.action==='open'||btn.dataset.action==='resolved'){
  const resolved=btn.dataset.action==='resolved';if(resolved===!!n.resolved)return;
  btn.disabled=true;
  try{const out=await post('api/status',{id:n.id,version:n.version,resolved});
   data.comments=data.comments.map(note=>note.id===out.note.id&&note.version<=out.note.version?out.note:note);
   render();toast(resolved?'已标记为已修改':'已标记为未修改');await refresh();
  }catch(err){toast(err.message);await refresh()}finally{btn.disabled=false}
  return;
 }
 if(btn.dataset.action==='jump')jump(n.time);
 if(btn.dataset.action==='edit'){if(input.value.trim()&&!confirm('替换当前未提交的草稿？'))return;setComposerCollapsed(false);jump(n.time);editing={id:n.id,version:n.version};noteTime=n.time;input.value=n.text;draftId=null;updateComposer();persistDraft();input.focus()}
 if(btn.dataset.action==='delete'){if(!confirm(online?'删除这条批注？在线分镜表也会移除对应批注。':'删除这条批注？飞书中的对应批注也会移除。'))return;try{await post('api/delete',{id:n.id,version:n.version});if(editing?.id===n.id)$('cancel-edit').click();await refresh();toast(online?'已删除批注':'已提交删除，正在同步')}catch(err){toast(err.message)}}
};
$('export').onclick=()=>{const b=new Blob([JSON.stringify({title:data.title,documentUrl:data.documentUrl,comments:data.comments.filter(n=>!n.deleted).map(n=>({time:n.time,timecode:fmt(n.time),row:n.row_index+1,text:n.text,status:n.resolved?'已修改':'未修改',synced:n.version===n.synced_version}))},null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=data.title.replace(/[\\/:*?"<>|]/g,'-')+'-视频批注.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)};
document.addEventListener('keydown',e=>{const typing=['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)||document.activeElement.isContentEditable;if(typing){if(e.key==='Enter'&&(e.metaKey||e.ctrlKey)){e.preventDefault();submit()}return}if(e.code==='Space'){if(document.activeElement===composerToggle)return;e.preventDefault();togglePlay()}else if(e.key==='ArrowLeft'){e.preventDefault();$('back').click()}else if(e.key==='ArrowRight'){e.preventDefault();$('forward').click()}else if(e.key.toLowerCase()==='c'){e.preventDefault();capture()}});
input.placeholder='这里需要怎么改？\n也可以用 Mac 听写输入。';refresh();setInterval(refresh,2500);

video.addEventListener('loadedmetadata',()=>{$('aspect').textContent=video.videoWidth+' × '+video.videoHeight});
// Keep each lesson's position across switching and reopening.
let positionRestored=false;
video.addEventListener('loadedmetadata',()=>{try{const t=Number(localStorage.getItem('course-position:'+location.pathname)||0);const linked=new URLSearchParams(location.hash.slice(1)).get('t');const position=linked===null?t:Number(linked);if(Number.isFinite(position)&&position>=0&&position<video.duration)video.currentTime=position;positionRestored=true}catch{}});
video.addEventListener('timeupdate',()=>{if(positionRestored)try{localStorage.setItem('course-position:'+location.pathname,String(video.currentTime))}catch{}});
window.addEventListener('pagehide',()=>{video.pause();persistDraft()});
