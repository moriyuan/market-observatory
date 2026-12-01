'use strict';
const tags = ['拐点', '拐点确认', '主升', '高潮', '主升中分化弱分歧', '高位震荡', '分歧', '退潮', '冰点', '连续冰点', '大盘放量节点'];
const forms = ['连板接力', '高位抱团／绕异动', '300 弹性', '大容量趋势', '可转债'];
const fields = {
    market: '明天大盘预期',
    themes: '明天主线可能的演绎',
    modes: '明天适合的模式',
    actions: '明天交易机会及操作思路'
};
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
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : (result.detail || []).map(x => x.msg).join('；') || '请求失败');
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
    return '<div class="tablebox"><table><thead><tr>' + columns.map(c => sort && c === '今日涨幅'
        ? '<th aria-sort="' + sort + '"><button class="column-sort" type="button">今日涨幅 ' + ({ascending:'↑', descending:'↓', none:'↕'})[sort] + '</button></th>'
        : '<th>' + safe(c) + '</th>').join('') + '</tr></thead><tbody>' +
        rows.map(row => '<tr>' + row.map(v => '<td>' + safe(v ?? '—') + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>';
}

function modal(title, html) {
    $('drawerTitle').textContent = title;
    $('drawerBody').innerHTML = html;
    if (!$('drawer').open) $('drawer').showModal();
}

function buttons(id, items, selected, group) {
    $(id).innerHTML = items.map(v => {
        const [value, label] = Array.isArray(v) ? v : [v, v];
        return '<label><input type="checkbox" data-group="' + group + '" value="' + safe(value) + '" ' + (selected.includes(value) ? 'checked' : '') + '>' + safe(label) + '</label>';
    }).join('');
}

function selected(group) {
    return [...document.querySelectorAll('input[data-group="' + group + '"]:checked')].map(x => x.value);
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
        ...record.node
    };
    const plan = {
        target: data.next || null,
        confirmed: false,
        market: '',
        themes: '',
        modes: '',
        actions: '',
        comparison: '',
        ...record.plan
    };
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
    data = result;
    pendingLatest=false;
    $('content').hidden = !data.day;
    $('followReview').setAttribute('aria-pressed',String(followLatest));
    $('reviewSyncStatus').textContent='';
    if (!data.day) {
        $('asof').textContent = '尚无收盘归档';
        return;
    }
    rev = data.note.rev || 0;
    note = defaults(data.note);
    dirty = false;
    month = data.day.slice(0, 7);
    $('day').value = data.day;
    if (updateUrl) {
        const url = new URL(location.href);
        if (followLatest) url.searchParams.delete('day');
        else url.searchParams.set('day', data.day);
        window.history.replaceState(history.state, '', url);
    }
    message('');
    paint();
    await restoreDayDetails(ticket,signal);
}

async function load(day, updateUrl = true, follow = !day) {
    const ticket = ++loadSeq;
    loading = true;
    try {
        clearTimeout(timer);
        if (dirty || inFlight) await save();
        const result = await api('data?overview=true' + (day ? '&day=' + encodeURIComponent(day) : ''));
        if (ticket !== loadSeq) return;
        followLatest = follow;
        await displayDay(result,updateUrl,ticket);
    } finally {
        if (ticket === loadSeq) loading = false;
    }
}

function changed() {
    dirty = true;
    changeSeq++;
    clearTimeout(timer);
    $('saveStatus').textContent = '草稿待保存';
    timer = setTimeout(run(save), 900);
}
async function save() {
    clearTimeout(timer);
    if (inFlight) await inFlight;
    if (!dirty || !data?.day) return;
    const sequence = changeSeq;
    const body = {
        revision: rev,
        note: structuredClone(note)
    };
    inFlight = api('note?day=' + data.day, body).then(r => {
        rev = r.revision;
        dirty = sequence !== changeSeq;
        $('saveStatus').textContent = '已保存 · v' + rev;
    }).catch(e => {
        dirty = true;
        $('saveStatus').textContent = '保存失败，草稿仍在本页';
        throw e;
    }).finally(() => inFlight = null);
    await inFlight;
    if (dirty) await save();
    else resumeFollowing();
}

