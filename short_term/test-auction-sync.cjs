const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const code = ['market-label.js','auction_sync.js'].map(file =>
  fs.readFileSync(path.join(__dirname,file),'utf8')).join('\n');

const day='2026-12-01';
const initial={day,server_now:day+'T09:24:57+08:00',frames_version:'a',final_version:'',
  mode:'服务端采集',expected_slots:200};

function board({query='',view='process',fixedView,load}){
  const handlers={},calls=[],moves=[],renders=[],paths=[],elements={};
  const currentUrl=new URL('http://localhost/short-term/auction'+query);
  const document={hidden:false,addEventListener:(name,cb)=>{handlers[name]=cb}};
  let timer,wake;
  const c={currentUrl,location:{protocol:'http:',replace:url=>moves.push(url)},window:{
    observatoryWake:{subscribe:f=>{wake=f}},addEventListener:(n,f)=>{handlers[n]=f}},
    document,navigator:{onLine:true},D:{day,status:initial,frames:0},fixedView,view,wakeEpoch:0,
    q:id=>elements[id]||=( {} ),setTimeout:f=>{timer=f;return 1},clearTimeout:()=>{},
    URL,Date,AbortSignal,AbortController,
    fetch:async (url,options)=>{calls.push(url);const body=await load(url,options);return {ok:true,json:async()=>body}},
    updateProcess:async quiet=>{renders.push(quiet);return true},renderResult:result=>renders.push(result),
    renderPaths:sample=>paths.push(sample)};
  vm.runInNewContext(code,c);
  return {document,handlers,calls,moves,renders,paths,run:()=>timer(),wake:()=>wake(),elements};
}
const settle=()=>new Promise(resolve=>setImmediate(resolve));

test('独立竞价分时更新，委买快照缺失时仍刷新且不重复拉取',async()=>{
  const s={...initial,path_version:'paths-v2'};
  const packet={date:day,quoted_count:1,rows:[{code:'600814'}]};
  const b=board({load:url=>url.pathname.endsWith('/paths')?packet:s});
  b.wake();await settle();b.wake();await settle();
  assert.deepEqual(b.paths,[packet]);assert.deepEqual(b.renders,[]);
  assert.equal(b.calls.filter(url=>url.pathname.endsWith('/paths')).length,1);
});

test('跨过撮合切结果，固定过程保持，恢复期间不播旧事件',async()=>{
  const s={...initial,server_now:day+'T09:26:00+08:00',frames_version:'b'};
  const auto=board({load:()=>s});
  auto.wake();await settle();
  assert.equal(auto.moves.length,1);
  const fixed=board({query:'?view=process',fixedView:'process',load:()=>s});
  fixed.wake();await settle();
  assert.equal(fixed.moves.length,0);assert.deepEqual(fixed.renders,[true]);
  fixed.wake();await settle();
  assert.equal(fixed.renders.length,1);
});

test('历史日保留，最终截面晚到只重绘一次',async()=>{
  const s={...initial,server_now:'2026-12-02T10:00:00+08:00',final_version:'confirmed'};
  const data={day,final:{rows:[{code:'000001'}]}};
  const b=board({query:'?day='+day,view:'result',load:url=>url.pathname.endsWith('/data')?data:s});
  b.wake();await settle();b.wake();await settle();
  assert.equal(b.moves.length,0);assert.deepEqual(b.renders,[data]);
  assert.ok(b.calls.every(url=>url.searchParams.get('day')===day));
});

test('跟随今日跨日，落后台的旧响应不能应用',async()=>{
  const next={...initial,day:'2026-12-02',server_now:'2026-12-02T09:16:00+08:00'};
  const pending=[];
  const b=board({load:(url,options)=>new Promise(resolve=>{pending.push({resolve,options})})});
  const old=b.run();
  b.document.hidden=true;b.handlers.visibilitychange();
  assert.ok(pending[0].options.signal.aborted);
  b.document.hidden=false;b.wake();b.wake();
  assert.equal(pending.length,2);
  pending[1].resolve(next);await settle();
  pending[0].resolve({...initial,frames_version:'old'});await old;
  assert.deepEqual(b.renders,[]);
  assert.equal(b.moves.length,1);
});
