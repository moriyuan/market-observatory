// Included inside the process view, where the stock cards and their formatting live.
const standard = {...D.rules};
const storageKey = 'short-term.auction.rules.v1';
const form = q('rule-editor');
const fields = new Map();
const groups = [
  ['首次入池', '新出现时看当前委买，每股每日最多一次。', [['entry_yuan', '当前委买']]],
  ['单次加单', '比较相邻有效帧，间隔最多 5 秒。', [['single_yuan', '净增'], ['single_pct', '且增幅']]],
  ['累计加单', '观察约 30 秒内分次增加的委买。', [['window_yuan', '净增'], ['window_pct', '且增幅']]],
  ['显著加单', '单次或累计命中后，按同一基准升级。', [['strong_yuan', '净增'], ['strong_pct', '且增幅']]],
  ['加单时最低委买', '同时检查加单后的总额。留空表示不限。', [['min_bid_yuan', '当前委买']]],
  ['冷却与峰值回落', '同股升级可提前提醒。回落须严格超过所填比例。', [['cooldown_seconds', '同股冷却'], ['drop_pct', '峰值回落']]]
];
for (const [title, help, items] of groups) {
  const group = document.createElement('fieldset');
  group.className = 'rulegroup';
  group.innerHTML = '<legend>'+title+'</legend><small>'+help+'</small><div class="rulefields"></div>';
  for (const [key, caption] of items) {
    const label = document.createElement('label');
    const input = document.createElement('input');
    const unit = key.endsWith('_yuan') ? '万元' : key.endsWith('_pct') ? '%' : '秒';
    input.type = 'number';
    input.id = 'rule-'+key;
    input.step = unit==='秒' ? '1' : 'any';
    input.min = '0';
    input.required = key!=='min_bid_yuan';
    if (!input.required) input.placeholder = '不限';
    input.setAttribute('aria-label', title+' '+caption+'（'+unit+'）');
    fields.set(key, input);
    label.append(caption, input, unit);
    group.lastElementChild.append(label);
  }
  q('rule-fields').append(group);
}