function shift(n) {
    const i = data.days.indexOf(data.day);
    const day = data.days[i + n];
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
    $('prev').disabled = data.days.indexOf(data.day) <= 0;
    $('next').disabled = data.days.indexOf(data.day) >= data.days.length - 1;

    function scoreValue(k, max) {
        const covered = s.subs?.[k]?.length || 0;
        const values = data.series.slice(-60).filter(r => r[k] != null && r.version === s.version && r[k + '_n'] === covered).map(r => r[k]);
        const rank = values.length >= 2 ? '高于 ' + num(100 * values.filter(v => v < s[k]).length / values.length, '%') + ' · ' + values.length + ' 个可比日' : '可比样本不足';
        return number((k === 'ice' ? '冰点' : '高潮') + ' / ' + max, num(s[k]), k === 'ice' ? 'blue' : 'warm') + '<small>' + covered + '/' + (k === 'ice' ? 8 : 10) + ' 维<br>' + safe(rank) + '</small>';
    }
    $('scores').innerHTML = scoreValue('ice', 24) + scoreValue('climax', 29);
    $('dims').innerHTML = reviewCharts.scoreDetail(data.day, s);
    $('heights').innerHTML = number('最高连板', num(last.boards, '板'), 'mint') + number('10 日区间第一', pct(last.ten?.return_10d), 'warm') + number('20 日区间第一', pct(last.twenty?.return_20d), 'blue');
    reviewCharts.draw(data);
    $('leaders').textContent = '最高板 ' + (last.leaders?.join('、') || '—') + '　10 日 ' + (last.ten?.name || '—') + '　20 日 ' + (last.twenty?.name || '—') + '　' + [...new Set([last.ten,last.twenty].filter(Boolean).map(r=>r.source || '开盘啦区间榜'))].join(' / ');
    $('scope').textContent = f.complete ? '涨停池核验 ' + data.count + ' 只'
        : Number.isInteger(f.limit_up) && data.count < f.limit_up
            ? '收盘名单已取得 ' + data.count + ' / ' + f.limit_up + ' 只' : '收盘名单待核验';
    const sealed = f.limit_up != null && f.broken != null && f.limit_up + f.broken > 0 ? 100 * f.limit_up / (f.limit_up + f.broken) : null;
    $('breadth').textContent = '上涨 ' + num(f.up) + '　下跌 ' + num(f.down) + '　涨停 ' + num(f.limit_up) + '　跌停 ' + num(f.limit_down) + '　炸板 ' + num(f.broken) + '　封板率 ' + pct(sealed);
    $('themes').innerHTML = data.themes.map((t, i) => {
        const p = t.feedback,
            src = t.origin;
        const delta = t.share != null && t.previousShare != null ? t.share - t.previousShare : null;
        const changeText = delta != null ? '　' + (delta > 0 ? '+' : '') + num(delta) + ' 个百分点' : '';
        const leaders = t.leaders.slice(0, 3).join('、') + (t.leaders.length > 3 ? ' 等 ' + t.leaders.length + ' 只' : '');
        return '<article class="theme"><small>' + (f.complete ? '主线 ' : '暂列 ') + (i + 1) + '</small><h3>' + safe(t.name) + '</h3><p><strong>' + t.count + '</strong> 只涨停　占 ' + pct(t.share) + '</p><small>昨日 ' + num(t.previous) + ' 只　份额 ' + pct(t.previousShare) + changeText + '</small><p>首板 ' + t.first + '　连板 ' + t.multi + '　最高 ' + num(t.high, '板') + '</p><small>高度股　' + safe(leaders || '—') + '</small><p>昨池今日中位 ' + pct(p?.median) + '　有效 ' + num(p?.quoted) + ' / ' + num(p?.total) + '</p><small>来源节点　' + safe(src?.day || '—') + ' ' + safe(src?.kind || '') + '</small><div class="actions"><button data-detail="' + safe(t.name) + '">个股明细</button><button data-source="' + safe(t.name) + '">选来源</button><button data-to-plan="' + safe(t.name) + '">带入计划</button></div></article>';
    }).join('') || '<p class="empty">当日题材归档待补。</p>';
    $('dropped').textContent = data.dropped.length ? '昨日前三今日退出　' + data.dropped.map(t => t.name + '（昨日 ' + t.count + ' 只）').join('、') : '';
    $('tiers').innerHTML = data.tiers.length ? data.tiers.map((t,i) => '<details data-tier="' + i + '" data-level="' + safe(t.level) + '"><summary>' + safe(t.level) + ' 板　晋级 ' + t.promoted + ' / ' + t.eligible + '　中位 ' + pct(t.median) + '</summary><div class="tier-rows">' + tierTable(t.rows,openTiers.get(String(t.level))?.sort || 'none') + '</div></details>').join('') : '<p class="empty">上一交易日完整梯队待补。</p>';
    for (const group of $('tiers').querySelectorAll('[data-level]')) {
        const saved=openTiers.get(group.dataset.level);
        if (!saved) continue;
        group.open=saved.open;
        group.querySelector('.tablebox')?.scrollTo(saved.x,saved.y);
        if (saved.focus) group.querySelector('.column-sort')?.focus({preventScroll:true});
    }
    $('styles').innerHTML = table(['载体', '当日证据', '昨池今中位', '收红／有效'], data.styles.map(r => [r.name, r.evidence, pct(r.median), r.quoted ? num(r.positive) + ' / ' + r.quoted : '—']));
    if (readOnly) for (const el of $('themes').querySelectorAll('[data-source],[data-to-plan]')) el.disabled=true;
}

