(()=>{
'use strict';
const root=document.querySelector('#kpl-today'),panel=root.querySelector('.kt-core-panel'),pane=panel.querySelector('[data-recent-pane]');
const $=s=>pane.querySelector(s),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const labels={wind:'风向标',ten:'10日前五',twenty:'20日前五',manual:'人工添加'};
const valid=v=>typeof v==='number'&&Number.isFinite(v),pct=v=>valid(v)?(v>0?'+':'')+v.toFixed(2)+'%':'—',shade=v=>valid(v)?v>0?'rc-up':v<0?'rc-down':'':'';
let data=null,tab='today',removed=false,selected=new Set(),opened=new Set(),busy=false,loading=false,chosen=null,generation=0,timer;
pane.innerHTML=`<div class="rc-tools"><button data-w-add>＋增加</button><button data-w-bulk disabled>删除选中</button><button data-w-removed aria-pressed="false">已移除</button></div>
 <div class="rc-hint" data-w-count role="status">读取三源核心池…</div>
 <div class="rc-tools"><input data-w-filter aria-label="搜索近期核心" placeholder="名称 / 代码"><select data-w-source aria-label="筛选来源"><option value="">全部来源</option>${Object.entries(labels).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select></div>
 <details class="rc-coverage"><summary>来源状态与数据口径</summary><div data-w-status></div></details>
 <div class="rc-toast" data-w-message role="status"></div>
 <div class="rc-scroll" tabindex="0" role="region" aria-label="近期核心股票池，可独立滚动"><table class="rc-table"><thead><tr><th><input type="checkbox" data-w-all aria-label="选择当前筛选全部股票"></th><th data-w-identity>股票 / 来源</th><th>涨跌幅</th><th>10日涨幅</th><th>20日涨幅</th><th>操作</th></tr></thead><tbody data-w-body></tbody></table></div>
 <div class="rc-hint" data-w-quotes></div>`;
const dialog=document.createElement('dialog');dialog.className='rc-dialog';dialog.setAttribute('aria-label','增加近期核心');
dialog.innerHTML=`<h3>增加近期核心</h3><p>输入代码、名称、拼音简写或全拼，选择证券后添加。</p><label>搜索股票<input data-w-query autocomplete="off" maxlength="60" placeholder="例如 北纬 / BWKJ / 002148"></label><div class="rc-search-results" data-w-results></div><p data-w-chosen>尚未选择证券</p><label>备注<textarea data-w-note maxlength="300"></textarea></label><p data-w-feedback role="status"></p><footer><button data-w-cancel>取消</button><button data-w-confirm disabled>添加</button></footer>`;
root.append(dialog);const d=s=>dialog.querySelector(s);
async function api(url,body){
  const send=(body&&window.observatoryWake?.write)||fetch;
  const response=await send(url,body?{signal:AbortSignal.timeout(6000),method:'POST',headers:{'Content-Type':'application/json','X-Preview-Token':'__REFRESH_TOKEN__'},body:JSON.stringify(body)}:{cache:'no-store',signal:AbortSignal.timeout(6000)});
  const result=await response.json();if(!response.ok)throw Error(result.error||'请求未完成');return result;
}
const message=t=>$('[data-w-message]').textContent=t;
function recentOrder(){return StockPoolSort.pool(removed?'recent-removed':'recent-current');}
function rows(){
 if(!data)return [];
 const q=$('[data-w-filter]').value.trim().toLowerCase(),kind=$('[data-w-source]').value;
 const visible=(removed?data.removed:data.rows).filter(r=>(!q||r.name.toLowerCase().includes(q)||r.code.includes(q))&&(!kind||r.sources.some(s=>s.kind===kind)));
 return recentOrder().rows(visible,(r,field)=>field==='change'?r.quote?.change:r[field]);
}
function detail(r){const v=r.detail||{},bars=v.bars||[];return `<tr><td colspan="6" class="rc-details"><p>${r.sources.map(s=>`${esc(s.label)}${s.rank?'第'+s.rank+'名':''} · ${esc(s.day||s.at?.slice(0,10))}`).join('<br>')}</p><p>题材：${esc(r.theme||'未提供')}<br>首次加入：${esc(r.first_seen||'—')}<br>备注：${esc(r.note||'无')}</p><p>${esc(v.message||'展开后后台读取近期日线')} · 已获取 ${bars.length} 个交易日<br>${esc(v.adjustment||'')}</p>${bars.length?`<div class="wc-bars"><table><thead><tr><th>日期</th><th>开</th><th>收</th><th>高</th><th>低</th></tr></thead><tbody>${bars.slice().reverse().map(b=>`<tr><td>${esc(b.day)}</td><td>${b.open}</td><td>${b.close}</td><td>${b.high}</td><td>${b.low}</td></tr>`).join('')}</tbody></table></div>`:''}<p>10/20日列仅展示已获取的区间涨幅；“—”表示未获取，不能当作0。资金、封单等未核验字段不展示。</p></td></tr>`;}
function render(fromSort=false){if(!data)return;const scroll=$('.rc-scroll'),oldTop=scroll.scrollTop,top=scroll.getBoundingClientRect().top,anchor=[...$('[data-w-body]').querySelectorAll('tr[data-row]')].find(n=>n.getBoundingClientRect().bottom>top+1),held=anchor?{code:anchor.dataset.row,offset:anchor.getBoundingClientRect().top-top}:null;
 const order=recentOrder(), identity=$('[data-w-identity]');
 const headingState=JSON.stringify([order.id,order.field,order.direction]);
 if(identity.dataset.poolHeadingState!==headingState){
   identity.dataset.poolHeadingState=headingState;
   identity.innerHTML='股票 / 来源 '+order.reset('来源顺序');
   while(identity.nextElementSibling)identity.nextElementSibling.remove();
   identity.insertAdjacentHTML('afterend',order.header('change','涨跌幅')+order.header('return_10d','10日涨幅')+order.header('return_20d','20日涨幅')+'<th>操作</th>');
 }
 const values=rows();$('[data-w-body]').innerHTML=values.map(r=>`<tr data-row="${r.code}"><td><input type="checkbox" data-w-check="${r.code}" aria-label="选择${esc(r.name)}" ${selected.has(r.code)?'checked':''}></td><td><button data-w-detail="${r.code}" aria-expanded="${opened.has(r.code)}"><strong>${esc(r.name)}</strong><small>${r.market} ${r.code} ▾</small></button>${r.sources.map(s=>`<span class="rc-tag ${s.kind==='manual'?'manual':''}">${esc(s.label)}${s.rank?' #'+s.rank:''}</span>`).join('')}${r.pool_quote?.limit_label?'<small>'+esc(r.pool_quote.limit_label)+'</small>':''}</td><td><strong class="${shade(r.quote?.change)}">${pct(r.quote?.change)}</strong><small>${esc(r.quote_status)}</small><small>${esc(r.quote?.quote_day||'日期未提供')}</small><small>${esc(r.quote?.source_time?.slice(11,19)||'时点未提供')}</small><small>价格 ${valid(r.quote?.price)?r.quote.price.toFixed(2):'—'}</small></td><td><span class="${shade(r.return_10d)}">${pct(r.return_10d)}</span></td><td class="${shade(r.return_20d)}">${pct(r.return_20d)}</td><td>${removed?'':`<button data-track-open="${r.code}" aria-label="追踪${esc(r.name)}">追踪 ↗</button>`}<button data-w-action="${removed?'restore':'remove'}" data-code="${r.code}" ${busy?'disabled':''}>${removed?'恢复':'删除'}</button></td></tr>${opened.has(r.code)?detail(r):''}`).join('')||'<tr><td colspan="6">当前无匹配股票；来源失败时会保留已有快照。</td></tr>';
 const kept=held&&[...$('[data-w-body]').querySelectorAll('tr[data-row]')].find(n=>n.dataset.row===held.code);scroll.scrollTop=fromSort===true?0:kept?scroll.scrollTop+kept.getBoundingClientRect().top-scroll.getBoundingClientRect().top-held.offset:oldTop;
 const c=data.counts;$('[data-w-count]').textContent=`风向标 ${c.wind} · 10日前五 ${c.ten} · 20日前五 ${c.twenty} · 自动并集 ${c.automatic_union} · 人工 ${c.manual} · 已移除 ${c.excluded} · 实际 ${c.shown} 只`;
 panel.querySelector('[data-recent-count]').textContent=c.shown;$('[data-w-removed]').textContent=`已移除 ${c.excluded}`;$('[data-w-removed]').setAttribute('aria-pressed',String(removed));$('[data-w-bulk]').textContent=removed?'恢复选中':'删除选中';$('[data-w-bulk]').disabled=busy||!selected.size;
 const check=$('[data-w-all]');check.checked=!!values.length&&values.every(r=>selected.has(r.code));check.indeterminate=values.some(r=>selected.has(r.code))&&!check.checked;
 const sourceTime=value=>esc(value?.replace('T',' ').slice(0,19)||'未提供');
 $('[data-w-status]').innerHTML=Object.entries(data.sources).map(([k,v])=>
   `<p><b>${labels[k]}</b> · ${v.status?.state==='ready'?'获取成功':'本轮未更新'} · 名单交易日 ${esc(v.packet?.day||'尚未取得')} · ${v.packet?.total??'—'}只<br>检查 ${sourceTime(v.status?.checked_at)} · 最近成功 ${sourceTime(v.packet?.received_at)} · 行情时刻 ${sourceTime(v.packet?.source_time)} ${esc(marketLabel(v.status?.message))}</p>`
 ).join('')+`<p>${esc(marketLabel(data.basis))}</p><p>市场交易日 ${esc(data.market_day)}。来源日期不同于市场交易日或本轮失败时，按旧快照阅读；收盘数据不会标成今日实时。风向标使用已核验801225名单，四分类未单独核验。</p><p>名称目录 ${data.directory?.count||data.directory?.identities||'—'} 只；未命中可输入六位代码核验。人工排除跨日、重启保留。</p>`;
 const failures=Object.values(data.sources).filter(v=>v.status?.state!=='ready'||v.packet?.day!==data.market_day).length;
 if(failures)$('[data-w-count]').textContent+=` · ${failures}路待更新/旧快照`;
 const progress=data.quote_refresh;$('[data-w-quotes]').textContent=`报价 ${progress.completed||0}/${progress.total||0} · 更新 ${progress.updated||0} · 失败 ${progress.failed||0}。名单和报价独立后台刷新，详情点击名称查看。`;
}
let quoteRequest=null, quoteTag=null, loadAgain=false, connectionFailed=false;
async function load(recheck=false){
 if(loading){
   if(recheck){loadAgain=true;quoteRequest.abort();}
   return;
 }
 loading=true;
 const controller=quoteRequest=new AbortController();
 try{
   const response=await fetch('./cores',{cache:'no-store',headers:quoteTag?{'If-None-Match':quoteTag}:{},
     signal:AbortSignal.any([controller.signal,AbortSignal.timeout(6000)])});
   if(controller.signal.aborted)return;
   if(response.status!==304&&!response.ok)throw Error('核心行情连接失败');
   if(connectionFailed){
     message('');connectionFailed=false;
     if(response.status===304&&data)root.dispatchEvent(new CustomEvent('kpl-recent-data',{detail:data}));
   }
   if(response.status===304)return;
   const latest=await response.json();
   if(controller.signal.aborted)return;
   data=latest;quoteTag=response.headers.get('ETag');
   selected=new Set([...selected].filter(c=>(removed?data.removed:data.rows).some(r=>r.code===c)));
   render();root.dispatchEvent(new CustomEvent('kpl-recent-data',{detail:data}));
   if(data.ten_day)root.dispatchEvent(new CustomEvent('kpl-recent-ranking',{detail:data.ten_day}));
 }catch(e){
   if(!controller.signal.aborted){connectionFailed=true;message('核心行情连接中断 · 保留已获取的报价和时点');root.dispatchEvent(new CustomEvent('kpl-recent-error'));}
 }finally{
   loading=false;quoteRequest=null;
   if(loadAgain){loadAgain=false;if(!document.hidden&&navigator.onLine!==false)void load();}
 }
}
function switchTab(next){tab=next;pane.hidden=next!=='recent';panel.querySelector('[data-core-scope]').classList.toggle('rc-hidden',next==='recent');panel.querySelector('.kt-table-scroll').classList.toggle('rc-hidden',next==='recent');panel.querySelector('[data-core-note]').classList.toggle('rc-hidden',next==='recent');panel.querySelectorAll('[data-core-tab]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.coreTab===next)));if(next==='recent')load();}
async function mutate(action,codes,note=''){if(busy)return false;busy=true;render();try{await api('./cores',{action,codes,note});selected.clear();message(action==='remove'?'已移除，刷新不会自动加回。':action==='add'?'已添加，后台正在补齐报价和近期日线。':'已恢复。');await load();return true;}catch(e){message(e.message);d('[data-w-feedback]').textContent=e.message;return false;}finally{busy=false;render();}}
panel.querySelectorAll('[data-core-tab]').forEach(b=>b.onclick=()=>switchTab(b.dataset.coreTab));
pane.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;if(b.hasAttribute('data-w-add')){chosen=null;generation++;d('[data-w-query]').value='';d('[data-w-note]').value='';d('[data-w-results]').innerHTML='';d('[data-w-chosen]').textContent='尚未选择证券';d('[data-w-feedback]').textContent='';d('[data-w-confirm]').disabled=true;dialog.showModal();d('[data-w-query]').focus();}
 if(b.hasAttribute('data-w-removed')){removed=!removed;selected.clear();opened.clear();render();}
 if(b.hasAttribute('data-w-action'))await mutate(b.dataset.wAction,[b.dataset.code]);
 if(b.hasAttribute('data-w-bulk'))await mutate(removed?'restore':'remove',[...selected]);
 if(b.hasAttribute('data-w-detail')){const code=b.dataset.wDetail;if(opened.has(code)){opened.delete(code);render();}else{opened.add(code);render();if(!removed){try{await api('./cores/detail',{code});await load();}catch(e){message(e.message);}}}}
});
pane.addEventListener('stockorderchange',()=>render(true));
pane.addEventListener('change',e=>{const el=e.target;if(el.hasAttribute('data-w-check')){if(el.checked)selected.add(el.dataset.wCheck);else selected.delete(el.dataset.wCheck);}if(el.hasAttribute('data-w-all')){for(const r of rows()){if(el.checked)selected.add(r.code);else selected.delete(r.code);}}render();});$('[data-w-filter]').oninput=render;
d('[data-w-query]').oninput=()=>{clearTimeout(timer);const gen=++generation;chosen=null;d('[data-w-confirm]').disabled=true;d('[data-w-results]').innerHTML='';d('[data-w-chosen]').textContent='尚未选择证券';timer=setTimeout(async()=>{const q=d('[data-w-query]').value.trim();if(!q)return;d('[data-w-feedback]').textContent='查询中…';try{const result=await api('./cores/search?q='+encodeURIComponent(q));if(gen!==generation||!dialog.open)return;d('[data-w-results]').innerHTML=result.rows.map(r=>`<button data-pick="${esc(JSON.stringify(r))}">${esc(r.market)} ${r.code} ${esc(r.name)}${r.excluded?' · 已移除，添加将恢复':r.in_pool?' · 已在池':''}</button>`).join('');d('[data-w-feedback]').textContent=result.rows.length?'请选择准确证券；可用Tab和回车选择。':'没有匹配，可尝试六位代码。';}catch(e){if(gen===generation)d('[data-w-feedback]').textContent=e.message;}},200);};
d('[data-w-results]').onclick=e=>{const b=e.target.closest('[data-pick]');if(!b)return;chosen=JSON.parse(b.dataset.pick);d('[data-w-chosen]').textContent=chosen.name+' '+chosen.code;d('[data-w-confirm]').disabled=false;};
d('[data-w-cancel]').onclick=()=>{generation++;dialog.close();};dialog.addEventListener('cancel',()=>generation++);
d('[data-w-confirm]').onclick=async()=>{if(!chosen||busy)return;d('[data-w-confirm]').disabled=true;const ok=await mutate('add',[chosen.code],d('[data-w-note]').value.trim());if(ok){generation++;dialog.close();}else d('[data-w-confirm]').disabled=false;};
if(new URLSearchParams(location.search).get('core')==='recent')switchTab('recent');
window.observatoryWake?.subscribe(()=>load(true));
function offline(){quoteRequest?.abort();connectionFailed=true;message('网络离线 · 保留已获取的报价和时点');}
window.addEventListener('offline',offline);
if(navigator.onLine===false)offline();else load();
setInterval(()=>{if(!document.hidden&&!dialog.open&&navigator.onLine!==false)load();},5000);
})();
