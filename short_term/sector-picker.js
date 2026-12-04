const sectorPicker=(()=>{
 const dialog=$('#sector-picker'), query=$('[data-sector-query]'), list=$('[data-sector-list]');
 const storageKey='observatory.sectorComparison.v1', ink=slot=>'var(--series-'+slot+')';
 let picks=[], draft=[], listRevision;
 try {
  const saved=JSON.parse(localStorage.getItem(storageKey));
  if(Array.isArray(saved) && saved.length<=3 &&
    saved.every(p=>typeof p?.code==='string' && /^\d{6}$/.test(p.code) && typeof p.name==='string' && [0,1,2].includes(p.slot)) &&
    new Set(saved.map(p=>p.code)).size===saved.length &&
    new Set(saved.map(p=>p.slot)).size===saved.length) picks=saved;
 }catch{}
 if(picks.length) focusSector=null;

 function options(){
  listRevision=D.archiveRevision;
  const term=query.value.trim().toLowerCase();
  const selected=new Set(draft.map(p=>p.code));
  const focus=document.activeElement?.dataset.sectorCode;
  $('[data-sector-count]').textContent='已选 '+draft.length+' / 3';
  $('[data-sector-apply]').disabled=!draft.length;
  $('[data-sector-picks]').innerHTML=draft.map(p=>
   '<button style="--series:'+ink(p.slot)+'" data-sector-remove="'+p.code+'" aria-label="移除'+esc(p.name)+'">'+esc(p.name)+' ×</button>'
  ).join('')||'勾选 1 至 3 个板块，仅改变分时图';
  list.innerHTML=D.boards.filter(b=>/^\d{6}$/.test(b.code)&&(b.name.toLowerCase().includes(term)||b.code.includes(term)))
   .map(b=>'<label><input type="checkbox" data-sector-code="'+b.code+'" '+
    (selected.has(b.code)?'checked':draft.length===3?'disabled':'')+'><small>'+esc(b.rank)+'</small><span>'+esc(b.name)+
    '<small>'+b.code+'</small></span><b class="'+color(b.change)+'">'+pct(b.change)+'</b></label>').join('')
    ||'<p>'+(D.boards.length?'未找到匹配的板块':'板块榜待获取')+'</p>';
  if(focus) list.querySelector('[data-sector-code="'+focus+'"]')?.focus({preventScroll:true});
 }
 $('[data-open-sectors]').onclick=()=>{
  draft=picks.slice();query.value='';options();dialog.showModal();list.scrollTop=0;
 };
 query.oninput=()=>{options(); list.scrollTop=0;};
 list.onchange=event=>{
  const code=event.target.dataset.sectorCode, board=D.boards.find(b=>b.code===code);
  draft=draft.filter(p=>p.code!==code);
  if(event.target.checked && board && draft.length<3){
   const slot=[0,1,2].find(i=>!draft.some(p=>p.slot===i));
   draft.push({code,name:board.name,slot});
  }
  options();
 };
 $('[data-sector-picks]').onclick=event=>{
  const code=event.target.dataset.sectorRemove;
  if(code){draft=draft.filter(p=>p.code!==code);options();query.focus();}
 };
 $('[data-sector-cancel]').onclick=()=>dialog.close();
 function apply(selection){
  picks=selection;
  try{localStorage.setItem(storageKey,JSON.stringify(picks));}catch{}
  focusSector=chartCursor=null;
  reset();dialog.close();renderTrend();
 }
 $('[data-sector-apply]').onclick=()=>apply(draft);
 $('[data-sector-auto]').onclick=()=>apply([]);

 let day=D.date, ticket=0, key='', timer, items={}, expected=null;
 function reset(){
  ++ticket;clearTimeout(timer);day=D.date;items={};expected=null;key='';
 }
 async function update(id,attempt){
  if(id!==ticket||document.hidden)return;
  const codes=picks.map(p=>p.code);
  let next=null;
  try {
   const send=window.observatoryWake?.write||fetch;
   const response=await send('./sector-trends?day='+day,{
    method:'POST',signal:AbortSignal.timeout(7000),
    headers:{'Content-Type':'application/json','X-Preview-Token':'__REFRESH_TOKEN__'},
    body:JSON.stringify(codes)
   });
   if(!response.ok)throw new Error();
   const result=await response.json();
   if(id!==ticket)return;
   if(result.day!==D.date)throw new Error();
   items=result.items;expected=sessionIndex(result.expected);
   for(const item of Object.values(items)){
    if(item.status==='loading'){
     if(attempt<15) next=attempt<3?650:2000;
     else {item.status='delayed';next=60000;}
    }else if(item.status==='limited'&&next===null)next=60000;
   }
  }catch{
   if(id!==ticket)return;
   for(const code of codes)items[code]={...items[code],status:'offline'};
   next=60000;
  }
  if(next)timer=setTimeout(()=>update(id,next===60000?0:attempt+1),next);
  renderTrend();
 }
 document.addEventListener('visibilitychange',()=>{
  if(!document.hidden && picks.length){ key='';renderTrend(); }
 });
 const labels={absent:'未上榜',delayed:'延迟',missing:'无分时',limited:'限流',loading:'补取中',offline:'连接失败',archived:'存档'};
 function series(){
  if(day!==D.date){reset();if(dialog.open)dialog.close();}
  if(dialog.open && listRevision!==D.archiveRevision)options();
  if(!picks.length)return null;
  const revision=day+'/'+D.capturedAt.slice(0,16)+'/'+D.archiveRevision+'/'+
   picks.map(p=>Number(D.boards.some(b=>b.code===p.code))).join('');
  if(key!==revision && !document.hidden){
   key=revision;clearTimeout(timer);
   const id=++ticket;
   timer=setTimeout(()=>update(id,0),0);
  }
  return picks.map(p=>{
   const board=D.boards.find(b=>b.code===p.code),item=items[p.code];
   const points=sectorPoints(board && (item?.raw||D.trends[p.code]));
   const last=points.size?Math.max(...points.keys()):null;
   let hint=labels[item?.status||'loading']||'';
   if(!board)hint=D.boards.length?'未上榜':'待获取';
   if(!hint && last==null)hint='无分时';
   if(!hint && expected!=null && last<expected-1)hint='延迟';
   return {id:p.code,name:board?.name||p.name,points,ink:ink(p.slot),last,hint};
  });
 }
 return {manual:()=>picks.length>0,series};
})();
