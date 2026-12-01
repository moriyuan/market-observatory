const cycleTimeline = (() => {
    const lane = $('cycleDays');
    const indices = [['sh000001', '上证'], ['sz399001', '深成'], ['sz399006', '创业板']];
    const states = ['启动', '延续', '主升', '分歧', '回流', '高潮', '退潮', '轮动'];
    const detailPanel = $('archiveDetail');
    let opened = null, ticket = 0;

    function signed(value) {
        return value == null ? '待补' : (value > 0 ? '+' : '') + Number(value).toFixed(2) + '%';
    }

    function themeRow(t) {
        const metrics = [];
        if (t.rank) metrics.push('主线 #' + t.rank);
        if (t.carrier) metrics.push('起点载体');
        metrics.push(t.count == null ? '涨停数待补' : t.count + ' 只涨停');
        if (t.delta != null) metrics.push('较昨 ' + (t.delta > 0 ? '+' : '') + t.delta);
        if (t.strength != null) metrics.push('强度 ' + num(t.strength));
        const leader = t.leaders[0];
        let leaders = '<small>涨幅领涨待补</small>';
        if (!leader && t.board_leaders.length) {
            leaders += '<small>题材最高 ' + t.high + ' 板　<b>' + safe(t.board_leaders[0]) + '</b></small>';
            if (t.board_leaders.length > 1) leaders += '<details><summary>同高度 ' + t.board_leaders.length +
                ' 只</summary><small>' + safe(t.board_leaders.join('、')) + '</small></details>';
        }
        if (leader) {
            leaders = '<small>' + safe(t.scope) + '　<b>' + safe(leader[1]) + '</b> ' + signed(t.change) + '</small>';
            if (t.leaders.length > 1) {
                leaders += '<details><summary>并列 ' + t.leaders.length + ' 只</summary><small>' +
                    t.leaders.map(([code, name]) => safe(name) + ' ' + safe(code)).join('、') + '</small></details>';
            }
        }
        return '<li><div class="day-theme"><b>' + safe(t.name) + '</b><span>' + safe(t.state || '状态待标注') +
            '</span></div><small>' + metrics.join(' · ') + '</small>' + leaders + '</li>';
    }

    function card(d, start, selected) {
        const url = '?day=' + encodeURIComponent(d.day) + '&amp;cycle=' + encodeURIComponent(start) + '#dailyJournal';
        const date = d.day.slice(5).replace('-', '/');
        const weekday = '日一二三四五六'[new Date(d.day + 'T12:00:00Z').getUTCDay()];
        const indexRow = indices.map(([symbol, name]) => {
            const value = d.indices[symbol];
            return '<div><dt>' + name + '</dt><dd class="' + (value > 0 ? 'cycle-gain' : value < 0 ? 'cycle-loss' : '') +
                '">' + signed(value) + '</dd></div>';
        }).join('');
        return '<li class="cycle-stop' + (d.day === selected ? ' is-current' : '') + (d.day === start ? ' is-start' : '') +
            '"><article><header><a data-cycle-day="' + d.day + '" href="' + url + '" aria-label="复盘 ' + d.day + '">' +
            '<time datetime="' + d.day + '">' + date + '</time> <small>周' + weekday + '</small></a><span>' +
            [d.day === start && '周期起点', d.day === selected && '观察日'].filter(Boolean).join(' · ') +
            '</span></header><div class="day-mood' + (d.tags.length ? '' : ' unmarked') + '">' +
            safe(d.tags.join(' · ') || '情绪待标注') + '</div>' + reviewJournal.summary(d.journal) +
            (d.assessment ? '<p class="journal-text"><small>当日判断原文' + (d.legacy_draft ? ' · 草稿' : '') + '</small>' + safe(d.assessment) + '</p>' : '') +
            (d.forms?.length ? '<small>已记录形式' + (d.legacy_draft ? '（草稿）' : '') + '　' + safe(d.forms.join('、')) + '</small>' : '') +
            '<button class="edit-card-day" data-edit-journal="' + d.day + '">编辑这一天</button><ul class="day-themes">' +
            (d.themes.map(themeRow).join('') || '<li class="empty">当日题材待补</li>') + '</ul>' +
            (d.leaders ? '<p class="manual-leader">人工龙头' + (d.legacy_draft ? '（草稿）' : '') + '　' + safe(d.leaders) + '</p>' : '') +
            '<dl class="cycle-indices" title="上证指数、深证成指、创业板指 · 收盘相对昨收">' + indexRow + '</dl></article></li>';
    }

    function controls() {
        $('cycleBack').disabled = lane.scrollLeft < 2;
        $('cycleForward').disabled = lane.scrollLeft >= lane.scrollWidth - lane.clientWidth - 2;
    }
    function move(direction) {
        const step = lane.children.length > 1 ? lane.children[1].offsetLeft - lane.children[0].offsetLeft : lane.clientWidth;
        lane.scrollBy({left: direction * step, behavior: 'smooth'});
    }
    lane.addEventListener('scroll', controls, {passive: true});
    new ResizeObserver(controls).observe(lane);
    $('cycleBack').onclick = () => move(-1);
    $('cycleForward').onclick = () => move(1);
    $('markCycle').onclick = () => $('start').focus();
    lane.onclick = async event => {
        const edit = event.target.closest('[data-edit-journal]');
        if (edit) return run(() => reviewJournal.editDay(edit.dataset.editJournal))(event);
        if (event.target.closest('details,button') || getSelection()?.toString()) return;
        const anchor = event.target.closest('[data-cycle-day]');
        const link = anchor || event.target.closest('.cycle-stop')?.querySelector('[data-cycle-day]');
        if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        history.replaceState({...history.state, cycleLeft: lane.scrollLeft}, '', location.href);
        if (!anchor || dirty || inFlight) {
            event.preventDefault();
            await run(async () => { await save(); location.assign(link.href); })(event);
        }
    };
    function selectUrl(start) {
        const url = new URL(location.href);
        if (start) url.searchParams.set('cycle',start);
        else url.searchParams.delete('cycle');
        url.hash = 'cycleTrail';
        history.replaceState({cycleLeft:0}, '', url);
    }
    function collapse() {
        ++ticket;
        opened = null;
        detailPanel.hidden = true;
        lane.replaceChildren();
        for (const row of $('archiveList').querySelectorAll('[aria-expanded]')) row.setAttribute('aria-expanded','false');
    }
    async function open(start,signal) {
        collapse();
        const row = $('archiveList').querySelector('[data-archive-start="' + CSS.escape(start) + '"]');
        if (!row) { $('cycleMeta').textContent = '当前空间未找到所选周期'; return; }
        const serial = ticket;
        row.setAttribute('aria-busy','true');
        let result;
        try { result = await api('archive?start=' + encodeURIComponent(start),null,signal); }
        finally { row.removeAttribute('aria-busy'); }
        if (signal?.aborted || serial !== ticket) return;
        opened = result;
        row.insertAdjacentElement('afterend', detailPanel);
        row.setAttribute('aria-expanded','true');
        detailPanel.hidden = false;
        $('archiveDescription').textContent = result.description || '周期描述待填写';
        $('descriptionStamp').textContent = result.stamp ? '上次修改　' + result.stamp.slice(0,16).replace('T',' ') : '';
        $('archiveTrack').hidden = !result.days.length;
        lane.innerHTML = result.days.map(d => card(d,start,data.day)).join('');
        lane.scrollLeft = history.state?.cycleLeft || 0;
        controls();
    }
    $('archiveList').addEventListener('click', e => {
        const row = e.target.closest('[data-archive-start]');
        if (!row) return;
        const start = row.dataset.archiveStart;
        if (opened?.start === start) { collapse(); selectUrl(null); return; }
        selectUrl(start);
        run(() => open(start))(e);
    });
    $('editDescription').onclick = e => run(() => reviewJournal.editDescription(opened))(e);
    $('descriptionHistory').onclick = e => run(async () => {
        const versions = await api('archive/history?start=' + opened.start);
        modal('周期描述修改记录', versions.map(v => '<details><summary>第 ' + v.rev + ' 版　' +
            safe(v.stamp.slice(0,16).replace('T',' ')) + '</summary><p class="journal-text">' +
            safe(v.body || '（已清空）') + '</p></details>').join('') || '尚无修改记录');
    })(e);
    $('themeStates').onchange = event => {
        const select = event.target.closest('select[data-state-for]');
        if (!select) return;
        if (select.value) note.node.theme_states[select.dataset.stateFor] = select.value;
        else delete note.node.theme_states[select.dataset.stateFor];
        refreshNode();
    };
    return {
        async refreshMarkets(signal) {
            if (!opened) return;
            const start=opened.start, serial=ticket;
            const result=await api('archive?start='+encodeURIComponent(start),null,signal);
            if (signal.aborted || serial!==ticket || opened?.start!==start) return;
            for (const day of result.days) {
                const anchor=lane.querySelector('[data-cycle-day="'+CSS.escape(day.day)+'"]');
                const existing=anchor?.closest('.cycle-stop');
                const fragment=document.createElement('template');
                fragment.innerHTML=card(day,start,data.day);
                const fresh=fragment.content.firstElementChild;
                if (!existing) {
                    lane.append(fresh);
                    continue;
                }
                for (const selector of ['.day-themes','.cycle-indices']) {
                    const prior=existing.querySelector(selector), updated=fresh.querySelector(selector);
                    if (prior.innerHTML===updated.innerHTML) continue;
                    const expandedThemes=new Set([...prior.querySelectorAll('details[open]')].map(detail=>
                        detail.closest('li')?.querySelector('.day-theme b')?.textContent));
                    for (const detail of updated.querySelectorAll('details')) {
                        detail.open=expandedThemes.has(detail.closest('li')?.querySelector('.day-theme b')?.textContent);
                    }
                    prior.replaceWith(updated);
                }
            }
            opened.days=result.days;
            controls();
        },
        draw(model) {
            const list = $('archiveList');
            const rows = model.archives;
            $('cycleMeta').textContent = rows.length ? rows.length + ' 份周期档案 · 按起点倒序' : '尚无周期档案，选择交易日并确认周期起点后建档。';
            $('cycleTrail').append(detailPanel);
            list.innerHTML = rows.map(a => '<button type="button" class="archive-row" aria-controls="archiveDetail" aria-expanded="false" data-archive-start="' +
                a.start + '"><span><b>' + safe(a.name) + '</b><small>' + safe(a.excerpt || '周期描述待填写') +
                '</small></span><span class="archive-range">' + (a.end ? a.start + ' — ' + a.end : a.start) +
                '</span><span class="archive-status">' + safe(a.status) + '</span><span class="disclosure" aria-hidden="true">›</span></button>').join('');
            const active = opened && list.querySelector('[data-archive-start="' + opened.start + '"]');
            if (active) { active.after(detailPanel); active.setAttribute('aria-expanded','true'); }
            else collapse();
        },
        async restore(signal) {
            const start = new URL(location.href).searchParams.get('cycle');
            if (start) await open(start,signal);
            else collapse();
        },
        editor(model, node) {
            const names = new Set([...node.carriers, ...(model.calendar[model.nodeDays[0]]?.carriers || []), ...model.themes.map(t => t.name),
                ...Object.keys(node.theme_states)]);
            $('themeStates').innerHTML = [...names].map(name => '<label>' + safe(name) +
                '<select data-state-for="' + safe(name) + '" aria-label="' + safe(name) + '当日状态"><option value="">待标注</option>' +
                states.map(state => '<option' + (node.theme_states[name] === state ? ' selected' : '') + '>' + state + '</option>').join('') +
                '</select></label>').join('') || '<small>选择或添加题材后可标注。</small>';
        }
    };
})();