function paint() {
    paintMarket();
    cycleTimeline.draw(data);
    $('journalDate').textContent = data.day;
    $('dailyContent').innerHTML = reviewJournal.summary(data.note.journal || {});
    drawCalendar();
    findCalendar();
    drawEditor();
    drawTrades();
    if (readOnly) for (const el of document.querySelectorAll(
        '#markCycle,#editDaily,#start,#custom,#addCarrier,#lead,#assessment,#comparison,#confirmNode,#newTrade,' +
        '#save,#confirmPlan,#planOpportunity,#tags input,#forms input,#carriers input,#themeStates select,#plan textarea'
    )) el.disabled=true;
}

function drawCalendar() {
    $('month').textContent = month;
    const [y, m] = month.split('-').map(Number), n = new Date(y, m, 0).getDate(), offset = (new Date(y, m - 1, 1).getDay() + 6) % 7;
    const cells = ['一', '二', '三', '四', '五', '六', '日'].map(v => '<span>' + v + '</span>');
    for (let i = 0; i < offset; i++) cells.push('<span></span>');
    for (let i = 1; i <= n; i++) {
        const d = month + '-' + String(i).padStart(2, '0'),
            entry = data.calendar[d];
        const available = data.days.includes(d) || data.sessions.includes(d) && d <= data.days.at(-1);
        const words = [...(entry?.tags || []), ...(entry?.carriers || [])];
        cells.push('<button data-day="' + d + '" class="' + (entry?.start ? 'node ' : '') + (d === data.day ? 'today' : '') + '" ' + (available ? '' : 'disabled') + ' title="' + safe(words.join(' · ')) + '">' + i + (entry?.start ? ' 起点' : entry?.confirmed ? ' ●' : '') +
            '<small>' + safe((entry?.carriers || []).slice(0, 2).join('、') || entry?.tags?.[0] || '') + ((entry?.carriers?.length || 0) > 2 ? ' +' + (entry.carriers.length - 2) : '') + '</small></button>');
    }
    $('calendar').innerHTML = '<div class="cal">' + cells.join('') + '</div>';
}

function moveMonth(delta) {
    const [y, m] = month.split('-').map(Number), v = new Date(y, m - 1 + delta, 1);
    month = v.getFullYear() + '-' + String(v.getMonth() + 1).padStart(2, '0');
    drawCalendar();
}
$('chartRange').onchange = () => {
    if (data) paintMarket(true);
};

