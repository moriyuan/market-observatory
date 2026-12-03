const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function run(file, bindings) {
  vm.runInNewContext(fs.readFileSync(require.resolve(file), 'utf8'), bindings);
}

function events() {
  const listeners = new Map();
  return {
    addEventListener(type, listener) { listeners.set(type, listener); },
    fire(type, values={}) { listeners.get(type)?.({type, ...values}); }
  };
}

test('visible wake signals coalesce, offline and hidden events wait until return', () => {
  const window = events(), document = events(), navigator = {onLine:true};
  let timer, tick, time = 0;
  run('./wake-sync.js', {window, document, navigator, Date:{now:()=>time},
    setTimeout(fn) { timer=fn; return 7; }, clearTimeout() { timer=null; }, setInterval(fn){tick=fn;}});
  const reasons = [];
  const stop = window.observatoryWake.subscribe(reason=>reasons.push(reason));
  document.hidden = true;
  document.fire('visibilitychange'); window.fire('focus');
  assert.equal(timer, undefined);
  document.hidden = false;
  window.fire('pageshow', {persisted:false});
  assert.equal(timer, undefined);
  document.fire('visibilitychange'); document.fire('resume'); window.fire('focus'); timer();
  assert.deepEqual(reasons, ['resume']);
  navigator.onLine=false; window.fire('focus'); navigator.onLine=true;
  window.fire('online'); timer();
  window.fire('pageshow',{persisted:true}); timer();
  time=31*60*1000;tick();timer();
  assert.deepEqual(reasons, ['resume','online','pageshow','clockjump']);
  stop(); window.fire('focus'); timer(); assert.equal(reasons.length,4);
});

function pane() {
  const nodes=new Map();
  return Object.assign(events(), {
    textContent:'', dataset:{}, before(){}, append(){}, setAttribute(){}, remove(){},
    querySelector(key) { if(!nodes.has(key))nodes.set(key,pane());return nodes.get(key); }
  });
}
test('concurrent writes after restart renew once and never replay authorization denials', async () => {
  const window=events(), document=events(), navigator={onLine:true}, writes=[];
  const denied=(stale)=>({status:403, headers:new Headers(stale?{'X-Observatory-Token-Expired':'1'}:{})});
  let count=0, allow=true;
  async function fetch(url,options) {
    assert.equal(options.mode,'same-origin');assert.equal(options.redirect,'error');
    if(url==='./write-session'){
      count++;assert.equal(options.headers['X-Observatory-Handshake'],'1');
      return {ok:true,json:async()=>({token:'renewed'})};
    }
    const token=options.headers.get('X-Preview-Token');
    writes.push([url,token,options.body]);
    if(!allow)return denied(false);
    return token==='renewed'?{status:200}:denied(true);
  }
  run('./wake-sync.js',{window,document,navigator,fetch,Headers,Date,AbortSignal,setInterval(){}});
  const options={method:'POST',headers:{'X-Preview-Token':'previous'},body:'草稿'};
  const result=await Promise.all(['./review/journal','./cores'].map(url=>window.observatoryWake.write(url,options)));
  assert.deepEqual(result.map(r=>r.status),[200,200]);assert.equal(count,1);
  assert.equal(writes.length,4);assert.ok(writes.every(r=>r[2]==='草稿'));
  allow=false;
  assert.equal((await window.observatoryWake.write('./review/journal',options)).status,403);
  assert.equal(count,1);assert.equal(writes.length,5);
});
const turn = () => new Promise(resolve=>setImmediate(resolve));
test('foreground refresh reads change once, detects restarted service and rejects superseded replies', async () => {
  const window=events(), root=pane(), navigator={onLine:true};
  const initial={date:'2026-11-30',market:{SZJS:10},emotion:{highest:1},riseFall:{break_rate:5},stocks:[]};
  let snapshot=initial,instance='A',revision=1,wake,held,hold=false;
  let reads=0,statusReads=0,current=0,max=0;
  const views=[];
  root.dispatchEvent=event=>{if(event.type==='kpl-refresh-data')views.push(event.detail.market.SZJS);};
  window.observatoryWake={subscribe:fn=>wake=fn};
  const document={hidden:false,createElement:pane,getElementById:key=>key==='kpl-today'?root:{textContent:JSON.stringify(initial)}};
  const response=data=>({ok:true,json:async()=>data});
  async function fetch(url,options) {
    if(url==='./storage')return response({});
    if(url==='./live'){
      reads++; return response({instance,revision,data:snapshot});
    }
    assert.equal(url,'./status');statusReads++;current++;max=Math.max(max,current);
    const state={instance,revision,server_day:snapshot.date,job:{state:'idle'},automatic:{interval_seconds:60}};
    try {
      if(hold){
        hold=false;
        await new Promise(resolve=>{held=resolve;});
      }
      return response(state);
    } finally { current--; }
  }
  let next;
  run('./refresh-bridge.js',{document,window,navigator,fetch,Date,AbortSignal,AbortController,
    CustomEvent:class {constructor(type,detail){Object.assign(this,{type},detail);}},
    setTimeout(fn){next=fn;return 1;},clearTimeout(){}});
  await turn();assert.deepEqual(views,[10]);
  wake();await turn();assert.equal(reads,1);
  hold=true;wake();wake();held();await turn();
  assert.equal(reads,1);instance='B';snapshot={...initial,date:'2026-12-01',market:{SZJS:20}};
  next();await turn();
  assert.equal(max,1);assert.equal(reads,2);assert.deepEqual(views,[10,20]);
  document.hidden=true;next();await turn();assert.equal(statusReads,4);
  document.hidden=false;navigator.onLine=false;window.fire('offline');
  assert.match(root.querySelector('[data-refresh-status]').textContent,/离线/);
  navigator.onLine=true;revision=2;snapshot={...snapshot,market:{SZJS:30}};wake();await turn();
  assert.deepEqual(views,[10,20,30]);
  revision++;snapshot={...snapshot,date:'2026-12-02',noData:true,hasMarketData:false,market:{}};
  wake();await turn();assert.deepEqual(views,[10,20,30]);
  assert.match(root.querySelector('.kt-snapshot').textContent,/历史快照 · 2026-12-01/);
  revision++;snapshot={...snapshot,hasMarketData:true,market:{SZJS:40},emotion:{},riseFall:{}};
  wake();await turn();assert.deepEqual(views,[10,20,30,40]);
  assert.match(root.querySelector('.kt-snapshot').textContent,/部分行情/);
});

