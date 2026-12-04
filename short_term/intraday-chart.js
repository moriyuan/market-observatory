// Plot only equal-minute observations, with gaps including the midday break.
function sessionIndex(time) {
 if (!/^\d{2}:[0-5]\d$/.test(time)) return null;
 const minute = Number(time.slice(0,2))*60 + Number(time.slice(-2));
 if (minute<570 || minute>900 || (minute>690 && minute<780)) return null;
 // Separate 11:30 from 13:00 even though the lunch break is compressed.
 return minute<=690 ? minute-570 : minute-659;
}
function sectorPoints(raw) {
 const points = new Map();
 const close = Number(raw?.preclose_px);
 if (!(close > 0) || !Number.isFinite(close)) return points;
 for (const row of raw.trend || []) {
  const index=sessionIndex(row?.[0]),price=row?.[1];
  if (index===null || !(price > 0)) continue;
  const value = (price/close-1)*100;
  if (Number.isFinite(value)) points.set(index, value);
 }
 return new Map([...points].sort(([a],[b])=>a-b));
}
function sectorClock(index) {
 const m=index+(index<=120?570:659);
 return String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');
}
function sectorLine(points,x,y) {
 let previous=-2, path='';
 for (const [index,value] of points) {
  path+=(index===previous+1 && index!==121?'L':'M')+x(index).toFixed(2)+' '+y(value).toFixed(2);
  previous=index;
 }
 return path;
}
function poolEvents(stocks,last) {
 const events=new Map();
 for (const stock of stocks) {
  const m=sessionIndex(stock.limit_time?.slice(0,5));
  if (m===null || m>last) continue;
  if (!events.has(m)) events.set(m,[]);
  events.get(m).push(stock);
 }
 return events;
}