function findCalendar() {
    const words = $('searchCalendar').value.trim().split(/\s+/u).filter(Boolean);
    $('calendarResults').innerHTML = words.length ? Object.entries(data.calendar).filter(([d, n]) => {
        const text = [d, n.start ? '周期起点' : '', ...(n.tags || []), ...(n.carriers || []), ...(n.forms || []), n.leaders, ...Object.values(n.links || {})].join(' ');
        return words.every(w => text.includes(w));
    }).map(([d]) => '<button data-day="' + safe(d) + '">' + safe(d) + '</button>').join('') || '没有匹配的日评' : '';
}
$('searchCalendar').oninput = findCalendar;
$('calendarResults').onclick = run(e => {
    if (e.target.dataset.day) return load(e.target.dataset.day);
});

function carrierChoices() {
    const top = (data.fact.strength || []).map(b => [b.name, b.rank + '　' + b.name + '　' + num(b.strength)]);
    buttons('carriers', top, note.node.carriers, 'carriers');
    const manual = note.node.carriers.filter(n => !top.some(([v]) => v === n));
    buttons('manual', manual, manual, 'carriers');
    if (!top.length) $('carriers').textContent = '强度榜待补，可手动添加';
    cycleTimeline.editor(data, note.node);
}

function drawTagLinks() {
    $('tagLinks').innerHTML = note.node.tags.map(t => '<label>' + safe(t) + ' · 关联题材／形式／龙头<input data-tag-link="' + safe(t) + '" value="' + safe(note.node.links[t] || '') + '"></label>').join('');
}

const refillRequests = new Set();
function drawPool(status = '') {
    const start = data.nodeDays[0], pending = refillRequests.has(data.day + '/' + start);
    $('poolMeta').textContent = (start || '尚无周期起点') + '　观察日 ' + data.day + '　' + data.members.filter(r => r.change != null).length + '/' + data.members.length + ' 有报价' + (start && !data.nodeComplete ? ' · 名单待补' : '');
    $('nodePool').innerHTML = table(['股票', '代码', '节点日题材', '观察日涨幅 ↓'], data.members.map(r => [r.name, r.code, r.theme, pct(r.change)]), '确认周期起点后展示该日涨停股。');
    $('fillQuotes').disabled = !data.members.length || pending;
    $('poolStatus').textContent = pending ? '正在核对全池观察日行情…' : status;
}
$('fillQuotes').onclick = async () => {
    const {day} = data, start = data.nodeDays[0], id = day + '/' + start, seq = loadSeq;
    if (!start || refillRequests.has(id)) return;
    refillRequests.add(id);
    drawPool();
    let status = '';
    try {
        const r = await api('node-quotes?day=' + day + '&start=' + start, {});
        if (data.day === day && data.nodeDays[0] === start && seq === loadSeq) {
            data.members = r.members;
            status = '全池 ' + r.total + ' 只 · 有报价 ' + r.known + ' 只 · 本次新增 ' + r.added + ' 只 · 缺报价 ' + r.missing + ' 只。' + r.warnings.join('。');
        }
    } catch (err) { status = err.message; }
    finally {
        refillRequests.delete(id);
        if (data.day === day && data.nodeDays[0] === start) drawPool(seq === loadSeq ? status : '');
    }
};

function drawEditor() {
    const n = note.node;
    $('start').checked = n.start;
    buttons('tags', tags, n.tags, 'tags');
    buttons('forms', forms, n.forms, 'forms');
    carrierChoices();
    drawTagLinks();
    $('assessment').value = n.assessment;
    $('lead').value = n.leaders;
    $('comparison').value = note.plan.comparison;
    $('confirmNode').textContent = n.confirmed ? '已确认 · 更新当日判断' : '确认当日节点与载体';
    $('currentNode').textContent = '当前周期起点　' + (data.nodeDays[0] || '—');
    drawPool();
    $('planMeta').textContent = '目标交易日　' + (data.next || '交易日历待核验');
    $('plan').innerHTML = Object.entries(fields).map(([k, label]) => '<label>' + label + '<textarea data-plan="' + k + '" rows="3">' + safe(note.plan[k]) + '</textarea></label>').join('');
    $('saveStatus').textContent = rev ? '已保存 · v' + rev : '尚无记录';
    $('priorPlan').innerHTML = data.prevPlan ? '<h3>' + safe(data.prevPlan.day) + ' 确认的计划</h3>' + Object.entries(fields).map(([k, title]) => '<p>' + title + '　' + safe(data.prevPlan.plan[k] || '—') + '</p>').join('') : '';
}