test('partial-day metric cards distinguish unknown from verified zero',()=>{
  const template=fs.readFileSync(require.resolve('./terminal-template.html'),'utf8');
  const code=template.slice(template.indexOf('function sampled('),template.indexOf('function renderBoards()'));
  const target={},D={date:'2026-12-02',mode:'progressive_refresh',noData:true,hasMarketData:true,market:{SZJS:123},emotion:{},
    riseFall:{},stocks:[],drawdowns:[],sectionStatus:{}};
  const ctx=vm.createContext({D,$:()=>target,nf:v=>v??'—'});
  vm.runInContext(code+'metrics()',ctx);
  assert.match(target.innerHTML,/123/);
  assert.doesNotMatch(target.innerHTML,/NaN|undefined|kt-big kt-down">0</);
  D.sectionStatus.drawdowns={ok:true}; vm.runInContext('metrics()',ctx);
  assert.match(target.innerHTML,/kt-big kt-down">0</);
});

test('tape preserves every timed row and distinguishes filters, cached lists and unknown counts', () => {
  const template = fs.readFileSync(require.resolve('./terminal-template.html'), 'utf8');
  const caption = template.slice(template.indexOf('function poolCaption()'), template.indexOf('function updateTapeRows('));
  const render = template.slice(template.indexOf('function renderTape()'), template.indexOf('function renderDetail()'));
  const fields = new Map();
  function field(key) {
    if (!fields.has(key)) fields.set(key, {setAttribute() {}});
    return fields.get(key);
  }
  const options = ['全部','主板','创业板','北交所'].map(value => ({
    value, parentElement: {querySelector: () => field(value)}
  }));
  const D = {date:'2026-12-01', ladderComplete:true, stocks:[], riseFall:{limit_up:53}};
  for (let i=0; i<53; i++) {
    D.stocks.push({code:String(600000+i), name:'测试股票', theme:'主题', boards:i===52?6:1,
      limit_time:'09:57:21', listing_market:i%2?'创业板':'主板'});
  }
  const ctx = vm.createContext({D, $:field, esc:String, state:{theme:'全市场'},
    root:{querySelectorAll:()=>options}, filtered:()=>D.stocks.slice(),
    updateTapeRows:html=>{field('rows').html=html;}});
  vm.runInContext(caption+render, ctx);
  const selected = field('.kt-tape-markets input:checked');
  function show(market) {
    selected.value = market;
    vm.runInContext('renderTape()',ctx);
    return Array.from(field('rows').html.matchAll(/data-stock="(\d+)"/g), m=>m[1]);
  }
  assert.deepEqual(show('全部'),D.stocks.map(s=>s.code));
  assert.deepEqual(show('创业板'),D.stocks.filter(s=>s.listing_market==='创业板').map(s=>s.code));
  assert.match(field('[data-tape-count]').textContent,/26 只 \/ 名单 53 只/);
  D.stocks = D.stocks.slice(0,15);
  Object.assign(D,{ladderComplete:false,ladderState:'retained',ladderAsOf:'2026-12-01T09:32:02+08:00'});
  show('全部');
  assert.match(field('[data-tape-coverage]').textContent,/上次名单 15 只（09:32:02）.*涨跌统计 53 只/);
  assert.equal(field('北交所').textContent,'—');
  D.stocks = [];
  show('全部');
  assert.equal(field('[data-tape-count]').textContent,'—');
  D.ladderComplete = true;
  show('全部');
  assert.equal(field('北交所').textContent,0);
  assert.match(field('[data-tape-count]').textContent,/显示 0 只/);
});
