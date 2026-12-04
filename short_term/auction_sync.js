if (!D.demo && location.protocol!=='file:') {
  const archive = q('archive-status');
  let loaded=D.status, timer, inflight=null, silent=true, lastCheck=Date.now();
  function note(state) {
    const time = value=>value?value.slice(11,19):'待取得';
    const observed=state.accepted??D.frames;
    const final={ready:'最终截面已核验',invalid:'最终截面校验失败',pending:'最终截面待到'}[state.final_state]||'最终截面待核验';
    const coverage=state.session==='休市'?' · 休市':state.expected_slots?' · 时段目标 '+state.expected_slots+' 帧，已核验 '+observed+' 帧':'';
    archive.textContent=[state.mode+(state.source?' · '+marketLabel(state.source):''),'最近尝试 '+time(state.last_attempt),
      '最后有效 '+time(state.last_success||D.last_frame_at),'上游行情时刻 '+(state.source_time||'未提供'),
      final+(state.final_source?' · '+marketLabel(state.final_source):'')+(state.final_success?' '+time(state.final_success):'')+coverage,
      state.partial_count?'分页未齐 '+state.partial_count+' 轮，最近一轮取得 '+state.last_partial_rows+' 只':'',
      marketLabel(view==='result'?state.final_error:state.last_error)].filter(Boolean).join('　');
  }
  async function get(part,day,signal) {
    const url=new URL(currentUrl);url.pathname=url.pathname.replace(/\/$/,'')+'/'+part;url.hash='';url.search='';
    if(day)url.searchParams.set('day',day);
    const res=await fetch(url,{cache:'no-store',signal:AbortSignal.any([signal,AbortSignal.timeout(12000)])});
    if(!res.ok)throw Error(String(res.status));
    return res.json();
  }
  function delay(state) {
    const today=state?.server_now?.slice(0,10), time=state?.server_now?.slice(11,19);
    if(D.day===today && time>='09:14:00' && time<'09:26:00') return 3000;
    if(D.day===today && time>='09:26:00' && time<'09:30:00') return 5000;
    return 60000;
  }
  async function sync(restoring=false) {
    clearTimeout(timer);
    if(document.hidden || navigator.onLine===false)return;
    if(inflight)return;
    const attempt={controller:new AbortController(),restoring};
    inflight=attempt;
    const signal=attempt.controller.signal;
    const epoch=wakeEpoch, quiet=silent || Date.now()-lastCheck>12000;
    silent=false;
    let interval=5000, navigating=false;
    try {
      const s=await get('status',currentUrl.searchParams.get('day'),signal);
      if(document.hidden || epoch!==wakeEpoch)return;
      const automatic=s.day===s.server_now.slice(0,10)&&s.server_now.slice(11,19)<'09:25:00'?'process':'result';
      if(s.day!==D.day || (!fixedView && automatic!==view)){
        navigating=true;location.replace(currentUrl.href);return;
      }
      if(!loaded || s.frames_version!==loaded.frames_version || (view==='result' && s.final_version!==loaded.final_version)){
        if(view==='process'){
          if(!await updateProcess(quiet,epoch,signal))return;
        }else{
          const data=await get('data',s.day,signal);
          if(document.hidden || epoch!==wakeEpoch || data.day!==D.day)return;
          renderResult(data);
        }
      }
      if(s.path_version && s.path_version!==loaded?.path_version){
        const paths=await get('paths',s.day,signal);
        if(document.hidden || epoch!==wakeEpoch || paths?.date!==D.day)return;
        D.path_observation=paths;
        renderPaths(paths);
      }
      loaded=s;note(s);interval=delay(s);lastCheck=Date.now();
    }catch{
      if(epoch===wakeEpoch)archive.textContent='连接中断，保留上次行情 · '+(D.last_frame_at||D.day)+' · 稍后重试';
    }finally{
      if(inflight===attempt){
        inflight=null;
        if(!navigating&&!document.hidden)timer=setTimeout(sync,interval);
      }
    }
  }
  function invalidate(){
    ++wakeEpoch;silent=true;clearTimeout(timer);
    inflight?.controller.abort();inflight=null;
  }
  function restored(){
    if(inflight?.restoring)return;
    invalidate();
    if(q('new-alerts'))q('new-alerts').textContent='';
    void sync(true);
  }
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden)invalidate();
  });
  window.addEventListener('offline',()=>{
    invalidate();archive.textContent='网络已断开 · 保留已读取的竞价记录';
  });
  if(window.observatoryWake)window.observatoryWake.subscribe(restored);
  else{
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)restored()});
    window.addEventListener('online',restored);
    window.addEventListener('focus',restored);
  }
  if(loaded)note(loaded);
  timer=setTimeout(sync, Math.min(3000,delay(loaded)));
}
