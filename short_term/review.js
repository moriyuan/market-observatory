'use strict';
const holdings = {
    key: 'holdings', kind: 'holding', label: '持仓', rowsId: 'holdingRows', addId: 'addHolding',
    identity: [['stock', '股票名称', '名称或代码'], ['position', '当前仓位', '如 2 成']],
    details: [['expectation', '明日预期', '预期怎么走，重点观察什么？', 'idea-reason'],
              ['response', '应对计划', '什么情况下，准备怎么做？', 'idea-condition']]
};
const tradeIdeas = {
    key: 'trade_ideas', kind: 'idea', label: '交易机会', rowsId: 'tradeIdeaRows', addId: 'addTradeIdea',
    identity: [['stock', '股票名称', '名称或代码'], ['mode', '适合模式', '如分歧回流'], ['position', '适配仓位', '如 2 成']],
    details: [['reason', '看好逻辑', '为什么关注这只股票？'], ['condition', '参与条件', '出现什么信号才参与？']]
};
const planLists = [holdings, tradeIdeas];
function emptyPlanRow(list) {
    return Object.fromEntries([...list.identity, ...list.details].map(([key]) => [key, '']));
}
function hasPlanText(row) {
    return Object.values(row).some(value => typeof value === 'string' && value.trim());
}
const newWorkspaceKey = () => Array.from(crypto.getRandomValues(new Uint8Array(32)), x => x.toString(16).padStart(2, '0')).join('');
let key, readOnly = false;
try {
    key = localStorage.getItem('observatory-review-key');
    if (!/^[0-9a-f]{64}$/.test(key || '')) {
        key = newWorkspaceKey();
        localStorage.setItem('observatory-review-key',key);
    }
} catch {
    key = newWorkspaceKey();
    readOnly = true;
    $('storageStatus').textContent = '浏览器存储不可用，当前可查看公开行情。允许此站点使用本地存储后可编辑私人复盘。';
    $('workspace').disabled = true;
}
let data, note, rev = 0,
    month = '',
    timer, inFlight = null,
    dirty = false,
    changeSeq = 0,
    loadSeq = 0,
    loading = false;
let publishedPlan = null, planVersion = 0, planEditing = false, planSubmission = null;
let failedSave = null, saveConflict = false;
let followLatest = !new URL(location.href).searchParams.has('day');
let modeFilter = '',
    environmentFilter = '',
    carrierFilter = '',
    themeFilter = '',
    fromFilter = '',
    toFilter = '';
async function api(route, body, signal) {
    if (readOnly && body) throw new Error('当前为只读，请在浏览器中启用此站点的本地存储。');
    const send = body && window.observatoryWake?.write || fetch;
    const response = await send('./review/' + route, {
        method: body ? 'POST' : 'GET',
        cache: 'no-store', signal,
        headers: {
            'Content-Type': 'application/json',
            'X-Review-Key': key,
            ...(body ? {'X-Preview-Token':writeToken} : {})
        },
        body: body ? JSON.stringify(body) : undefined
    });
    const result = await response.json();
    if (!response.ok) {
        const error = new Error(typeof result.detail === 'string' ? result.detail : (result.detail || []).map(x => x.msg).join('；') || '请求失败');
        error.status = response.status;
        throw error;
    }
    return result;
}

function message(value) {
    $('message').textContent = value;
}
const run = fn => async e => {
    try {
        await fn(e);
    } catch (error) {
        message(error.message);
    }
};

function table(columns, rows, empty = '暂无已核验数据', sort) {
    if (!rows.length) return '<p class="empty">' + safe(empty) + '</p>';
    return '<div class="tablebox"><table><thead><tr>' + columns.map(c => typeof sort === 'string' && c === '今日涨幅'
        ? '<th aria-sort="' + sort + '"><button class="column-sort" type="button">今日涨幅 ' + ({ascending:'↑', descending:'↓', none:'↕'})[sort] + '</button></th>'
        : (sort?.[c] || '<th>' + safe(c) + '</th>')).join('') + '</tr></thead><tbody>' +
        rows.map(row => '<tr>' + row.map((v,i) => {
            const value = String(v ?? '—');
            const isMove = /涨幅|净收益/.test(columns[i]) && /^[+-]?[\d,.]+%$/.test(value);
            const cls = isMove ? cycleDirectionClass(Number(value.slice(0,-1).replaceAll(',',''))) : '';
            return '<td' + (cls ? ' class="'+cls+'"' : '') + '>' +
                (cls==='cycle-gain' && !value.startsWith('+') ? '+' : '') + safe(value) + '</td>';
        }).join('') + '</tr>').join('') + '</tbody></table></div>';
}

function modal(title, html) {
    $('drawerTitle').textContent = title;
    $('drawerBody').innerHTML = html;
    if (!$('drawer').open) $('drawer').showModal();
}

function buttons(id, items, selected, group) {
    $(id).innerHTML = items.map(v => {
        const [value, label] = Array.isArray(v) ? v : [v, v];
        const word = group === 'tags' ? judgmentChoices.emotionWord(label,true) : safe(label);
        return '<label><input type="checkbox" data-group="' + group + '" value="' + safe(value) + '" ' + (selected.includes(value) ? 'checked' : '') + '>' + word + '</label>';
    }).join('');
}

function selected(group) {
    return [...$(group).querySelectorAll('input[data-group="' + group + '"]:checked')].map(x => x.value);
}

function defaults(record) {
    const node = {
        start: false,
        confirmed: false,
        carriers_ready: false,
        tags: [],
        carriers: [],
        forms: [],
        leaders: '',
        assessment: '',
        links: {},
        theme_states: {},
        ...(record.node || record.published_node)
    };
    const plan = {
        target: data.next || null,
        confirmed: false,
        market: '',
        themes: '',
        modes: '',
        node_expectation: '',
        market_outlook: '',
        mainlines: [],
        selected_modes: [],
        actions: '',
        comparison: '',
        holdings: [],
        trade_ideas: [],
        ...record.plan
    };
    for (const list of planLists) {
        plan[list.key] = (plan[list.key] || []).map(row => ({...emptyPlanRow(list), ...row}));
    }
    if (!plan.trade_ideas.length) plan.trade_ideas.push(emptyPlanRow(tradeIdeas));
    if (!plan.mainlines.length) plan.mainlines = [blankMainline(), blankMainline()];
    return {
        node,
        plan,
        origins: record.origins || {},
        opportunities: (record.opportunities || []).map(t => {
            const {
                registered,
                environment,
                rule_at,
                trigger_at,
                ...inputs
            } = t;
            return inputs;
        })
    };
}
let pendingDetails;
async function restoreDayDetails(ticket,signal) {
    pendingDetails=ticket;
    await cycleTimeline.restore(signal);
    if (signal?.aborted || ticket!==loadSeq) return;
    await statistics(signal,ticket);
    if (!signal?.aborted && ticket===loadSeq) pendingDetails=null;
}
async function displayDay(result, updateUrl, ticket, signal) {
    const changedDay = data?.day && data.day !== result.day;
    data = result;
    pendingPlanModes.clear();
    judgmentView.switchDay(data.day);
    pendingLatest=false;
    $('content').hidden = !data.day;
    $('followReview').setAttribute('aria-pressed',String(followLatest));
    $('reviewSyncStatus').textContent='';
    if (!data.day) {
        $('openDaily').hidden = true;
        $('asof').textContent = '尚无收盘归档';
        return;
    }
    rev = data.note.rev || 0;
    note = defaults(data.note);
    publishedPlan = data.note.published_plan || (note.plan.confirmed ? structuredClone(note.plan) : null);
    planVersion = data.note.plan_version || 0;
    planEditing = false;
    failedSave = null;
    saveConflict = false;
    dirty = false;
    month = data.day.slice(0, 7);
    $('day').value = data.day;
    if (updateUrl || changedDay) {
        const url = new URL(location.href);
        if (updateUrl) {
            if (followLatest) url.searchParams.delete('day');
            else url.searchParams.set('day', data.day);
        }
        const keepCycle = judgmentView.visible() && data.archives?.some(a =>
            a.start === url.searchParams.get('cycle') && a.start <= data.day && data.day <= a.end);
        if (changedDay && !keepCycle) {
            url.searchParams.delete('cycle');
            url.searchParams.delete('cycleView');
        }
        window.history.replaceState(changedDay && !keepCycle ? {...history.state,cycleLeft:0} : history.state, '', url);
    }
    message('');
    paint();
    const details = restoreDayDetails(ticket,signal);
    if (judgmentView.visible()) {
        // The editor only needs the overview. Charts and statistics can arrive later.
        details.catch(error => { if (ticket === loadSeq) message(error.message); });
    } else await details;
}