let chartDay=D.date, focusSector=state.theme==='全市场'?null:state.theme;
let chartCursor=null;
const chart=$('[data-chart]'), legend=$('[data-trend-tabs]');
function drawSectorChart() {
 if (chartDay!==D.date) { chartDay=D.date; focusSector=null; chartCursor=null; }
 const bars=D.boards.slice(0,3);
 const extra=D.boards.find(b=>b.name===focusSector && D.trends[b.code]);
 if(extra && !bars.includes(extra)) bars.splice(2,1,extra);
 const chosen=sectorPicker.series();
 const series=chosen||bars.map((b,i)=>({id:b.name,name:b.name,points:sectorPoints(D.trends[b.code]),ink:'var(--series-'+i+')'}));
 const active=series.filter(s=>s.points.size && (!focusSector||focusSector===s.id));
 const scope=$('[data-sector-pool]');
 const traffic=state.theme==='全市场' ?
  '<span>涨停集中</span>'+carriers.slice(0,3).map(([name,n])=>
   '<button data-theme="'+esc(name)+'">'+esc(name)+' <b>'+n+'</b></button>').join('') :
  '<span>名单筛选</span><strong>'+esc(state.theme)+'</strong><button data-reset>回到全市场</button>';
 scope.hidden=!D.stocks.length && state.theme==='全市场';
 const keyLabel=active.length?'<span class="kt-event-key" title="按当前题材名单的涨停时间标记，竞价见时间流">▴ 涨停时点</span>':'';
 if(scope.dataset.traffic!==traffic+keyLabel) {
  scope.dataset.traffic=traffic+keyLabel;
  scope.innerHTML=traffic+keyLabel;
 }
 scope.title=poolCaption()+' · 以涨停名单主归属计数';
 $('[data-compare]').setAttribute('aria-pressed',String(!focusSector));
 $('[data-compare]').textContent=chosen?'自选对照':'强度前三';
 const key=JSON.stringify(series.map(s=>[s.id,s.name,s.ink]));
 if(legend.dataset.names!==key){
  legend.dataset.names=key;
  legend.innerHTML=series.map(s=>'<button data-trend="'+esc(s.id)+'" style="--series:'+s.ink+'" title="单看'+esc(s.name)+'"><span>'+esc(s.name)+'</span><b></b><small></small></button>').join('');
 }
 const buttons=Array.from(legend.children);
 function readout(index) {
  buttons.forEach((btn,i)=>{
   const s=series[i], value=s.points.get(index), n=btn.querySelector('b');
   btn.setAttribute('aria-pressed',String(focusSector===s.id));
   const late=s.last!=null && s.last<index;
   btn.querySelector('small').textContent=(s.hint||(late?'截至':''))+
    (s.last!=null&&(s.hint||late)?' '+sectorClock(s.last):'');
   n.textContent=pct(value);
   n.className=color(value);
  });
  $('[data-chart-time]').textContent=index==null?'—':sectorClock(index);
 }
 if (!active.length) {
  chartCursor=null;
  chart.onpointermove=chart.onpointerleave=chart.onkeydown=chart.onblur=null;
  const selected=series.find(s=>s.id===focusSector);
  const empty=selected?selected.name+' · '+(selected.hint||'暂无分时'):focusSector?focusSector+' 暂无分时':
   chosen&&!chosen.some(s=>s.hint==='补取中')?'当前组合暂无分时':'板块分时待获取';
  chart.innerHTML='<div class="kt-empty">'+esc(empty)+'</div>';
  readout(null);
  return;
 }
 const last=Math.max(...active.flatMap(s=>Array.from(s.points.keys())));
 const events=poolEvents(filtered(),last);
 const end=last<=120?120:241;
 const W=chart.clientWidth||500,H=chart.clientHeight||180;
 const L=48,R=W-20,T=13,B=H-32;
 const values=active.flatMap(s=>Array.from(s.points.values()));
 const lo=Math.min(0,...values),hi=Math.max(0,...values);
 const span=Math.max(.2,hi-lo);
 const x=m=>L+(R-L)*m/end, y=v=>B-(B-T)*(v-lo+.06*span)/(span*1.12);
 const tick=[0];
 for(const v of [hi,lo,(hi+lo)/2]) if(tick.every(t=>Math.abs(y(t)-y(v))>20)) tick.push(v);
 const times=end===120?[0,30,60,90,120]:[0,60,120,181,241];
 chart.innerHTML=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(active.map(s=>s.name).join('、'))} 相对昨收涨幅">
  ${tick.map(t=>`<line x1="${L}" x2="${R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--ui-${t?'line':'edge'})" stroke-dasharray="4 4"/><text x="${L-7}" y="${y(t)+4}" text-anchor="end">${t.toFixed(1)}%</text>`).join('')}
  ${times.filter((_,i)=>W>=400 || i%2===0).map(m=>`<text text-anchor="middle" x="${x(m)}" y="${H-5}">${end>120&&m===120?'11:30 / 13:00':sectorClock(m)}</text>`).join('')}
  ${active.map(s=>`<path d="${sectorLine(s.points,x,y)}" fill="none" stroke="${s.ink}" stroke-width="2" stroke-linejoin="round"/>`).join('')}
  ${[...events.keys()].map(m=>`<polygon points="${x(m)-3},${B+9} ${x(m)},${B+3} ${x(m)+3},${B+9}" fill="var(--ui-up)" data-minute="${m}"/>`).join('')}
  <g data-cursor></g></svg><div class="kt-event-tip" hidden></div>`;
 const cursor=chart.querySelector('[data-cursor]');
 const tip=chart.querySelector('.kt-event-tip');
 function inspect(index) {
  chartCursor=index===null?null:Math.max(0,Math.min(last,index));
  const m=chartCursor??last;
  readout(m);
  const hits=chartCursor===null?null:events.get(m);
  tip.hidden=!hits;
  if (hits) {
   tip.style[m>end/2?'left':'right']='8px';
   tip.style[m>end/2?'right':'left']='auto';
   const tag=D.ladderComplete?'涨停':'待核验';
   tip.textContent=sectorClock(m)+' · '+state.theme+' · '+tag+' '+hits.length+' 只\n'+
    hits.slice(0,3).map(s=>s.name+' · '+s.theme).join('\n')+
    (hits.length>3?'\n更多见涨停时间流':'');
  }
  cursor.innerHTML=(chartCursor===null?'':`<line x1="${x(m)}" x2="${x(m)}" y1="${T}" y2="${B}" stroke="var(--ui-muted)" stroke-dasharray="3 3"/>`)+
   active.filter(s=>s.points.has(m)).map(s=>`<circle cx="${x(m)}" cy="${y(s.points.get(m))}" r="3.7" fill="${s.ink}" stroke="var(--ui-panel)"/>`).join('');
 }
 chart.onpointermove=e=>{
  const rect=chart.getBoundingClientRect(), px=e.clientX-rect.left;
  let index=Math.round((px-L)*end/(R-L));
  if(e.clientY-rect.top>=B && events.size){
   const nearest=[...events.keys()].reduce((a,b)=>Math.abs(x(a)-px)<Math.abs(x(b)-px)?a:b);
   if(Math.abs(x(nearest)-px)<=6) index=nearest;
  }
  inspect(index>last?null:index);
 };
 chart.onpointerleave=chart.onblur=()=>inspect(null);
 chart.onkeydown=e=>{
  if(e.key==='Escape') inspect(null);
  if(e.key==='ArrowLeft'||e.key==='ArrowRight'){
   e.preventDefault();
   inspect((chartCursor??last)+(e.key==='ArrowLeft'?-1:1));
  }
 };
 inspect(chartCursor);
}