let active = {...standard};
let custom = null;
const presets = q('rule-presets');
let busy = false, draftVersion = 0, generation = 0;
let watermark = D.last_frame_at ? Date.parse(D.last_frame_at) : -Infinity;
let persistenceNote = '';
const same = (a,b) => Object.keys(standard).every(key=>a[key]===b[key]);
const status = message => { q('rule-status').textContent = message; };
function validate(key, value) {
  if (!Number.isFinite(value) || value<0 || value>Number.MAX_SAFE_INTEGER)
    throw Error('请输入有效的非负数字');
  if (key==='cooldown_seconds' && !Number.isInteger(value)) throw Error('冷却时间须为整数秒');
  if (key==='drop_pct' && !(value>0 && value<100)) throw Error('峰值回落须大于 0% 且小于 100%');
}
function fill(rules) {
  for (const [key,input] of fields) {
    input.value = key==='min_bid_yuan' && !rules[key] ? '' : rules[key]/(key.endsWith('_yuan')?10000:1);
    input.removeAttribute('aria-invalid');
  }
  showPreset(rules);
}
function showPreset(rules) {
  presets.querySelector('[value="custom"]').disabled = !custom;
  presets.value = same(rules,standard)?'standard':custom && same(rules,custom)?'custom':'';
}
function readDraft() {
  const result = {};
  let firstError;
  for (const [key,input] of fields) {
    input.removeAttribute('aria-invalid');
    try {
      if (input.validity.badInput || (input.required && input.value==='')) throw Error('请填写有效门槛');
      const value = input.value==='' ? 0 : input.valueAsNumber*(key.endsWith('_yuan')?10000:1);
      validate(key, value);
      result[key] = value;
    } catch (error) {
      input.setAttribute('aria-invalid','true');
      firstError ??= input.getAttribute('aria-label')+' · '+error.message;
    }
  }
  if (firstError) throw Error(firstError);
  return result;
}
function draftStatus() {
  try {
    const rules = readDraft();
    showPreset(rules);
    if (same(active,rules)) {status('当前生效'); return;}
    const alwaysStrong = ['single','window'].filter(prefix=>
      rules.strong_yuan<=rules[prefix+'_yuan'] && rules.strong_pct<=rules[prefix+'_pct']);
    status(alwaysStrong.length ? '待应用 · '+alwaysStrong.map(p=>p==='single'?'单次':'累计').join('、')+'命中都会升级为显著' : '待应用 · 可先试算');
  } catch (e) {presets.value='';status(e.message);}
}
function edited() {
  draftVersion++;
  q('rule-diff').hidden = true;
  draftStatus();
}
function summary() {
  const value = n=>(n/10000).toLocaleString('zh-CN',{maximumFractionDigits:8})+'万';
  const pair = key=>value(active[key+'_yuan'])+' / '+active[key+'_pct']+'%';
  q('rule-profile').textContent = same(active,standard)?'标准规则':'我的规则';
  const parts = ['首次 '+value(active.entry_yuan), '单次 '+pair('single'), '累计 '+pair('window'), '显著 '+pair('strong')];
  if (active.min_bid_yuan) parts.push('最低委买 '+value(active.min_bid_yuan));
  if (D.demo || !isToday()) parts.push('按当前规则回放');
  if (persistenceNote) parts.push(persistenceNote);
  q('rule-summary').textContent = parts.join('　·　');
}
function setBusy(value) {
  busy = value;
  for (const group of form.querySelectorAll('fieldset,button,select')) group.disabled = value;
}
function marketClock() {
  return new Date(Date.now()+8*3600000).toISOString();
}
function isToday() { return marketClock().slice(0,10)===D.day; }
async function calculate(rules, compare) {
  const endpoint = new URL(location.href);
  endpoint.pathname = endpoint.pathname.replace(/\/$/,'')+'/rules/replay';
  endpoint.hash = ''; endpoint.search = '';
  endpoint.searchParams.set('day',D.day);
  if (D.demo) endpoint.searchParams.set('demo','true');
  const body = {rules};
  if (compare) body.compare_to = compare;
  const response = await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},
    cache:'no-store',body:JSON.stringify(body),signal:AbortSignal.timeout(30000)});
  if (!response.ok) throw Error('试算服务返回 '+response.status);
  return response.json();
}
function diffView({process,comparison:c}) {
  const box = q('rule-diff');
  box.hidden = false;
  if (!process.frames) {
    box.innerHTML = '<h3>当日没有有效录制</h3><p>暂时无法比较命中，可直接应用规则。</p>'+
      (process.rejected?'<small>未通过校验的记录 '+process.rejected+' 条</small>':'');
    return;
  }
  const display = code=>esc(process.stocks[code]?.name||code)+' '+esc(code);
  const stockLine = (label,codes)=>codes.length?'<p>'+label+'　'+codes.map(display).join('、')+'</p>':'';
  const evidence = (label,e)=>!e?'':'<small>'+label+' · '+esc(e.kind)+' / '+esc(e.level)+'　'+
    (e.before==null?'当帧 '+money(e.after):'基准 '+esc(e.base_time)+'　'+money(e.before)+' → '+money(e.after)+'　'+signed(e.pct))+'</small>';
  const changes = c.changes.map(({before,after})=>{
    const e = after||before;
    const type = !before?'新增':!after?'移除':before.level!==after.level?before.level+' → '+after.level:'比较基准变化';
    return '<details><summary>'+esc(e.time)+'　'+display(e.code)+'　'+esc(e.kind)+' · '+esc(type)+
      '</summary>'+evidence('当前规则',before)+evidence('草稿规则',after)+'</details>';
  }).join('');
  const sessionEnded = D.demo || !isToday() || marketClock().slice(11,19)>='09:25:00';
  const partial = process.gaps || process.partial_opening || process.rejected || (sessionEnded && process.time<'09:25:00')
    ? ' · 录制覆盖不完整' : '';
  box.innerHTML = '<h3>试算差异　<small style="display:inline">截至 '+esc(process.time)+' · '+process.frames+' 帧'+partial+
    '</small></h3><div class="diffcounts"><span>股票 <b>'+c.before_stocks+' → '+c.after_stocks+' 只</b></span><span>提醒 <b>'+
    c.before_events+' → '+c.after_events+' 条</b></span></div>'+stockLine('新增股票',c.added)+stockLine('移出股票',c.removed)+
    (changes||'<p>这段录制的触发记录一致。</p>');
}
async function preview() {
  const version = ++draftVersion;
  q('rule-diff').hidden = true;
  try {
    const draft = readDraft();
    status('正在试算…');
    const response = await calculate(draft,active);
    if (version!==draftVersion) return;
    diffView(response);
    status(same(draft,active)?'当前生效':'试算完成 · 待应用');
  } catch (error) {
    if (version===draftVersion) status('试算未完成 · '+error.message);
  }
}
async function applyRules(rules, remember=true) {
  ++draftVersion; ++generation;
  setBusy(true);
  status('正在应用…');
  q('rule-diff').hidden = true;
  try {
    const {process} = await calculate(rules);
    active = {...process.rules};
    if (!same(active,standard)) custom = {...active};
    // Existing matches are replayed into the cards. Only later observations can announce a new hit.
    watermark = Math.max(Date.parse(process.last_frame_at)||-Infinity, Date.now());
    q('new-alerts').textContent = '';
    renderProcess(process);
    if (remember) {
      try { localStorage.setItem(storageKey,JSON.stringify({active,custom})); persistenceNote=''; }
      catch { persistenceNote='仅本页生效，浏览器无法保存'; }
    }
    fill(active);
    status(process.frames?'当前生效':'当前生效 · 当日暂无录制');
  } catch (error) {
    status('应用失败，可重试 · '+error.message);
    openEditor(true);
  } finally {setBusy(false); summary();}
}
function openEditor(open) {
  form.hidden = !open;
  q('rule-toggle').setAttribute('aria-expanded',String(open));
  q('rule-toggle').textContent = open?'收起设置':'调整规则';
}
q('rule-box').hidden = false;
if (location.hash==='#rule-box') openEditor(true);
q('rule-toggle').onclick = ()=>openEditor(form.hidden);
form.oninput = event=>{if (event.target instanceof HTMLInputElement) edited();};
form.onsubmit = event=>{
  event.preventDefault();
  if (busy) return;
  try {void applyRules(readDraft());} catch (error) {status(error.message);}
};
q('rule-discard').onclick = ()=>{fill(active);edited();};
presets.onchange = ()=>{fill(presets.value==='custom'?custom:standard);edited();};
q('rule-preview').onclick = preview;
fill(active); draftStatus();
try {
  const raw = localStorage.getItem(storageKey);
  if (raw!==null) {
    const stored = JSON.parse(raw);
    const saved = stored.active ?? stored;
    function checked(rules) {
      if (!rules || Object.keys(rules).length!==fields.size) throw Error('invalid rules');
      for (const key of fields.keys()) validate(key,rules[key]);
      return rules;
    }
    checked(saved);
    if (stored.custom) custom = checked(stored.custom);
    showPreset(active);
    if (!same(saved,standard)) {fill(saved);void applyRules(saved,false);}
  }
} catch { persistenceNote='本机规则不可读取，使用标准规则'; }
summary();

// Only the ongoing real session polls. Replay dates and synthetic examples stay still.
if (!D.demo && isToday()) {
  async function poll() {
    const clock = marketClock();
    const time = clock.slice(11,19);
    if (clock.slice(0,10)!==D.day) return;
    if (time<'09:15:00') {
      setTimeout(poll,Math.min(60000,Date.parse(D.day+'T09:15:00+08:00')-Date.now()+10));
      return;
    }
    const version = generation;
    try {
      if (!busy) {
        const {process} = await calculate(active);
        if (version===generation && !busy) {
          const fresh = process.events.filter(e=>Date.parse(e.observed_at)>watermark);
          if (fresh.length) q('new-alerts').textContent = '新提醒　'+fresh.map(e=>
            e.time+' '+(process.stocks[e.code]?.name||e.code)+' · '+name(e)).join('　');
          watermark = Math.max(watermark,Date.parse(process.last_frame_at)||-Infinity);
          renderProcess(process);
        }
      }
    } catch { if(version===generation) q('new-alerts').textContent='更新失败 · 显示上次有效录制'; }
    if (time<'09:25:12') setTimeout(poll,3000);
  }
  if (marketClock().slice(11,19)<'09:25:12') setTimeout(poll,3000);
}