async function load(day, updateUrl = true, follow = !day, discardChanges = false) {
    const ticket = ++loadSeq;
    loading = true;
    $('openDaily').disabled = true;
    try {
        clearTimeout(timer);
        while (ticket === loadSeq) {
            if (planSubmission) await planSubmission;
            if (!discardChanges && (dirty || inFlight)) await save();
            const edits = changeSeq;
            const result = await api('data?overview=true' + (day ? '&day=' + encodeURIComponent(day) : ''));
            if (ticket !== loadSeq) return;
            if (edits !== changeSeq || planSubmission || inFlight) {
                discardChanges = false;
                continue;
            }
            followLatest = follow;
            await displayDay(result,updateUrl,ticket);
            return;
        }
    } finally {
        if (ticket === loadSeq) $('openDaily').disabled = loading = false;
    }
}

function changed() {
    dirty = true;
    changeSeq++;
    clearTimeout(timer);
    if (!saveConflict) {
        $('saveStatus').textContent = '待保存';
        timer = setTimeout(run(() => save()), 900);
    }
}
async function submitDaily(edit,node,journal) {
    await save(); // finish any separate plan draft before taking the shared revision
    if (loading || edit.day !== data.day) throw Error('日期已变化，请重新选择复盘日');
    inFlight = cycleBoundary.submit('daily?day='+edit.day, {
        node, journal:{...journal,revision:rev}, boundary:edit.boundary, additions:edit.additions,
        emotion_additions:edit.emotionAdditions
    }).then(r => {
        rev = r.revision;
        note.node = data.note.node = data.note.published_node = r.node;
        data.note.journal = r.journal;
    }).finally(() => inFlight=null);
    await inFlight;
}

async function save(action = 'draft') {
    clearTimeout(timer);
    while (inFlight) await inFlight;
    if (saveConflict) throw new Error('其他页面已保存新版本，请先核对版本。');
    const confirm = action === 'confirm';
    if ((!dirty && !confirm) || !data?.day) return;
    const sequence = changeSeq;
    const body = {
        revision: rev,
        trade_idea_fields_version: 3,
        plan_outlook_version: 2,
        plan_mode_additions: [...pendingPlanModes],
        judgment_additions: {},
        plan_action: action,
        note: structuredClone(note)
    };
    if (confirm) {
        body.note.plan.target = data.next;
        body.note.plan.confirmed = true;
    }
    for (const list of planLists) {
        body.note.plan[list.key] = body.note.plan[list.key].filter(hasPlanText);
    }
    body.note.plan.mainlines = body.note.plan.mainlines.filter(hasPlanText);
    $('saveStatus').textContent = confirm ? '正在提交…' : '正在保存…';
    inFlight = cycleBoundary.submit('note?day=' + data.day, body).then(r => {
        rev = r.revision;
        for (const name of body.plan_mode_additions) pendingPlanModes.delete(name);
        dirty = sequence !== changeSeq;
        failedSave = null;
        $('retryPlanSave').hidden = true;
        if (confirm) {
            publishedPlan = r.published_plan;
            planVersion = r.plan_version;
            note.plan.target = publishedPlan.target;
            note.plan.confirmed = true;
            planEditing = false;
            drawPlan();
        }
        $('saveStatus').textContent = dirty ? '待保存' : '已保存';
        updatePlanControls();
    }).catch(e => {
        dirty = true;
        failedSave = action;
        saveConflict = e.status === 409;
        $('saveStatus').textContent = saveConflict ? '版本冲突，本页输入已保留'
            : (confirm ? '提交失败，输入仍在本页' : '保存失败，输入仍在本页');
        $('retryPlanSave').textContent = saveConflict ? '载入最新版本' : '重试';
        $('retryPlanSave').hidden = false;
        updatePlanControls();
        throw e;
    }).finally(() => inFlight = null);
    await inFlight;
    if (dirty) await save();
    else resumeFollowing();
}

function neighborDay(n) {
    return n < 0 ? data.days.findLast(day => day < data.day) : data.days.find(day => day > data.day);
}
function shift(n) {
    const day = neighborDay(n);
    if (day) return load(day);
}

function number(label, value, cls) {
    return '<div><small>' + safe(label) + '</small><b class="' + cls + '">' + safe(value) + '</b></div>';
}

function paintMarket(keepTiers=false) {
    const openTiers = new Map();
    if (keepTiers) for (const group of $('tiers').querySelectorAll('[data-level]')) {
        const box=group.querySelector('.tablebox');
        openTiers.set(group.dataset.level,{open:group.open, sort:group.querySelector('th[aria-sort]')?.getAttribute('aria-sort') || 'none',
            x:box?.scrollLeft || 0,y:box?.scrollTop || 0,focus:group.contains(document.activeElement) && document.activeElement.matches('.column-sort')});
    }
    const f = data.fact,
        s = data.score,
        last = data.series.find(x => x.day === data.day) || {};
    $('asof').textContent = data.day + '　' + (f.source || s.source || '行情待补') + '　' + (f.at ? '观察时间 ' + f.at.slice(11, 19) : '历史归档');
    $('prev').disabled = !neighborDay(-1);
    $('next').disabled = !neighborDay(1);

    function scoreValue(k, max) {
        const covered = s.subs?.[k]?.length || 0;
        const values = data.series.slice(-60).filter(r => r[k] != null && r.version === s.version && r[k + '_n'] === covered).map(r => r[k]);
        const rank = values.length >= 2 ? '高于 ' + num(100 * values.filter(v => v < s[k]).length / values.length, '%') + ' · ' + values.length + ' 个可比日' : '可比样本不足';
        return '<div class="score-reading">'+number((k === 'ice' ? '冰点' : '高潮') + ' / ' + max, num(s[k]), k === 'ice' ? 'blue' : 'warm') + '<small>' + covered + '/' + (k === 'ice' ? 8 : 10) + ' 维<br>' + safe(rank) + '</small></div>';
    }
    $('scores').innerHTML = scoreValue('ice', 24) + scoreValue('climax', 29);
    $('dims').innerHTML = reviewCharts.scoreDetail(data.day, s);
    const gainReading = (days, stock) => {
        const value = stock?.['return_' + days + 'd'];
        return number(days+' 日榜首 · '+(stock?.name || '待补'), reviewDesk.move(value), cycleDirectionClass(value));
    };
    $('heights').innerHTML = number('最高连板', num(last.boards, '板'), 'mint') +
        gainReading(10,last.ten) + gainReading(20,last.twenty);
    reviewCharts.draw(data);
    const sources = [...new Set([last.ten,last.twenty].filter(Boolean).map(r=>r.source || '开盘啦区间榜'))];
    $('leaders').textContent = '最高板　' + (last.leaders?.join('、') || '—') +
        (sources.length ? '　·　区间榜来源　' + sources.join(' / ') : '　·　区间榜待补');
    $('scope').textContent = f.complete ? '涨停池核验 ' + data.count + ' 只'
        : Number.isInteger(f.limit_up) && data.count < f.limit_up
            ? '收盘名单已取得 ' + data.count + ' / ' + f.limit_up + ' 只' : '收盘名单待核验';
    $('breadth').innerHTML = reviewDesk.breadth(f);
    $('themeBasis').textContent = f.complete ? '收盘涨停池' : '名单未全 · 暂列';
    $('themes').innerHTML = reviewDesk.ranking(data.themes);
    $('dropped').textContent = data.dropped.length ? '昨日前三今日退出　' + data.dropped.map(t => t.name + '（昨日 ' + t.count + ' 只）').join('、') : '';
    $('tiers').innerHTML = data.tiers.length ? data.tiers.map((t,i) => '<details data-tier="' + i + '" data-level="' + safe(t.level) + '">' + reviewDesk.tier(t) + '<div class="tier-rows">' + tierTable(t.rows,openTiers.get(String(t.level))?.sort || 'none') + '</div></details>').join('') : '<p class="empty">上一交易日完整梯队待补。</p>';
    for (const group of $('tiers').querySelectorAll('[data-level]')) {
        const saved=openTiers.get(group.dataset.level);
        if (!saved) continue;
        group.open=saved.open;
        group.querySelector('.tablebox')?.scrollTo(saved.x,saved.y);
        if (saved.focus) group.querySelector('.column-sort')?.focus({preventScroll:true});
    }
    if (readOnly) for (const el of $('themes').querySelectorAll('[data-source],[data-to-plan]')) el.disabled=true;
}

