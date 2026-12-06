const marketPulse=(()=>{
 if(D.history){
  $('[data-pulse-open]').disabled=true;
  $('[data-pulse-open]').textContent='异动未留档';
  return {checkDay(){},markers(){return ''}};
 }
 const sheet=$('#pulse-sheet'),body=sheet.querySelector('.pulse-body'), nav=sheet.querySelector('nav');
 const button=$('[data-pulse-open]'),bar=$('[data-pulse-bar]');
 const groups={early:'先动',near:'同步附近',late:'跟涨',prior:'此前已走强',faded:'提前冲高回落',quiet:'未达门槛',pending:'待核实'};
 const hm=m=>m==null?'—':String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');
 const shift=n=>n==null?'—':(n>0?'+':'')+n.toFixed(2);
 const badge=n=>'<b class="'+color(n)+'">'+shift(n)+'</b>';
 const lag=(t,ref)=>t===ref?'同分钟':(t<ref?'早 ':'晚 ')+Math.abs(t-ref)+' 分';
 const ids=e=>Object.keys(e.signals).sort((a,b)=>e.signals[a].start-e.signals[b].start||a.localeCompare(b));
 const label=e=>ids(e).length>1?'双指数':e.signals[ids(e)[0]].name;
 let day,events=[],selected='',symbol='',boardCode='',detail=null,revision=-1,sequence=0,timer;
 let sort=false,priorScroll=0,mutedId='',status='',filter='focus';
 function markers(x,last,T,B){
  return events.map(e=>{
   const m=sessionIndex(hm(e.start));
   if(m===null||m>last)return '';
   const a=x(m).toFixed(2);
   return '<g data-event="'+esc(e.id)+'" class="pulse-mark" transform="translate('+a+',0)">'+
    '<title>'+hm(e.start)+' '+label(e)+'拉升 · 查看联动</title>'+
    '<line y1="8" y2="'+B+'" stroke="var(--ui-edge)" stroke-opacity=".48" stroke-dasharray="2 4"/>'+
    '<polygon points="-4,6 0,2 4,6 0,10" fill="var(--ui-accent)"/>'+
    '<rect x="-6" y="0" width="12" height="'+B+'" fill="transparent"/></g>';
  }).join('');
 }
 function heading(){
  const e=events[0];
  button.textContent='异动 '+events.length;
  button.title=status+' · 当日异动';
  bar.hidden=!e||mutedId===e.id;
  if(e){
   const s=e.signals[ids(e)[0]];
   const lead=s.early?'先动 '+s.early+(s.pioneer?' · '+s.pioneer:''):
    !s.checked?(e.scan.total?'分时待核实':'缺少榜单'):s.near?'同步附近 '+s.near:s.late?'跟涨 '+s.late:'暂无明确先动';
   bar.innerHTML='<span data-pulse-summary>'+(e.replay?'回看 ':'')+hm(s.start)+' '+label(e)+'拉升 · '+esc(lead)+'<span class="pulse-confirm"> · '+hm(s.confirmed)+' 确认 '+shift(s.first)+' 个百分点</span> ›</span><span data-pulse-hide title="收起本条摘要">×</span>';
   bar.title=hm(s.confirmed)+' 确认 · '+s.name+' '+shift(s.first)+' 个百分点 · 已核实范围';
  }
  if(sheet.open){
   $('[data-pulse-status]').textContent=day+' · '+status;
   const html=events.map(e=>'<button data-event="'+esc(e.id)+'" aria-pressed="'+(selected===e.id)+'">'+hm(e.start)+' '+label(e)+'</button>').join('');
   if(nav.innerHTML!==html)nav.innerHTML=html;
  }
 }
 function metrics(s){
  const e=detail,orig=s.original;
  return '<div class="pulse-meta"><span>'+(e.replay?'行情回放':'实时记录')+' · '+(e.closed?'窗口结束':'跟踪中')+'</span><span>'+(e.replay?'补录':'首次记录')+' '+esc(e.at.slice(11,19))+'</span></div>'+
   '<div class="pulse-refs">'+ids(e).map(k=>{
    const r=e.signals[k];
    return '<button data-ref="'+k+'" aria-pressed="'+(k===symbol)+'">'+r.name+' '+badge(r.first)+' <small>'+hm(r.start)+' 启动</small></button>';
   }).join('')+'</div>'+
   '<div class="pulse-band"><span><b>'+hm(s.start)+'</b> 启动</span><span>→</span><span><b>'+hm(s.confirmed)+'</b> 确认 '+badge(s.first)+'</span><span>→</span><span>'+hm(s.through)+' '+badge(s.move)+' · '+s.state+'</span></div>'+
   (s.revised?'<p class="pulse-note">源行情有修订。首次判定 '+hm(orig.start)+' 启动，'+hm(orig.confirmed)+' 确认 '+shift(orig.first)+'。</p>':'');
 }
 function list(s){
  const scan=detail.scan;
  let html='<div class="pulse-stats">全榜 '+(scan.total||0)+' · 有相邻分钟 '+(scan.valid||0)+' · 候选 '+(scan.count||0)+' · 分时核验 '+s.checked+' · 个股去重 '+s.unique+
   (detail.evidence_at?' · 补核 '+esc(detail.evidence_at.slice(11,19)):'')+'</div>';
  if(!scan.valid)return html+'<p class="pulse-note">此时段缺少连续板块快照，只能确认指数走势。</p>';
  const count=g=>s.boards.filter(b=>b.group===g).length;
  const tabs=['focus','all','early','near','late','more'];
  const more=r=>!['early','near','late'].includes(r.group);
  const linked=s.boards.filter(r=>!more(r)),focus=linked.filter(r=>r.focus);
  const title=t=>t==='focus'?'重点 '+focus.length:t==='all'?'查看全部 '+linked.length:
   t==='more'?'其他 / 待核实 '+s.boards.filter(more).length:groups[t]+' '+count(t);
  html+='<div class="pulse-tabs">'+tabs.map(t=>'<button data-group="'+t+'" aria-pressed="'+(t===filter)+'">'+title(t)+'</button>').join('')+'</div>';
  const rows=filter==='focus'?focus:filter==='all'?linked:s.boards.filter(r=>filter==='more'?more(r):r.group===filter);
  if(filter==='focus'&&!rows.length&&linked.length)return html+'<p class="pulse-note">暂无起止分钟齐全的板块，点「查看全部」可看已有分时。</p>';
  if(!rows.length)return html+'<p class="pulse-note">'+(s.checked?'已核验范围内暂未发现此类板块。':'板块分时待核验。')+'</p>';
  if(filter==='more'){
   return html+['faded','prior','quiet','pending'].filter(g=>count(g)).map(g=>
    '<h4>'+groups[g]+' · '+count(g)+'</h4><div class="pulse-other">'+rows.filter(r=>r.group===g).map(r=>
     '<span>'+esc(r.name)+' <small>'+esc(r.reason||hm(r.time))+(r.original?' · 修订':'')+'</small></span>').join('')+'</div>').join('');
  }
  const comparable=linked.filter(r=>r.common!=null);
  if(filter==='focus')html+='<p class="pulse-note">'+hm(s.start-1)+'–'+hm(s.through)+' · '+comparable.length+' 个板块可比 · 单位为百分点</p>';
  const strength=(a,b)=>(b.common??-Infinity)-(a.common??-Infinity)||a.time-b.time||a.code.localeCompare(b.code);
  if(sort)rows.sort(strength);
  else if(filter==='focus')rows.sort((a,b)=>a.time-b.time||strength(a,b));
  html+='<div class="pulse-grid pulse-cols"><button data-sort="time">启动 '+(!sort?'↑':'↕')+'</button><span>板块 / 相对指数</span><button data-sort="move" title="从指数启动前一分钟到 '+hm(s.through)+'，单位为百分点">同窗变化 '+(sort?'↓':'↕')+'</button><span>样本前排 · 上行 / 有效</span></div>';
  return html+rows.map(r=>{
   const first=r.rows?.[0],coverage=r.valid?r.up+' / '+r.valid+(r.stock_end<s.through?' · '+hm(r.stock_end):''):'未核验';
   const role=r.focus==='early'?'最早先动':r.focus==='late'?'最强跟涨':groups[r.group];
   const rank=filter==='focus'?1+comparable.filter(b=>b.common>r.common).length:0;
   const note=rank?'第 '+rank+' 名':r.common==null?'仅至 '+hm(r.through):'峰值 '+shift(r.peak);
   return '<button class="pulse-grid pulse-board" data-evidence="'+r.code+'" data-class="'+r.group+'">'+
    '<strong>'+hm(r.time)+'</strong><span><b>'+esc(r.name)+'</b><small>'+role+' · '+lag(r.time,s.start)+(r.pullback?' · 回落':'')+(r.original?' · 修订':'')+'</small></span>'+
    '<span title="'+(rank?r.common.toFixed(3)+' 个百分点':'同窗变化')+'">'+badge(r.common??r.partial)+'<small>'+note+'</small></span>'+
    '<span>'+(first?esc(first.name):r.valid?'无明确前排':'—')+'<small>'+coverage+' ›</small></span></button>';
  }).join('');
 }
 function evidenceChart(s,r){
  const rows=[s,r,...(r.rows||[])],base=s.start-1;
  const left=Math.max(s.start-10,s.start<780?570:780), right=Math.min(s.start+10,s.start<780?690:896);
  const colors=['var(--ui-secondary)','var(--series-0)','var(--series-1)','var(--series-2)','var(--index-gem)'];
  const series=rows.map((row,i)=>{
   const p=new Map(row.points),points=new Map();
   if(p.has(base))for(const [m,v] of p)if(m>=left&&m<=right)points.set(m,v-p.get(base));
   return {points,color:colors[i],name:row.name};
  });
  const values=series.flatMap(r=>[...r.points.values()]);
  const low=Math.min(0,...values),high=Math.max(0,...values),span=Math.max(.15,high-low);
  const W=Math.max(250,Math.floor(body.clientWidth-42)),x=m=>44+(m-left)*(W-68)/(right-left),y=v=>154-134*(v-low)/span;
  const ticks=[low,high];
  if(y(0)>y(high)+16&&y(0)<y(low)-16)ticks.push(0);
  return '<div class="pulse-legend">'+series.map((r,i)=>'<span style="--stroke:'+r.color+'">'+esc(r.name)+' <b data-read="'+i+'">'+(r.points.size?'':'缺基准')+'</b></span>').join('')+'</div>'+
   '<div class="pulse-plot" data-left="'+left+'" data-right="'+right+'"><svg viewBox="0 0 '+W+' 183" role="img" aria-label="同窗分时">'+
   ticks.map(v=>'<line x1="44" x2="'+(W-24)+'" y1="'+y(v)+'" y2="'+y(v)+'" stroke="var(--ui-line)"/><text x="40" text-anchor="end" y="'+(y(v)+4)+'">'+v.toFixed(2)+'</text>').join('')+
   '<line x1="'+x(s.start)+'" x2="'+x(s.start)+'" y1="10" y2="159" stroke="var(--ui-edge)" stroke-dasharray="4 4"/>'+
   [left,s.start,right].filter((m,i)=>i===1||Math.abs(x(m)-x(s.start))>43).map(m=>'<text x="'+x(m)+'" y="179" text-anchor="middle">'+hm(m)+'</text>').join('')+
   series.map((r,i)=>'<path d="'+sectorLine(r.points,x,y)+'" fill="none" stroke="'+r.color+'" stroke-width="2" stroke-dasharray="'+(i?'none':'6 4')+'"/>').join('')+
   '<line data-spot opacity="0" stroke="var(--ui-muted)" y1="10" y2="159"/></svg></div>'+
   '<p class="pulse-note">'+hm(base)+' 归零 · 竖线为指数启动 · <span data-spot-time>移动查看分钟</span></p>';
 }
 function evidence(s,r){
  const scope=r.samples?'题材匹配 '+r.matched+' 只，抽查 '+r.samples+' 只，有效 '+(r.valid||0)+' 只':'本轮未核验个股';
  let html='<button data-back>‹ 返回板块</button><div class="pulse-name"><h3>'+esc(r.name)+'</h3><span>'+hm(r.time)+' 启动 · 比'+s.name+' '+lag(r.time,s.start)+'</span></div>'+
   '<p class="pulse-note">板块自启动至 '+hm(r.through)+' '+shift(r.move)+'，峰值 '+shift(r.peak)+(r.original?' · 初次判为 '+hm(r.original[0])+' '+groups[r.original[1]]:'')+'</p>'+
   evidenceChart(s,r)+'<h4>已跟踪个股中的前排</h4><p class="pulse-note">'+scope+'。全板块成分总数未知。'+
   (r.valid?'以板块启动前的 '+hm(r.time-1)+' 为基准，截至 '+hm(r.stock_end)+' 有 '+r.up+' 只上行。':'')+'</p>';
  if(!r.rows?.length)return html+'<p class="pulse-note">'+(!r.valid?'暂无完整个股分钟证据。':r.up>=2?'多股同步走强，未确认带头股。':'未确认带头股。')+'</p>';
  html+='<p class="pulse-note">'+(r.valid>1&&r.up===0?'板块启动后，样本涨势未扩散。':'')+'下列涨幅按个股各自启动前一分钟计算。</p>';
  return html+r.rows.map(a=>'<details class="pulse-stock" data-stock-info="'+a.code+'"><summary><b>'+esc(a.name)+'</b> <small>'+a.code+'</small> · '+hm(a.time)+' · '+a.roles.join(' / ')+' '+badge(a.move)+'</summary>'+
   '<p>相对板块 '+lag(a.time,r.time)+'，峰值 '+shift(a.peak)+'，'+(a.pullback?'已回吐过半':'未回吐过半')+'。'+
   (a.ratio==null?'':('启动段平均每分钟成交额为此前 5 分钟的 '+a.ratio+' 倍。'))+
   (a.seal?'涨停时间 '+esc(a.seal)+'。':'')+(a.left_pool?'在 '+esc(a.left_pool)+' 观察到已离开涨停池。':'')+
   (a.followers?'从该股启动分钟 '+hm(a.time)+' 算起，另有 '+a.followers+' 只样本股上行。':'缺少其他样本股跟涨证据。')+
   (a.shared.length?'同见于 '+esc(a.shared.join('、'))+'。':'')+'</p></details>').join('');
 }
 function draw(){
  heading();
  if(!detail){body.innerHTML='<p class="pulse-note">'+(selected?'读取证据…':'尚无已确认异动')+'</p>';return;}
  if(!detail.signals[symbol])symbol=ids(detail)[0];
  const s=detail.signals[symbol],r=s.boards.find(r=>r.code===boardCode && ['near','early','late'].includes(r.group));
  const open=[...body.querySelectorAll('details[open]')].map(e=>e.dataset.stockInfo);
  body.innerHTML=metrics(s)+(r?evidence(s,r):list(s))+
   '<div class="pulse-foot">'+(!r&&filter==='focus'?'优先选指数启动时仍在上涨的最早先动板块和最强跟涨板块，其余按同窗变化补齐。排名取三位小数。':
   '变化单位为百分点。同窗从 '+hm(s.start-1)+' 到 '+hm(s.through)+'，标有「仅至」的短窗口不参加强弱排名。峰值按各自启动前一分钟计算。')+
   '相差 1 分钟以内归为同步附近。<br>取样 '+(detail.scan.minutes||0)+' 分钟，按额度分批核验。板块和题材按板块行情核验，指数和个股分时取自腾讯财经。'+
   (s.percentile==null?'历史样本不足，使用固定触发阈值。':'本波幅度位于近期相同时段第 '+s.percentile+' 百分位。')+
   '只判断样本内的时间顺序，不代表指数贡献。</div>';
  for(const el of body.querySelectorAll('details'))el.open=open.includes(el.dataset.stockInfo);
  if(!r)return;
  const plot=body.querySelector('.pulse-plot'),spot=plot.querySelector('[data-spot]');
  const data=[s,r,...r.rows||[]].map(row=>new Map(row.points));
  plot.onpointermove=ev=>{
   const rect=plot.getBoundingClientRect(),width=plot.querySelector('svg').viewBox.baseVal.width;
   const left=+plot.dataset.left,n=plot.dataset.right-left;
   const k=Math.min(n,Math.max(0,Math.round(((ev.clientX-rect.left)*width/rect.width-44)*n/(width-68))));
   const m=left+k;
   for(const key of ['x1','x2'])spot.setAttribute(key,44+k*(width-68)/n);
   spot.setAttribute('opacity','1');
   body.querySelector('[data-spot-time]').textContent=hm(m);
   body.querySelectorAll('[data-read]').forEach((el,i)=>{
    const p=data[i],v=p.has(m)&&p.has(s.start-1)?p.get(m)-p.get(s.start-1):null;
    el.textContent=shift(v);el.className=color(v);
   });
  };
 }
 async function poll(){
  clearTimeout(timer);
  const id=++sequence, key=sheet.open?selected:'';
  if(document.hidden)return;
  try{
   const query=new URLSearchParams({day});
   if(key)query.set('event',key);
   if(!key||detail)query.set('rev',revision);
   const response=await fetch('./market-pulses?'+query,{cache:'no-store',signal:AbortSignal.timeout(6000)});
   if(!response.ok)throw new Error();
   const packet=await response.json();
   if(id!==sequence||packet.day!==D.date)return;
   status=packet.status;
   if(!packet.events){heading();return;}
   const changed=packet.revision!==revision;
   const latest=packet.events[0];
   const notify=revision>0&&latest&&!latest.replay&&!latest.closed&&!events.some(e=>e.id===latest.id);
   events=packet.events; revision=packet.revision;
   heading();
   if(notify)announce(latest);
   if(changed)renderTrend();
   if(sheet.open){
    if(!key&&events.length){show(events[0].id);return;}
    if(!detail||changed){detail=packet.detail;draw();}
   }
  }catch{
   if(id!==sequence)return;
   status='异动连接待恢复';heading();
   if(sheet.open&&!detail)body.innerHTML='<p class="pulse-note">行情连接暂不可用，正在重试。</p>';
   button.textContent='异动 · 待连';
  }finally{
   if(sequence===id)timer=setTimeout(poll,sheet.open?5000:8000);
  }
 }
 let hideNotice;
 function announce(event){
  if(document.hidden||sheet.open)return;
  const notice=$('[data-pulse-alert]');
  notice.hidden=false;notice.querySelector('button').textContent=hm(event.start)+' '+label(event)+'拉升 · 查看联动 ›';
  notice.querySelector('button').onclick=()=>{notice.hidden=true;show(event.id);};
  clearTimeout(hideNotice);hideNotice=setTimeout(()=>notice.hidden=true,8000);
 }
 function show(id){
  $('[data-pulse-alert]').hidden=true;
  selected=id||events[0]?.id||'';
  symbol=boardCode='';detail=null;filter='focus';sort=false;
  if(!sheet.open)sheet.showModal();
  draw();body.scrollTop=0;
  nav.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest',inline:'center'});
  poll();
 }
 button.onclick=()=>show();
 bar.onclick=e=>{if(e.target.hasAttribute('data-pulse-hide')){mutedId=events[0]?.id;heading();}else show();};
 chart.addEventListener('click',e=>{const g=e.target.closest('[data-event]');if(g)show(g.dataset.event);});
 sheet.onclick=e=>{
  const b=e.target.closest('button');
  if(!b)return;
  const d=b.dataset;
  if(b.hasAttribute('data-pulse-close')){sheet.close();return;}
  if(d.event){show(d.event);return;}
  if(d.ref){symbol=d.ref;boardCode='';filter='focus';sort=false;}
  if(d.group)filter=d.group;
  if(d.sort)sort=d.sort==='move';
  if(d.evidence){priorScroll=body.scrollTop;boardCode=d.evidence;}
  if(b.hasAttribute('data-back'))boardCode='';
  draw();body.scrollTop=b.hasAttribute('data-back')?priorScroll:0;
 };
 document.addEventListener('visibilitychange',()=>{
  if(document.hidden){clearTimeout(timer);sequence++;$('[data-pulse-alert]').hidden=true;}
  else{revision=-1;poll();}
 });
 function checkDay(){
  if(day===D.date)return;
  day=D.date;detail=null;events=[];revision=-1;selected='';sequence++;
  $('[data-pulse-alert]').hidden=true;
  if(sheet.open)sheet.close();
  heading();clearTimeout(timer);timer=setTimeout(poll,0);
 }
 return {checkDay,markers};
})();