function refreshNode() {
    note.node.confirmed = false;
    changed();
}
$('tags').onchange = () => {
    note.node.tags = selected('tags');
    drawTagLinks();
    refreshNode();
};
$('forms').onchange = () => {
    note.node.forms = selected('forms');
    refreshNode();
};

function changeCarriers() {
    note.node.carriers = [...new Set(selected('carriers'))];
    note.node.carriers_ready = false;
    carrierChoices();
    refreshNode();
}
$('carriers').onchange = changeCarriers;
$('manual').onchange = changeCarriers;
$('addCarrier').onclick = () => {
    const value = $('custom').value.trim();
    if (!value) return;
    note.node.carriers = [...new Set([...note.node.carriers, value])];
    note.node.carriers_ready = false;
    $('custom').value = '';
    carrierChoices();
    refreshNode();
};
$('custom').onkeydown = e => {
    if (e.key === 'Enter') $('addCarrier').click();
};
$('start').onchange = () => {
    note.node.start = $('start').checked;
    refreshNode();
};
$('lead').oninput = () => {
    note.node.leaders = $('lead').value;
    refreshNode();
};
$('tagLinks').oninput = e => {
    if (e.target.dataset.tagLink) {
        note.node.links[e.target.dataset.tagLink] = e.target.value;
        refreshNode();
    }
};
$('assessment').oninput = () => {
    note.node.assessment = $('assessment').value;
    refreshNode();
};
$('plan').oninput = e => {
    if (e.target.dataset.plan) {
        note.plan[e.target.dataset.plan] = e.target.value;
        note.plan.confirmed = false;
        changed();
    }
};
$('comparison').oninput = () => {
    note.plan.comparison = $('comparison').value;
    changed();
};
$('save').onclick = run(save);
$('planOpportunity').onclick = run(async () => {
    if (!data.next) throw new Error('目标交易日待核验');
    await load(data.next);
    await editTrade(null);
});
$('confirmNode').onclick = run(async () => {
    note.node.confirmed = true;
    note.node.carriers_ready = true;
    changed();
    await save();
    await load(data.day,true,followLatest);
});
$('confirmPlan').onclick = run(async () => {
    if (!data.next) throw new Error('目标交易日待核验，草稿可保存');
    note.plan.target = data.next;
    note.plan.confirmed = true;
    changed();
    await save();
    message('已确认 ' + data.next + ' 的计划');
});
$('history').onclick = run(async () => {
    const list = await api('history?day=' + data.day);
    modal('历史版本', list.map(r => '<details><summary>v' + r.revision + '　' + safe(r.stamp) + '</summary><pre>' + safe(JSON.stringify(r.note, null, 2)) + '</pre></details>').join('') || '尚无记录');
});
$('calendar').onclick = run(e => {
    const b = e.target.closest('[data-day]');
    if (b) return load(b.dataset.day);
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
    function show() {
        const rows = [...d.rows];
        const key = $('themeSort').value;
        rows.sort((a, b) => (b[key] ?? -Infinity) - (a[key] ?? -Infinity) || a.code.localeCompare(b.code));
        $('themeRows').innerHTML = table(['名称', '代码', '入选原因', '今日涨幅', '涨停时间', '10日涨幅', '20日涨幅', '实际换手率'], rows.map(r => [r.name, r.code, r.hits.join('、'), pct(r.change), r.time, pct(r.r10), pct(r.r20), r.turnover == null ? '待核验' : pct(r.turnover)]));
    }
    show();
    $('themeSort').onchange = show;
}
function tierTable(rows, sort) {
    const ordered = [...rows];
    if (sort !== 'none') ordered.sort((a,b) => {
        if ((a.change == null) !== (b.change == null)) return a.change == null ? 1 : -1;
        return (sort === 'ascending' ? 1 : -1) * (a.change - b.change) || a.code.localeCompare(b.code);
    });
    return table(['股票','今日涨幅','去向'], ordered.map(s=>[s.name,pct(s.change),s.state]), '暂无成员', sort);
}
$('tiers').onclick = e => {
    const button = e.target.closest('.column-sort');
    if (!button) return;
    const box = button.closest('[data-tier]');
    const sort = button.closest('th').getAttribute('aria-sort') === 'descending' ? 'ascending' : 'descending';
    box.querySelector('.tier-rows').innerHTML = tierTable(data.tiers[Number(box.dataset.tier)].rows, sort);
    box.querySelector('.column-sort').focus({preventScroll:true});
};
$('themes').onclick = run(async e => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.detail) return showTheme(b.dataset.detail);
    if (b.dataset.toPlan) {
        note.plan.themes += (note.plan.themes ? '\n' : '') + b.dataset.toPlan + '：';
        note.plan.confirmed = false;
        changed();
        const field = document.querySelector('[data-plan="themes"]');
        field.value = note.plan.themes;
        field.focus();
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
    $('trades').innerHTML = note.opportunities.map((t, i) => '<button data-trade="' + i + '">' + safe(t.code) + '　' + safe(t.mode) + ' / ' + safe(t.version) + '　' + safe(t.state) + '</button>').join(' ') || '<p class="empty">本交易日尚无已登记机会。</p>';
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
    const t = i == null ? {
        version: '1',
        source: '事前计划',
        state: '候选'
    } : note.opportunities[i];
    const library = await api('modes');
    const selects = (name, opts) => '<select id="tr_' + name + '">' + opts.map(x => '<option ' + (x === t[name] ? 'selected' : '') + '>' + safe(x) + '</option>').join('') + '</select>';
    modal(i == null ? '登记模式内机会' : '编辑机会', '<form id="tradeForm"><label>使用已保存的模式<select id="savedMode"><option value="">手动填写</option>' + library.map((r, i) => '<option value="' + i + '">' + safe(r.name) + ' / ' + safe(r.version) + '</option>').join('') + '</select></label><div class="formgrid">' + Object.entries(tradeFields).map(([k, label]) => {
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
        ].map(([id, p, val]) => '<input id="filter_' + id + '" aria-label="' + p + '" placeholder="' + p + '" ' + (['from', 'to'].includes(id) ? 'type="date"' : '') + ' value="' + safe(val) + '">').join('') + '<button id="applyFilter">筛选</button></div>' +
        table(['统计', '胜率（胜／结算）', '负', '平', '平均净收益'], [
            ['模式机会', metric(v.sim), v.sim.loss, v.sim.flat, pct(v.sim.mean)],
            ['本人实际', metric(v.real), v.real.loss, v.real.flat, pct(v.real.mean)]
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
    if (dirty || inFlight) {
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
    return dirty || inFlight || $('journalDialog').open || $('drawer').open ||
        document.activeElement?.matches('textarea,input:not(#day),#themeStates select');
}
let pendingLatest=false;
function resumeFollowing() {
    if (pendingLatest && followLatest && !editingDay()) {
        window.dispatchEvent(new Event('review-pip-wake'));
    }
}
document.addEventListener('focusout',()=>{ if (pendingLatest) setTimeout(resumeFollowing,0); });
for (const id of ['journalDialog','drawer']) $(id).addEventListener('close',resumeFollowing);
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
        for(const field of ['fact','score','series','themes','allThemes','dropped','tiers','styles','count','previous','next','days','sessions','members','nodeDays','nodeComplete']){
            data[field]=result[field];
        }
        paintMarket(true);
        const box=$('nodePool').querySelector('.tablebox');
        const poolScroll=[box?.scrollLeft || 0,box?.scrollTop || 0];
        drawPool($('poolStatus').textContent);
        $('nodePool').querySelector('.tablebox')?.scrollTo(...poolScroll);
        drawCalendar();
        if (pendingDetails===wanted.ticket) await restoreDayDetails(wanted.ticket,signal);
        else await cycleTimeline.refreshMarkets(signal);
        if(signal.aborted || wanted.ticket!==loadSeq || loading) return;
        data.publication=result.publication;
    }
    if (!signal.aborted) syncStatus('',result.publication);
},syncStatus);
load(new URL(location.href).searchParams.get('day')).then(() => {
    if (location.hash === '#cycleTrail' || location.hash === '#dailyJournal') $(location.hash.slice(1)).scrollIntoView({block: 'start'});
}).catch(e => message(e.message));