function paint() {
    paintMarket();
    cycleTimeline.draw(data);
    $('calendarAction').textContent = readOnly ? '点日期查看当日复盘' : '点日期查看或填写当日复盘';
    drawCalendar();
    findCalendar();
    drawEditor();
    drawTrades();
    if (readOnly) for (const el of document.querySelectorAll(
        '#markCycle,#start,#custom,#addCarrier,#lead,#assessment,#confirmNode,#newTrade,' +
        '#editPlan,#confirmPlan,#planOpportunity,#tags input,#forms input,#carriers input,#themeStates select,#plan textarea'
    )) el.disabled=true;
}

function drawCalendar() {
    $('month').textContent = month;
    const today = new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Shanghai'});
    const cycleFor = calendarCycleLookup(data.archives, data.sessions, today);
    const visibleCycles = new Set();
    const [y, m] = month.split('-').map(Number), n = new Date(y, m, 0).getDate(), offset = (new Date(y, m - 1, 1).getDay() + 6) % 7;
    const cells = ['一', '二', '三', '四', '五', '六', '日'].map(v => '<span>' + v + '</span>');
    for (let i = 0; i < offset; i++) cells.push('<span></span>');
    for (let i = 1; i <= n; i++) {
        const d = month + '-' + String(i).padStart(2, '0'),
            entry = data.calendar[d]?.confirmed ? data.calendar[d] : null;
        const available = data.days.includes(d) || data.sessions.includes(d) && d <= today;
        const cycle = cycleFor(d), start = cycle?.start === d;
        const node = cycleBoundary.info(cycle,d);
        const status = calendarStatus(entry?.tags);
        if (cycle) visibleCycles.add(cycle);
        const words = [...(entry?.tags || []), ...(entry?.carriers || [])];
        if (cycle) words.unshift(node.title);
        if (entry) words.push('已确认');
        if (cycle) words.unshift('所属周期 ' + cycle.start + (cycle.end ? ' 至 ' + cycle.end : ' 起'));
        words.unshift(d, available ? (entry || readOnly ? '查看当日复盘' : '填写当日复盘') : (d > today ? '日期未到' : '无可核验交易日记录'));
        cells.push('<button data-day="' + d + '" class="' + (start ? 'node ' : '') + (d === data.day ? 'today' : '') + '"' +
            (cycle ? ' style="--cycle-bg:' + cycle.tone + '" data-cycle-start="' + safe(cycle.start) + '"' : '') +
            (d === data.day ? ' aria-current="date"' : '') + (available ? '' : ' disabled') +
            ' aria-label="' + safe(words.join(' · ')) + '" title="' + safe(words.join(' · ')) + '"><span class="cal-date"><span>' + i +
            (entry ? '<i>●</i>' : '') + '</span>' + cycleBoundary.badge(node,true) + '</span>' +
            '<small class="calendar-status"><span>' + safe(status.first) + '</span>' +
            (status.remaining ? '<span class="calendar-status-more">+' + status.remaining + '</span>' : '') + '</small></button>');
    }
    $('calendar').innerHTML = '<div class="cal">' + cells.join('') + '</div>';
    $('calendarCycles').innerHTML = [...visibleCycles].map(cycle => {
        const label = cycle.start.slice(0,4) === month.slice(0,4) ? cycle.start.slice(5) : cycle.start;
        return '<span style="--cycle-bg:' + cycle.tone + '">' + safe(label.replaceAll('-','/')) + ' 周期</span>';
    }).join('');
}

function moveMonth(delta) {
    const [y, m] = month.split('-').map(Number), v = new Date(y, m - 1 + delta, 1);
    month = v.getFullYear() + '-' + String(v.getMonth() + 1).padStart(2, '0');
    drawCalendar();
}
$('chartRange').onchange = () => {
    if (data) paintMarket(true);
};
$('chartLabels').onchange = () => {
    if (data) reviewCharts.draw(data);
};

