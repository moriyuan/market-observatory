(()=>{
  const root=document.getElementById('kpl-today');
  const button=root.querySelector('[data-refresh]');
  const status=root.querySelector('[data-refresh-status]');
  const token='__REFRESH_TOKEN__';
  const cadence=document.createElement('span');cadence.dataset.refreshCadence='';
  cadence.textContent='自动刷新：每1分钟';button.before(cadence);
  let view=JSON.parse(document.getElementById('kpl-today-data').textContent);
  let instance=null, revision=0, busy=false, sending=false, lastJob=null, pollTimer=null, pending=null, lastStorageAt=0;
  const storage=document.createElement('p');
  storage.dataset.storage='';
  root.querySelector('.kt-notes').append(storage);
  async function json(url,options={}){
    const send=options.method==='POST'?(window.observatoryWake?.write||fetch):fetch;
    const response=await send(url,{cache:'no-store',signal:AbortSignal.timeout(4000),...options});
    if(!response.ok)throw new Error(`HTTP ${response.status}`);
    return response.json();
  }
  function show(state){
    cadence.textContent=[state.market_phase,'每'+state.automatic.interval_seconds/60+'分钟',state.automatic.active?'':state.automatic.pause_reason].filter(Boolean).join(' · ');
    const session=root.querySelector('[data-session]');
    if(session)session.textContent=state.market_phase+' · 北京时间';
    const market=view.sectionStatus?.market;
    const successAt=market?.last_success_at || (market?.ok ? market.received_at : null);
    const stale=state.automatic.active && (!successAt || Date.parse(state.server_time)-Date.parse(successAt)>120000);
    const label=view.noData&&!view.hasMarketData?'暂无有效行情':view.date!==state.server_day?'历史快照 · '+view.date:
      view.noData?'当日部分行情 · 待补齐':stale?'概况更新延迟':state.job.state==='running'?'后台逐项更新中':'当日行情';
    root.querySelector('.kt-snapshot').textContent=label+(successAt?' · 概况采集 '+successAt.slice(11,19):'');
    if(state.analysis)root.dispatchEvent(new CustomEvent('kpl-analysis-status',{detail:state.analysis}));
    if(state.analysis_error){const label=root.querySelector('[data-analysis-state]');if(label)label.textContent=state.analysis_error;}
    busy=state.job.state==='running';
    button.disabled=busy||sending;
    button.textContent=busy?'正在后台更新':'手动实时更新';
    button.setAttribute('aria-busy',String(busy));
    const job=state.job;
    if(busy){
      status.textContent=`${job.phase} ${job.completed}/${job.total} · ${(job.elapsed_ms/1000).toFixed(1)} 秒`;
    }else if(job.state==='failed'){
      status.textContent='更新失败，保留当前画面';
    }else if(job.state==='degraded'){
      status.textContent=`部分模块未更新 · ${(job.elapsed_ms/1000).toFixed(1)} 秒`;
    }else if(job.metrics){
      const core=job.metrics.core_ms;
      status.textContent=`${core==null?'主要数据待核验':'主要数据 '+(core/1000).toFixed(2)+' 秒'} · 全轮 ${(job.metrics.total_ms/1000).toFixed(2)} 秒`;
    }else{
      status.textContent=state.automatic.active?'每 1 分钟自动更新':(state.automatic.pause_reason||'自动更新暂停')+' · 可手动更新';
    }
    const existing=root.querySelector('[data-refresh-errors]');
    if(existing)existing.remove();
    if(job.errors?.length){
      const note=document.createElement('p');note.dataset.refreshErrors='';
      note.textContent='本轮未更新模块：'+job.errors.join('；');
      root.querySelector('.kt-notes').append(note);
    }
  }
  async function loadData(state,signal){
    if(state.instance===instance && state.revision===revision)return;
    const result=await json('./live',{signal});
    const d=result.data;
    if(signal.aborted || result.instance!==state.instance || (result.instance===instance&&result.revision<revision))return;
    if(!d?.date||!Array.isArray(d.stocks))return;
    instance=result.instance;
    revision=result.revision;
    // A failed first attempt on a new day has no observations to replace the dated archived view.
    if(d.noData&&!d.hasMarketData&&(!view.noData||view.hasMarketData))return;
    root.dispatchEvent(new CustomEvent('kpl-refresh-data',{detail:d}));
    view=d;
  }
  async function loadStorage(){
    lastStorageAt=Date.now();
    const s=await json('./storage');
    const saved=s.last_backup_utc?new Date(s.last_backup_utc):null;
    const last=saved?saved.toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}):'暂无记录';
    const delayed=saved && Date.now()-saved.getTime()>2*60*60*1000?'（已超过两小时）':'';
    storage.textContent=`历史持续累积 · 已归档 ${s.frames} 轮行情快照 · 最近成功备份（北京时间）${last}${delayed}`;
  }
  button.addEventListener('click',async()=>{
    if(busy||sending)return;
    sending=true;button.disabled=true;button.textContent='正在发起更新';status.textContent='保留当前画面，正在发起后台任务';
    try{
      const selected=root.querySelector('.kt-stock.is-active')?.dataset.stock||null;
      await json('./refresh',{method:'POST',headers:{'Content-Type':'application/json','X-Preview-Token':token},body:JSON.stringify({selected})});
      syncNow();
    }catch(error){busy=false;button.disabled=false;button.textContent='重试更新';status.textContent='更新请求失败，原数据仍可查看';}
    finally{sending=false;}
  });
  async function poll(){
    if(pending||document.hidden||navigator.onLine===false)return;
    const request=new AbortController();
    pending=request;
    const signal=AbortSignal.any([request.signal,AbortSignal.timeout(4000)]);
    try{
      const state=await json('./status',{signal});
      if(signal.aborted)return;
      await loadData(state,signal);
      if(signal.aborted)return;
      show(state);
      if((state.job.state!=='running'&&state.job.id!==lastJob)||Date.now()-lastStorageAt>30000){lastJob=state.job.id;loadStorage().catch(()=>{});}
    }catch(error){
      if(!request.signal.aborted)status.textContent='服务暂未连接 · 保留 '+(view.capturedAt?.slice(0,19).replace('T',' ')||'上次')+' 快照';
    }finally{
      pending=null;
      clearTimeout(pollTimer);
      if(!document.hidden&&navigator.onLine!==false)pollTimer=setTimeout(poll,request.signal.aborted?0:busy?300:2000);
    }
  }
  function syncNow(){
    clearTimeout(pollTimer);
    if(pending)pending.abort();else poll();
  }
  window.observatoryWake?.subscribe(syncNow);
  function offline(){
    pending?.abort();clearTimeout(pollTimer);
    status.textContent='网络离线 · 保留 '+(view.capturedAt?.slice(0,19).replace('T',' ')||'上次')+' 快照';
  }
  window.addEventListener('offline',offline);
  if(navigator.onLine===false)offline();else poll();
})();