function findCalendar() {
    const words = $('searchCalendar').value.trim().split(/\s+/u).filter(Boolean);
    if (!words.length) { $('calendarResults').innerHTML = ''; return; }
    const cycleFor = calendarCycleLookup(data.archives,data.sessions,new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Shanghai'}));
    const dates = new Set(Object.keys(data.calendar));
    for (const a of data.archives) {
        dates.add(a.start);
        for (const p of a.phase_nodes || []) if (p.day) dates.add(p.day);
    }
    $('calendarResults').innerHTML = [...dates].sort().reverse().map(d => {
        const n = data.calendar[d]?.confirmed ? data.calendar[d] : {};
        const node = cycleBoundary.info(cycleFor(d),d);
        if (!n.confirmed && !node.level) return '';
        const text = [d, node.title, ['','一级节点 大节点','二级节点'][node.level],
            node.level === 2 ? '段'+node.index : '', ...(n.tags || []), ...(n.carriers || []),
            ...(n.forms || []), n.leaders, ...Object.values(n.links || {})].join(' ');
        return words.every(w => text.includes(w)) ? '<button data-day="' + safe(d) + '">' + safe(d) +
            (node.level ? ' · ' + safe(node.title) : '') + '</button>' : '';
    }).join('') || '没有匹配的节点或日评';
}
$('searchCalendar').oninput = findCalendar;
$('calendarResults').onclick = run(e => {
    if (e.target.dataset.day) return judgmentView.open(e.target.dataset.day);
});

function drawTagLinks() {
    const n = judgmentView.node;
    $('tagLinks').innerHTML = n.tags.map(t => '<label>' + safe(t) + ' · 关联题材／形式／龙头<input data-tag-link="' + safe(t) + '" value="' + safe(n.links[t] || '') + '"></label>').join('');
}

let refillActive = false;
let rangeTimer;
function poolClosed() {
    const now = new Date().toLocaleString('sv-SE',{timeZone:'Asia/Shanghai'});
    return now >= data.day + ' 15:00:00' && Object.keys(data.fact).length > 0;
}
function scheduleNodeRange() {
    clearTimeout(rangeTimer);
    if (!data?.nodeRangePending || poolRange.current?.mode !== 'Node' || readOnly || !poolClosed() || refillActive) return;
    const model = data;
    rangeTimer = setTimeout(() => {
        const rect = $('nodePool').getBoundingClientRect();
        if (data === model && data.nodeRangePending && poolRange.current.mode === 'Node' && !refillActive &&
            rect.top < innerHeight && rect.bottom > 0) refillPool(true);
    },300);
}
new IntersectionObserver(scheduleNodeRange).observe($('nodePool'));
function drawPool() {
    const start = data.nodeDays[0], range = poolRange.render();
    const isNode = range.mode === 'Node';
    const members = isNode ? data.members : data.members.map(r => ({
        ...r, return_node:range.values?.[r.code] ?? null
    }));
    const meta = [start ? '节点日 ' + start : '尚无周期起点', '观察日 ' + data.day];
    const fields = ['change','return_node','return_10d','return_20d'];
    const labels = ['观察日涨幅',isNode ? '节点区间涨幅' : '区间涨幅','10日涨幅','20日涨幅'];
    const rangeHint = range.begin + ' → ' + range.end + ' · 开盘啦区间榜原值，复权口径未披露';
    const closed = poolClosed();
    if (data.members.length) {
        const count = fields.map(f => members.filter(r => Number.isFinite(r[f])).length);
        meta.push('全池 ' + data.members.length + ' 只', '有报价　当日 ' + count[0] + ' · 区间 ' + count[1] +
            ' · 10日\u00a0' + count[2] + ' · 20日\u00a0' + count[3]);
        if (!closed) meta.push('区间待收盘归档');
    }
    if (start && !data.nodeComplete) meta.push('名单待补');
    $('poolMeta').innerHTML = meta.map(value => '<span>' + safe(value) + '</span>').join('');
    const pool = StockPoolSort.pool('node-pool', 'change');
    const rows = pool.rows(members);
    const empty = !start ? '确认周期起点后展示该日涨停股。' :
        data.nodeComplete ? '节点日无涨停股。' : '节点日涨停股名单待补。';
    const panel = $('nodePool'), left = panel.querySelector('.tablebox')?.scrollLeft || 0;
    panel.innerHTML = table(['股票', '代码', '节点日题材', ...labels],
        rows.map(r => [r.name, r.code, r.theme, ...fields.map(f =>
            Number.isFinite(r[f]) ? (r[f] > 0 ? '+' : '') + pct(r[f]) : '—')]),
        empty, Object.fromEntries(fields.map((f,i) => [labels[i],pool.header(f,labels[i])])));
    const rangeButton = panel.querySelector('[data-sort-field="return_node"]');
    if (rangeButton) rangeButton.title += ' · ' + rangeHint;
    panel.querySelectorAll('tbody tr').forEach((tr, i) => {
        const row = rows[i];
        fields.forEach((field, j) => {
            const cell = tr.cells[j+3];
            if (field === 'return_node') {
                cell.title = rangeHint + (Number.isFinite(row[field]) ? '' : ' · 暂无区间报价');
                return;
            }
            if (!Number.isFinite(row[field])) { cell.title = '该观察日暂无已核验数据'; return; }
            cell.className = cycleDirectionClass(row[field]);
            if (j) cell.title = '截至 ' + data.day + '，近' + (field === 'return_10d' ? 10 : 20) + '个交易日 · ' +
                (row.tdx_fields?.includes(field) ? '通达信日线' : '开盘啦区间榜，复权口径未披露');
        });
    });
    if (left && rows.length) panel.querySelector('.tablebox').scrollLeft = left;
    $('fillQuotes').disabled = readOnly || !closed || !data.members.length || refillActive;
    $('poolStatus').textContent = range.queued ? '等待查询所选区间…' : range.status || '';
}
$('nodePool').addEventListener('stockorderchange', drawPool);
$('fillQuotes').onclick = () => refillPool(false);
async function refillPool(rangeOnly) {
    const {day} = data, start = data.nodeDays[0], range = poolRange.current;
    if (!start || refillActive || readOnly || !poolClosed()) return;
    const {begin,end} = range;
    const scope = rangeOnly ? 'range' : 'all';
    const params = new URLSearchParams({day,start,scope});
    if (range.mode === 'Node') data.nodeRangePending = false;
    else { params.set('begin', begin); params.set('end', end); }
    range.queued = false;
    refillActive = true;
    range.status = rangeOnly ? '正在读取开盘啦区间涨幅…' : '正在核对全池报价…';
    const top = () => $('nodePool').querySelector('.tablebox')?.scrollTop || 0;
    const y = top();
    drawPool();
    if (rangeOnly && y) $('nodePool').querySelector('.tablebox').scrollTop = y;
    try {
        const r = await api('node-quotes?' + params, {});
        if (range !== poolRange.current || data.day !== day || data.nodeDays[0] !== start) return;
        if (r.day !== day || r.start !== start || r.begin !== begin || r.end !== end) {
            throw new Error('返回的区间与所选日期不一致，请重试');
        }
        if (!rangeOnly) data.members = r.members;
        if (range.mode === 'Node') {
            for (const row of data.members) row.return_node = r.values[row.code] ?? null;
            data.nodeRangePending = false;
        } else range.values = r.values;
        range.status = r.warnings.join('。') || (rangeOnly ? '' : '已核对四列涨幅，缺失项显示「—」。');
    } catch (err) { range.status = err.message; }
    finally {
        refillActive = false;
        if (data.day) {
            const offset = top();
            drawPool();
            if (offset) $('nodePool').querySelector('.tablebox')?.scrollTo({top:offset});
            if (poolRange.current.queued) refillPool(true);
            else if (range !== poolRange.current) scheduleNodeRange();
        }
    }
}

function drawJudgmentEditor() {
    const n = judgmentView.node;
    $('custom').value = '';
    $('start').checked = n.start;
    judgmentChoices.drawEmotions();
    judgmentChoices.drawForms();
    cycleTimeline.editor(data, n);
    drawTagLinks();
    $('assessment').value = n.assessment;
    $('lead').value = n.leaders;
}

function drawEditor() {
    judgmentView.render();
    drawPool();
    scheduleNodeRange();
    drawPlan();
    $('saveStatus').textContent = rev ? '已保存' : '';
    $('retryPlanSave').hidden = true;
}

function updatePlanControls() {
    const target = planEditing ? data.next : publishedPlan?.target || data.next;
    $('planMeta').textContent = data.day + ' 制定 → ' +
        (target ? target + ' 执行' : '执行日待核验，可先保存草稿');
    $('planState').dataset.status = planEditing || publishedPlan && !note.plan.confirmed ? 'draft' : publishedPlan ? 'confirmed' : 'empty';
    $('planState').textContent = readOnly ? '只读 · 请允许浏览器使用本地存储' : planEditing ? '编辑中' : !publishedPlan ? '未提交'
        : (note.plan.confirmed ? '已确认' : '已确认 · 有修改草稿');
    $('history').textContent = planVersion ? '计划历史 · V' + planVersion : '计划历史';
    $('history').setAttribute('aria-label', '查看已提交计划，共 ' + planVersion + ' 个版本');
    $('editPlan').disabled = readOnly || !!planSubmission;
    $('editPlan').hidden = planEditing;
    $('leavePlan').hidden = !planEditing;
    $('leavePlan').disabled = !!planSubmission;
    $('planEditor').hidden = !planEditing;
    $('planEditor').inert = readOnly || !!planSubmission;
    $('publishedPlan').hidden = planEditing;
    $('confirmPlan').textContent = publishedPlan ? '提交修改' : '提交计划';
    $('confirmPlan').disabled = readOnly || !data.next || !!planSubmission || saveConflict;
    const hint = readOnly ? '浏览器存储不可用，请允许本站使用本地存储后再提交。'
        : saveConflict ? '另一处已保存修改，请先核对最新版本。'
        : !data.next ? '下一交易日尚待核验，可先保存草稿。' : '';
    $('planSubmitHint').textContent = hint;
    $('planSubmitHint').hidden = !hint;
    $('planOpportunity').disabled = readOnly || !data.next;
    $('planOpportunity').title = data.next ? '登记 ' + data.next + ' 的机会' : '目标交易日待核验';
}

function drawPlan() {
    updatePlanControls();
    const holdingEditor = $('holdingTitle').parentElement;
    if (!planEditing) {
        holdingEditor.removeAttribute('id');
        $('publishedPlan').innerHTML = publishedPlan ? planReading(publishedPlan, true)
            : '<p id="holdingPlans" class="empty">尚未提交计划</p>';
        return;
    }
    $('publishedPlan').replaceChildren();
    holdingEditor.id = 'holdingPlans';
    $('plan').innerHTML = planOutlook(note.plan, true);
    if (note.plan.actions) {
        $('plan').insertAdjacentHTML('beforeend','<label class="plan-note legacy-plan"><span>原有交易机会及操作思路</span><textarea id="legacyPlanActions" maxlength="6000" rows="1" data-plan="actions">\n' + safe(note.plan.actions) + '</textarea></label>');
    }
    for (const list of planLists) {
        drawPlanRows(list);
        $(list.addId).disabled = readOnly;
    }
    fitPlanTextareas($('plan'));
}

// Browsers with native field sizing also handle wrapping when the viewport changes.
const nativeFieldSizing = CSS.supports('field-sizing', 'content');
function fitPlanTextarea(field) {
    if (nativeFieldSizing || !field.matches('textarea')) return;
    field.style.height = 'auto';
    const border = field.offsetHeight - field.clientHeight;
    field.style.height = (field.scrollHeight + border) + 'px';
}
function fitPlanTextareas(container) {
    if (!nativeFieldSizing) container.querySelectorAll('textarea').forEach(fitPlanTextarea);
}
if (!nativeFieldSizing) window.addEventListener('resize', () => fitPlanTextareas($('nextPlan')));

function planRowContent(list, row, editing, removeButton = '', historical = false) {
    function renderField([key, label, hint, tone], detail) {
        if (!editing && !row[key]?.trim()) return '';
        const cls = (detail ? 'idea-detail' : 'idea-meta') + ' idea-' + key + (tone ? ' ' + tone : '');
        const title = '<span>' + (historical && key === 'expectation' ? '持仓预期' : label) + '</span>';
        const value = safe(row[key]);
        if (!editing) return '<div class="' + cls + '">' + title + '<strong>' + value + '</strong></div>';
        const attrs = ' data-' + list.kind + '-field="' + key + '" placeholder="' + hint + '"' + (readOnly ? ' disabled' : '');
        const control = detail ? '<textarea' + attrs + ' rows="1" maxlength="6000">\n' + value + '</textarea>'
            : '<input' + attrs + ' type="text" maxlength="150" value="' + value + '">';
        return '<label class="' + cls + '">' + title + control + '</label>';
    }
    const identity = list.identity.map(field => renderField(field, false)).join('');
    const details = list.details.map(field => renderField(field, true)).join('');
    return (identity ? '<div class="idea-identity">' + identity + '</div>' : '') +
        (details ? '<div class="idea-details">' + details + '</div>' : '') + removeButton;
}

function drawPlanRows(list) {
    const rows = note.plan[list.key], container = $(list.rowsId);
    container.innerHTML = rows.map((row, index) => {
        const removeButton = '<button type="button" class="remove-idea" data-remove-' + list.kind + ' aria-label="删除第 ' +
            (index + 1) + ' 条' + list.label + '"' + (readOnly ? ' disabled' : '') + '>删除</button>';
        return '<div class="trade-idea-row ' + list.kind + '-row" role="group" aria-label="' + list.label + ' ' +
            (index + 1) + '" data-' + list.kind + '-index="' + index + '">' +
            planRowContent(list, row, true, removeButton) + '</div>';
    }).join('');
    fitPlanTextareas(container);
}

function readPlanRows(list, plan, heading, currentHoldings = false) {
    const rows = (plan[list.key] || []).filter(hasPlanText);
    const cards = rows.map(row =>
        '<div class="prior-idea ' + list.kind + '-row">' + planRowContent(list, row, false, '', !currentHoldings) + '</div>').join('');
    if (currentHoldings) {
        const empty = '<p class="holding-empty">这份计划尚未填写持仓预案。' +
            (readOnly ? '' : '点击「编辑计划」即可添加持仓。') + '</p>';
        return '<div id="holdingPlans" class="holding-reading" role="group" aria-labelledby="publishedHoldingTitle">' +
            '<h3 id="publishedHoldingTitle" class="plan-heading holding-heading">' + heading + '</h3>' + (cards || empty) + '</div>';
    }
    return cards ? '<h4 class="' + list.kind + '-heading">' + heading + '</h4>' + cards : '';
}

function planReading(plan, current = false) {
    const text = planOutlook(plan, false, !current);
    const legacy = plan.actions ? '<div class="plan-note legacy-plan"><span>原有交易机会及操作思路</span><p>' + safe(plan.actions) + '</p></div>' : '';
    return '<div class="plan-outlook">' + text + '</div>' + readPlanRows(holdings, plan, '现有持仓预案', current) + legacy +
        readPlanRows(tradeIdeas, plan, '计划中的交易机会');
}

function openPlanEditor() {
    if (readOnly || planSubmission) return false;
    if (!planEditing) {
        planEditing = true;
        drawPlan();
    }
    return true;
}

const planHeader = $('nextPlan').querySelector('header');
function updatePlanHeaderHeight() {
    $('nextPlan').style.setProperty('--plan-header-height', planHeader.offsetHeight + 'px');
}
new ResizeObserver(updatePlanHeaderHeight).observe(planHeader);

$('leavePlan').onclick = run(async () => {
    await save();
    planEditing = false;
    drawPlan();
    $('editPlan').focus({preventScroll:true});
});
$('editPlan').onclick = () => {
    const holdingBounds = $('holdingPlans').getBoundingClientRect();
    const headerBottom = planHeader.getBoundingClientRect().bottom;
    const atHoldings = location.hash === '#holdingPlans' &&
        holdingBounds.top <= headerBottom + 24 && holdingBounds.bottom > headerBottom;
    if (!openPlanEditor()) return;
    const field = atHoldings ? $('holdingRows').querySelector('input') || $('addHolding')
        : $('plan').querySelector('textarea');
    field.focus();
    if (field.getBoundingClientRect().top < planHeader.getBoundingClientRect().bottom) {
        field.scrollIntoView({block: 'start'});
    }
};

function planChanged() {
    note.plan.confirmed = false;
    updatePlanControls();
    changed();
}

for (const list of planLists) {
    const container = $(list.rowsId), add = $(list.addId);
    const indexAttr = 'data-' + list.kind + '-index';
    container.oninput = e => {
        const field = e.target.getAttribute('data-' + list.kind + '-field');
        const row = e.target.closest('[' + indexAttr + ']');
        if (readOnly || !planEditing || planSubmission || !row || !field) return;
        note.plan[list.key][Number(row.getAttribute(indexAttr))][field] = e.target.value;
        fitPlanTextarea(e.target);
        planChanged();
    };
    add.onclick = () => {
        if (readOnly || !planEditing || planSubmission) return;
        note.plan[list.key].push(emptyPlanRow(list));
        drawPlanRows(list);
        container.lastElementChild.querySelector('input').focus();
        planChanged();
    };
    container.onclick = e => {
        const button = e.target.closest('[data-remove-' + list.kind + ']');
        if (readOnly || !planEditing || planSubmission || !button) return;
        const index = Number(button.closest('[' + indexAttr + ']').getAttribute(indexAttr));
        const rows = note.plan[list.key];
        const stock = rows[index].stock.trim();
        if (hasPlanText(rows[index]) && !window.confirm('删除第 ' + (index + 1) + ' 条' + list.label +
                (stock ? '（' + stock + '）' : '') + '？')) return;
        rows.splice(index, 1);
        if (list === tradeIdeas && !rows.length) rows.push(emptyPlanRow(list));
        drawPlanRows(list);
        const nextField = container.children[Math.min(index, rows.length - 1)]?.querySelector('input');
        (nextField || add).focus();
        planChanged();
    };
}

function refreshNode() {
    judgmentView.changed();
}
$('tags').onchange = event => {
    if (event.target.checked && judgmentView.node.tags.length >= 100) {
        event.target.checked = false;
        $('choiceStatus').textContent = '每天最多勾选 100 种当日状态';
        return;
    }
    const checked = new Set(selected('tags'));
    const retained = judgmentView.node.tags.filter(name => checked.delete(name));
    judgmentView.node.tags = [...retained, ...checked];
    drawTagLinks();
    refreshNode();
};
$('forms').onchange = event => {
    if (event.target.checked && judgmentView.node.forms.length >= 100) {
        event.target.checked = false;
        $('choiceStatus').textContent = '每天最多勾选 100 种形式';
        return;
    }
    judgmentView.node.forms = selected('forms');
    refreshNode();
};

function changeCarriers(event) {
    if (readOnly || !event.target.matches('[data-group="carriers"]')) return;
    const name = event.target.value;
    judgmentView.node.carriers = [...new Set(selected('carriers'))];
    judgmentView.node.carriers_ready = false;
    cycleTimeline.editor(data, judgmentView.node);
    const field = $('carriers').querySelector('input[value="' + CSS.escape(name) + '"]');
    (field || $('custom')).focus({preventScroll: true});
    refreshNode();
}
$('carriers').onchange = changeCarriers;
$('addCarrier').onclick = () => {
    const value = $('custom').value.trim();
    if (!value) return;
    judgmentView.node.carriers = [...new Set([...judgmentView.node.carriers, value])];
    judgmentView.node.carriers_ready = false;
    $('custom').value = '';
    cycleTimeline.editor(data, judgmentView.node);
    refreshNode();
};
$('custom').onkeydown = e => {
    if (e.key === 'Enter') $('addCarrier').click();
};
$('lead').oninput = () => {
    judgmentView.node.leaders = $('lead').value;
    refreshNode();
};
$('tagLinks').oninput = e => {
    if (e.target.dataset.tagLink) {
        judgmentView.node.links[e.target.dataset.tagLink] = e.target.value;
        refreshNode();
    }
};
$('assessment').oninput = () => {
    judgmentView.node.assessment = $('assessment').value;
    refreshNode();
};
bindPlanOutlook($('plan'));
$('planOpportunity').onclick = run(async () => {
    const target = data.next;
    if (!target) throw new Error('目标交易日待核验');
    await load(target);
    if (data.day !== target) return;
    await editTrade(null);
});
async function submitPlan() {
    if (planSubmission || readOnly || !planEditing) return;
    if (!data.next) throw new Error('目标交易日待核验，草稿可保存');
    planSubmission = save('confirm');
    updatePlanControls();
    try {
        await planSubmission;
        message('已确认 ' + publishedPlan.target + ' 的计划');
    } finally {
        planSubmission = null;
        updatePlanControls();
    }
    $('editPlan').focus({preventScroll: true});
}
$('confirmPlan').onclick = run(submitPlan);
$('retryPlanSave').onclick = run(async () => {
    if (saveConflict) {
        if (window.confirm('载入最新版本会替换本页未保存的输入。确定继续？')) {
            await load(data.day, false, followLatest, true);
        }
    } else if (failedSave === 'confirm') {
        await submitPlan();
    } else {
        await save();
    }
});
$('history').onclick = run(async () => {
    const day = data.day;
    const list = await api('plan/history?day=' + day);
    if (day !== data.day) return;
    modal(day + ' · 已提交计划', list.map(r =>
        '<details><summary>V' + safe(r.version) + '　' + safe(r.stamp) +
        '　目标日 ' + safe(r.plan.target) + '</summary><div class="plan-reading">' +
        planReading(r.plan) + '</div></details>'
    ).join('') || '暂无已提交版本');
});
$('calendar').onclick = run(e => {
    const b = e.target.closest('[data-day]');
    if (b) return judgmentView.open(b.dataset.day);
});
$('monthPrev').onclick = () => moveMonth(-1);
$('monthNext').onclick = () => moveMonth(1);
$('prev').onclick = run(() => shift(-1));
$('next').onclick = run(() => shift(1));
$('day').onchange = run(() => load($('day').value));
$('close').onclick = () => $('drawer').close();
$('scope').onclick = run(async () => {
    const day = data.day;
    let result = await api('pool?day=' + day);
    modal(day + ' · 收盘涨停名单', '<div class="filters"><input id="poolSearch" type="search" placeholder="搜索名称、代码或题材"><select id="poolVersion" aria-label="名单版本"><option value="">当前名单</option>' + result.versions.map(r => '<option value="' + r.revision + '">v' + r.revision + '　' + safe(r.stamp.slice(0, 19)) + '</option>').join('') + '</select></div><div id="poolRows"></div>');

    function renderPool() {
        const q = $('poolSearch').value.trim();
        const rows = result.stocks.filter(r => [r.code, r.name, r.theme].some(v => v?.includes(q)));
        $('poolRows').innerHTML = table(['名称', '代码', '主归属', '连板', '涨停时间', '涨停原因'], rows.map(r => [r.name, r.code, r.theme, r.boards, r.time, r.reason]), result.complete ? '没有匹配的股票' : '涨停名单待补');
    }
    $('poolSearch').oninput = renderPool;
    $('poolVersion').onchange = run(async () => {
        result = await api('pool?day=' + day + ($('poolVersion').value ? '&revision=' + $('poolVersion').value : ''));
        renderPool();
    });
    renderPool();
});
async function showTheme(name) {
    const d = await api('theme?day=' + data.day + '&name=' + encodeURIComponent(name));
    modal(name + ' · 个股明细', '<p>' + safe(d.coverage) + ' · ' + (d.membership_count ? '当日板块成分 ' + d.membership_count + ' 只已核验 · ' : '') + (d.complete ? '区间与涨停池已核验' : '数据部分覆盖') + (!d.membership_count && d.unassigned ? ' · 全市场有 ' + d.unassigned + ' 只符合条件的股票缺当日题材归属' : '') + '</p>' +
        '<label>排序<select id="themeSort"><option value="boards">连板高度</option><option value="change">今日涨幅</option><option value="r10">10 日涨幅</option><option value="r20">20 日涨幅</option><option value="turnover">实际换手率</option></select></label>' +
        '<p>合计 <b>' + d.rows.length + '</b> 只 · 二板及以上 ' + d.rows.filter(r=>r.boards>=2).length +
        ' 只 · 10 日或 20 日涨幅超过 50% ' + d.rows.filter(r=>r.r10>50 || r.r20>50).length + ' 只（重合个股合并）</p><div id="themeRows"></div><details><summary>题材当日涨停名单 · ' + d.pool.length + ' 只</summary>' +
        table(['名称', '代码', '连板', '涨停时间', '涨停原因'], d.pool.map(s => [s.name, s.code, s.boards, s.time, s.reason])) + '</details>');
    const order = StockPoolSort.pool('review-theme-' + name, 'boards');
    function show() {
        $('themeSort').value = order.field;
        const rows = order.rows(d.rows);
        const headers = Object.fromEntries([['change','今日涨幅'],['r10','10日涨幅'],['r20','20日涨幅']]
            .map(([field,label]) => [label, order.header(field,label)]));
        $('themeRows').innerHTML = table(['名称', '代码', '入选原因', '今日涨幅', '涨停时间', '10日涨幅', '20日涨幅', '实际换手率'], rows.map(r => [r.name, r.code, r.hits.join('、'), pct(r.change), r.time, pct(r.r10), pct(r.r20), r.turnover == null ? '待核验' : pct(r.turnover)]), undefined, headers);
    }
    show();
    $('themeRows').addEventListener('stockorderchange', show);
    $('themeSort').onchange = () => { order.set($('themeSort').value); show(); };
}
function tierTable(rows, sort) {
    const ordered = [...rows];
    if (sort !== 'none') ordered.sort((a,b) => {
        const hasA = Number.isFinite(a.change), hasB = Number.isFinite(b.change);
        if (hasA !== hasB) return hasA ? -1 : 1;
        return (hasA && a.change !== b.change) ? (sort === 'ascending' ? a.change-b.change : b.change-a.change) : a.code.localeCompare(b.code);
    });
    return table(['股票','今日涨幅','去向'], ordered.map(s=>[s.name,pct(s.change),s.state]), '暂无成员', sort) + (sort === 'none' ? '' : '<button type="button" class="pool-sort pool-reset" data-tier-reset>原顺序</button>');
}
$('tiers').onclick = e => {
    const button = e.target.closest('.column-sort,[data-tier-reset]');
    if (!button) return;
    const box = button.closest('[data-tier]');
    const sort = button.hasAttribute('data-tier-reset') ? 'none' : button.closest('th').getAttribute('aria-sort') === 'descending' ? 'ascending' : 'descending';
    box.querySelector('.tier-rows').innerHTML = tierTable(data.tiers[Number(box.dataset.tier)].rows, sort);
    box.querySelector('.column-sort').focus({preventScroll:true});
};
$('themes').onclick = run(async e => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.detail) return showTheme(b.dataset.detail);
    if (b.dataset.toPlan) {
        if (!openPlanEditor()) return;
        bringMainlineIntoPlan(b.dataset.toPlan);
        return;
    }
    const name = b.dataset.source;
    modal(name + ' · 来源节点', '<label>手选历史起点<select id="originDay"><option value="">恢复自动匹配</option>' + data.nodeDays.map(d => '<option>' + d + '</option>').join('') + '</select></label><button id="originSave">保存来源</button>');
    $('originDay').value = note.origins[name] || '';
    $('originSave').onclick = run(async () => {
        note.origins[name] = $('originDay').value || null;
        changed();
        await save();
        $('drawer').close();
        await load(data.day,true,followLatest);
    });
});

function drawTrades() {
    $('trades').innerHTML = note.opportunities.map((t, i) => '<div class="reading-title"><b>' + safe(t.code) + '</b><span>' +
        safe(t.mode) + ' / ' + safe(t.version) + '</span><span class="trade-state">' + safe(t.state) + '</span>' +
        (readOnly ? '' : '<button class="edit-link" aria-label="编辑 ' + safe(t.code) + '" data-trade="' + i + '">编辑</button>') +
        '</div>').join('') || '<p class="empty">本交易日尚无已登记机会。</p>';
}
const tradeFields = {
    mode: '模式名称',
    version: '规则版本',
    code: '股票代码',
    theme: '题材',
    carrier: '赚钱载体',
    rule: '触发条件',
    exit_rule: '退出规则',
    memo: '观察及成交依据',
    sim_in: '模拟入场总成本',
    sim_out: '模拟退出所得（费前）',
    sim_cost: '模拟剩余费用／滑点',
    real_in: '实际入场总成本',
    real_out: '实际退出所得（费前）',
    real_cost: '实际剩余费用'
};
async function editTrade(i) {
    const signalDay = data.day;
    const t = i == null ? {
        version: '1',
        source: '事前计划',
        state: '候选'
    } : note.opportunities[i];
    const library = await api('modes');
    if (signalDay !== data.day) return;
    const selects = (name, opts) => '<select id="tr_' + name + '">' + opts.map(x => '<option ' + (x === t[name] ? 'selected' : '') + '>' + safe(x) + '</option>').join('') + '</select>';
    modal((i == null ? '登记模式内机会' : '编辑机会') + ' · ' + signalDay, '<form id="tradeForm"><label>使用已保存的模式<select id="savedMode"><option value="">手动填写</option>' + library.map((r, i) => '<option value="' + i + '">' + safe(r.name) + ' / ' + safe(r.version) + '</option>').join('') + '</select></label><div class="formgrid">' + Object.entries(tradeFields).map(([k, label]) => {
            const numeric = /^(sim|real)_/.test(k);
            return '<label>' + label + '<input id="tr_' + k + '" ' + (numeric ? 'type="number" min="0" step="any"' : '') + ' ' + (['mode', 'code', 'version'].includes(k) ? 'required' : '') + ' value="' + safe(t[k] ?? '') + '"></label>';
        }).join('') +
        '<label>登记来源' + selects('source', ['事前计划', '盘中登记', '盘后补记']) + '</label><label>信号状态' + selects('state', ['候选', '未触发', '不可成交', '已触发可成交', '待核验']) + '</label><label><input type="checkbox" id="tr_executed" ' + (t.executed ? 'checked' : '') + '> 本人实际执行</label></div><button class="accent">保存机会</button><p role="status" id="tradeError"></p></form>');
    $('savedMode').onchange = () => {
        const r = library[$('savedMode').value];
        if (r) {
            $('tr_mode').value = r.name;
            $('tr_version').value = r.version;
            $('tr_rule').value = r.entry_rule;
            $('tr_exit_rule').value = r.exit_rule;
        }
    };
    $('tradeForm').onsubmit = run(async e => {
        e.preventDefault();
        const item = {};
        for (const k of Object.keys(tradeFields)) {
            const val = $('tr_' + k).value.trim();
            item[k] = /^(sim|real)_/.test(k) ? (val === '' ? null : Number(val)) : val;
        }
        for (const k of ['state', 'source']) item[k] = $('tr_' + k).value;
        item.executed = $('tr_executed').checked;
        if (note.opportunities.some((r, idx) => idx !== i && r.code === item.code && r.version === item.version && r.mode === item.mode)) {
            $('tradeError').textContent = '本日已有相同模式、版本和股票';
            return;
        }
        const before = [...note.opportunities];
        if (i == null) note.opportunities.push(item);
        else note.opportunities[i] = item;
        changed();
        try {
            await save();
        } catch (err) {
            note.opportunities = before;
            $('tradeError').textContent = err.message;
            return;
        }
        $('drawer').close();
        drawTrades();
        await statistics();
    });
}
$('newTrade').onclick = run(() => editTrade(null));
$('trades').onclick = run(e => {
    if (e.target.dataset.trade != null) return editTrade(Number(e.target.dataset.trade));
});
async function statistics(signal, ticket=loadSeq) {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries({
            start: fromFilter,
            end: toFilter,
            mode: modeFilter,
            environment: environmentFilter,
            carrier: carrierFilter,
            theme: themeFilter
        }))
        if (v) q.set(k, v);
    const v = await api('stats?' + q,null,signal);
    if (signal?.aborted || ticket!==loadSeq) return;
    const metric = x => (x.count ? pct(100 * x.wins / x.count) : '—') + ' (' + x.wins + '/' + x.count + ')';
    $('statistics').innerHTML = '<h3>已登记机会统计</h3><div class="filters">' + [
            ['from', '起始日', fromFilter],
            ['to', '结束日', toFilter],
            ['mode', '模式 / 版本', modeFilter],
            ['env', '周期', environmentFilter],
            ['form', '载体', carrierFilter],
            ['topic', '题材', themeFilter]
        ].map(([id, p, val]) => '<label>' + p + '<input id="filter_' + id + '" aria-label="' + p + '" placeholder="全部" ' + (['from', 'to'].includes(id) ? 'type="date"' : '') + ' value="' + safe(val) + '"></label>').join('') + '<button id="applyFilter">筛选</button></div>' +
        table(['统计', '胜率（胜／结算）', '负', '平', '平均净收益'], [
            ['规则模拟', metric(v.sim), v.sim.loss, v.sim.flat, pct(v.sim.mean)],
            ['实际执行', metric(v.real), v.real.loss, v.real.flat, pct(v.real.mean)]
        ]) +
        '<p class="foot">执行率 ' + (v.eligible ? pct(100 * v.executed / v.eligible) : '—') + '（' + v.executed + ' / ' + v.eligible + '） · 事后补录单列，不计入事前机会胜率</p><details><summary>逐笔明细 · ' + v.rows.length + ' 笔</summary>' + table(['日期', '代码', '模式 / 版本', '状态', '事前登记', '模拟净收益', '实际净收益'], v.rows.map(r => [r.day, r.code, r.mode + ' / ' + r.version, r.state, r.prospective ? '是' : '否', pct(r.sim), pct(r.real)])) + '</details>';
    $('applyFilter').onclick = run(async () => {
        fromFilter = $('filter_from').value;
        toFilter = $('filter_to').value;
        modeFilter = $('filter_mode').value;
        environmentFilter = $('filter_env').value;
        carrierFilter = $('filter_form').value;
        themeFilter = $('filter_topic').value;
        await statistics();
    });
}
$('workspace').onclick = () => {
    modal('私人复盘空间', '<p>当前浏览器保存了本空间的访问密钥。仅在自己的其他设备上使用。</p><button id="copyKey">复制本空间密钥</button><label>连接已有空间<input type="password" id="otherKey" autocomplete="off"></label><button id="switchKey">连接</button><p id="keyState"></p>');
    $('copyKey').onclick = run(async () => {
        await navigator.clipboard.writeText(key);
        $('keyState').textContent = '已复制';
    });
    $('switchKey').onclick = run(async () => {
        const incoming = $('otherKey').value.trim();
        if (!/^[0-9a-f]{64}$/.test(incoming)) throw new Error('密钥格式无效');
        await save();
        localStorage.setItem('observatory-review-key', incoming);
        location.reload();
    });
};
window.addEventListener('beforeunload', e => {
    if (dirty || inFlight || planSubmission || judgmentView.hasDraft()) {
        e.preventDefault();
        e.returnValue = '';
    }
});
$('followReview').onclick = run(async () => {
    if (loading) return;
    if (!followLatest || !data?.day) return load(null);
    followLatest=false;
    pendingLatest=false;
    ++loadSeq;
    const url=new URL(location.href);
    url.searchParams.set('day',data.day);
    history.replaceState(history.state,'',url);
    $('followReview').setAttribute('aria-pressed','false');
    $('reviewSyncStatus').textContent='';
});
function editingDay() {
    return dirty || inFlight || planSubmission || planEditing || judgmentView.visible() || $('journalDialog').open || $('drawer').open || $('choiceDialog').open ||
        document.activeElement?.matches('textarea,input:not(#day),#themeStates select');
}
let pendingLatest=false;
function resumeFollowing() {
    if (pendingLatest && followLatest && !editingDay()) {
        window.dispatchEvent(new Event('review-pip-wake'));
    }
}
document.addEventListener('focusout',()=>{ if (pendingLatest) setTimeout(resumeFollowing,0); });
for (const id of ['journalDialog','drawer','choiceDialog']) $(id).addEventListener('close',resumeFollowing);
function syncStatus(text,pub) {
    if (pub) pendingLatest=followLatest && pub.latest>data?.day && editingDay();
    $('reviewSyncStatus').textContent=text || (pendingLatest ? '已有新复盘日，完成当前编辑后跟随' : '');
}
watchReviewPublication(() => loading ? null : {
    ticket: loadSeq, pin: followLatest && !editingDay() ? null : data?.day || new URL(location.href).searchParams.get('day'),
    version:data?.publication?.version, day:data?.publication?.day, latest:data?.publication?.latest, edit:changeSeq,
    incomplete:pendingDetails===loadSeq
},async (pub,wanted,signal)=>{
    const sameDay=pub.day===data?.day && !!data?.day;
    const result=await api('data?overview=true'+(sameDay?'&market_only=true':'')+(wanted.pin?'&day='+wanted.pin:''),null,signal);
    if (signal.aborted || wanted.ticket!==loadSeq || loading) return;
    if (sameDay && result.day!==data?.day) {
        window.dispatchEvent(new Event('review-pip-wake'));
        return;
    }
    if(result.day!==data?.day || !data?.day) {
        if (editingDay() || changeSeq!==wanted.edit) {syncStatus('',pub);return;}
        const ticket=++loadSeq;
        loading=true;
        const release=()=>{if(ticket===loadSeq)loading=false;};
        signal.addEventListener('abort',release,{once:true});
        try {await displayDay(result,true,ticket,signal);}
        finally {signal.removeEventListener('abort',release);release();}
    } else {
        // Leave the note, revision, journal form, and open private dialogs intact.
        for(const field of ['fact','score','series','themes','allThemes','dropped','tiers','count','previous','next','days','sessions','rangeDays','members','nodeDays','nodeComplete','nodeRangePending']){
            data[field]=result[field];
        }
        paintMarket(true);
        judgmentView.render();
        updatePlanControls();
        const box=$('nodePool').querySelector('.tablebox');
        const poolScroll=[box?.scrollLeft || 0,box?.scrollTop || 0];
        drawPool();
        scheduleNodeRange();
        $('nodePool').querySelector('.tablebox')?.scrollTo(...poolScroll);
        drawCalendar();
        if (pendingDetails===wanted.ticket) await restoreDayDetails(wanted.ticket,signal);
        else await cycleTimeline.refreshMarkets(signal);
        if(signal.aborted || wanted.ticket!==loadSeq || loading) return;
        data.publication=result.publication;
    }
    if (!signal.aborted) syncStatus('',result.publication);
},syncStatus);
function scrollToReviewSection() {
    const hash = location.hash;
    if (hash === '#dailyJournal') {
        // Old bookmarks and day-card links point to the removed journal card.
        if (!data?.day || loading) return;
        history.replaceState(history.state, '', '#dailyReview');
        $('dailyReview').scrollIntoView({block:'start'});
        return judgmentView.open(data.day, true, false);
    }
    if (hash === '#poolTitle') {
        $('poolTitle').closest('section').scrollIntoView({block:'start'});
        return;
    }
    if (!['#marketEvidence','#mainThemes','#dailyReview','#opportunities','#cycleTrail','#judgment','#tags','#nextPlan','#holdingPlans','#tradeIdeas'].includes(hash)) return;
    updatePlanHeaderHeight();
    let section = $(hash.slice(1));
    if (hash === '#tags') section = $('judgment');
    if (!planEditing && hash === '#tradeIdeas') {
        section = $('publishedPlan').querySelector('.idea-heading') || $('nextPlan');
    }
    section.scrollIntoView({block:'start'});
}
reviewDesk.navigation();
window.addEventListener('hashchange', scrollToReviewSection);
load(new URL(location.href).searchParams.get('day')).then(scrollToReviewSection).catch(e => message(e.message));
