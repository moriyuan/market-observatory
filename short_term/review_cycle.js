const cycleDirectionClass = value => value > 0 ? 'cycle-gain' : value < 0 ? 'cycle-loss' : '';

const cycleTimeline = (() => {
    const lane = $('dayLane'), track = $('cycleDays');
    const indices = [['sh000001', '上证'], ['sz399001', '深成'], ['sz399006', '创业板'], ['sh000688', '科创50']];
    const breadth = [['up', '上涨家数'], ['down', '下跌家数'], ['limit_up', '涨停家数'], ['limit_down', '跌停家数']];
    const detailPanel = $('archiveDetail');
    const picker = $('archivePicker'), toggle = $('archiveToggle'), status = $('cycleMeta');
    let selected = null, current = null, opened = null, request = null, ticket = 0, refreshId = 0;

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
            leaders = '<small>' + safe(t.scope) + '　<b>' + safe(leader[1]) + '</b> ' +
                '<span class="' + cycleDirectionClass(t.change) + '">' + signed(t.change) + '</span></small>';
            if (t.leaders.length > 1) {
                leaders += '<details><summary>并列 ' + t.leaders.length + ' 只</summary><small>' +
                    t.leaders.map(([code, name]) => safe(name) + ' ' + safe(code)).join('、') + '</small></details>';
            }
        }
        return '<li><div class="day-theme"><b>' + safe(t.name) +
            '</b></div><small>' + metrics.join(' · ') + '</small>' + leaders + '</li>';
    }

    function scoreCell(d, key, label, dims) {
        const s = d.score || {}, value = s[key], covered = s[key + '_n'];
        const valid = Number.isFinite(value);
        const approx = valid && (s.source === 'kline' || s.source?.includes('近似'));
        const partial = valid && !(covered >= (s.dimension_count || dims));
        const text = valid ? (approx ? '≈' : partial && s.dimension_count ? '≥' : '') + num(value) : '待补';
        const hint = (approx ? '日 K 近似回补 · ' : '') + (partial ? '分项不全 · ' : '') + '查看当日评分明细';
        return '<div class="cycle-score ' + key + (partial ? ' partial' : '') + '"><dt>' +
            '<button type="button" data-score-day="' + d.day + '" title="' + hint + '" aria-label="' +
            d.day + ' ' + label + ' ' + text + '，' + hint + '">' + label + '</button></dt>' +
            '<dd' + (valid ? '' : ' class="score-missing"') + '>' + text + '</dd></div>';
    }

    async function showScore(day) {
        modal('冰点分与高潮分', '<p role="status">正在读取 ' + safe(day) + ' 的评分…</p>');
        const body = $('drawerBody'), pending = body.firstElementChild;
        body.parentElement.scrollTop = 0;
        try {
            const score = await api('score?day=' + encodeURIComponent(day));
            if (!pending.isConnected || !$('drawer').open) return;
            body.innerHTML = '<small>≈ 表示日 K 近似回补，分数下的点线表示分项不全。</small>' +
                reviewCharts.scoreDetail(day, score);
        } catch (error) {
            pending.textContent = '评分明细读取失败，请关闭后重试。' + marketLabel(error.message);
        }
    }

    function marketRows(d) {
        function cell(name, text, direction) {
            const color = cycleDirectionClass(direction);
            return '<div><dt>' + name + '</dt><dd class="' + color + '">' + text + '</dd></div>';
        }
        const indexRow = indices.map(([symbol, name]) => {
            const value = d.indices?.[symbol];
            return cell(name, signed(value), value);
        }).join('');
        const countRow = breadth.map(([key, name]) => {
            const value = d.breadth?.[key];
            const label = name.slice(0,2) + '<span class="count-unit">家数</span>';
            if (!Number.isInteger(value) || value < 0) return cell(label, '待补', 0);
            return cell(label, num(value), key.endsWith('down') ? -value : value);
        }).join('');
        return '<div class="cycle-market">' +
            '<dl class="cycle-indices" aria-label="指数收盘涨跌幅" title="上证指数、深证成指、创业板指、科创50 · 收盘相对昨收">' + indexRow + '</dl>' +
            '<dl class="cycle-breadth" aria-label="全市场收盘家数与情绪评分" title="全市场 · 当日收盘归档">' +
            countRow + scoreCell(d, 'ice', '冰点分', 10) + scoreCell(d, 'climax', '高潮分', 10) + '</dl></div>';
    }

    function card(d, start, selected, cycleName) {
        const url = '?day=' + encodeURIComponent(d.day) + '&amp;cycle=' + encodeURIComponent(start) + '#dailyJournal';
        const date = d.day.slice(5).replace('-', '/');
        const weekday = '日一二三四五六'[new Date(d.day + 'T12:00:00Z').getUTCDay()];
        const tone = judgmentChoices.emotionHeaderTone(d.tags);
        const headerTone = tone ? ' data-emotion-color="' + safe(tone) + '"' : '';
        return '<li class="cycle-stop' + (d.day === selected ? ' is-current' : '') + (d.day === start ? ' is-start' : '') +
            '"><article><header' + headerTone + '><a data-cycle-day="' + d.day + '" href="' + url + '" aria-label="复盘 ' + d.day + '">' +
            '<small>周' + weekday + '</small><time datetime="' + d.day + '">' + date + '</time></a>' +
            '<div class="day-judgment"><small>当日情绪'+(d.day === selected ? ' · 观察日' : '')+'</small>' +
            '<h4 class="day-mood' + (d.tags.length ? '' : ' unmarked') + '">' +
            judgmentChoices.emotions(d.tags) + '</h4></div>' +
            (readOnly ? '' : '<button class="edit-link" title="编辑当天复盘" aria-label="编辑 ' + d.day + ' 的盘面记录" data-edit-journal="' + d.day + '"></button>') +
            '</header><div class="day-body" tabindex="0" role="group" aria-label="' + d.day + ' 日评与题材">' +
            reviewJournal.summary(d.journal || {}, 'cycle-' + start + '-' + d.day, d.node || {},
                {cycleName, cycleStart:start, day:d.day, inheritedFocus:d.inherited_focus, cycleLines:d.cycle_lines}) +
            '<details class="daily-more"><summary>行情参考</summary><ul class="day-themes">' +
            (d.themes.map(themeRow).join('') || '<li class="empty">当日题材待补</li>') + '</ul></details>' +
            '</div>' + marketRows(d) + '</article></li>';
    }

    function controls() {
        $('cycleBack').disabled = track.scrollLeft < 2;
        $('cycleForward').disabled = track.scrollLeft >= track.scrollWidth - track.clientWidth - 2;
    }
    function move(direction) {
        const step = lane.children.length > 1 ? lane.children[1].offsetLeft - lane.children[0].offsetLeft : lane.clientWidth;
        track.scrollBy({left: direction * step, behavior: matchMedia('(prefers-reduced-motion:reduce)').matches ? 'instant' : 'smooth'});
    }
    track.addEventListener('scroll', controls, {passive: true});
    new ResizeObserver(controls).observe(track);
    $('cycleBack').onclick = () => move(-1);
    $('cycleForward').onclick = () => move(1);
    $('phaseRail').onclick = e => {
        const day = e.target.closest('[data-target-day]')?.dataset.targetDay;
        if (!day) return;
        const link = lane.querySelector('[data-cycle-day="' + CSS.escape(day) + '"]');
        if (!link) return;
        link.focus({preventScroll:true});
        link.closest('li').scrollIntoView({block:'nearest',inline:'start',behavior:'instant'});
        history.replaceState({...history.state,cycleLeft:track.scrollLeft}, '', location.href);
    };
    const modes = $('archiveTrack').querySelectorAll('button[data-reading]');
    for (const mode of modes) mode.onclick = () => {
        $('archiveTrack').dataset.reading = mode.dataset.reading;
        for (const option of modes) option.setAttribute('aria-pressed', String(option === mode));
    };
    $('markCycle').onclick = e => run(() => judgmentView.open(data.day, true))(e);
    lane.onclick = async event => {
        const score = event.target.closest('[data-score-day]');
        if (score) return showScore(score.dataset.scoreDay);
        const edit = event.target.closest('[data-edit-journal]');
        if (edit) {
            history.replaceState({...history.state,cycleLeft:track.scrollLeft},'',location.href);
            return judgmentView.open(edit.dataset.editJournal,true);
        }
        if (event.target.closest('details,button,.day-body') || getSelection()?.toString()) return;
        const anchor = event.target.closest('[data-cycle-day]');
        const link = anchor || event.target.closest('.cycle-stop')?.querySelector('[data-cycle-day]');
        if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        history.replaceState({...history.state, cycleLeft: track.scrollLeft}, '', location.href);
        // Open in place so other dates' unsubmitted drafts survive. Modified
        // clicks still use the dated deep link in a separate tab.
        event.preventDefault();
        return judgmentView.open(link.dataset.cycleDay,true,false);
    };
    function saveView(expanded) {
        const url = new URL(location.href);
        const pinned = selected && (expanded || selected.start !== current?.start);
        if (pinned) url.searchParams.set('cycle',selected.start);
        else url.searchParams.delete('cycle');
        if (pinned && !expanded) url.searchParams.set('cycleView','summary');
        else url.searchParams.delete('cycleView');
        url.hash = 'cycleTrail';
        history.replaceState({...history.state,cycleLeft:null}, '', url);
    }
    function collapse() {
        ++ticket;
        request?.abort();
        request = null;
        opened = null;
        detailPanel.hidden = true;
        lane.replaceChildren();
        reviewJournal.observeCards(lane);
        toggle.setAttribute('aria-expanded','false');
        toggle.removeAttribute('aria-busy');
        toggle.textContent = '查看逐日演绎';
    }
    function selectArchive(archive) {
        collapse();
        selected = archive || null;
        picker.value = selected?.start || '';
        $('archiveSummary').hidden = !selected;
        toggle.hidden = !selected;
        $('archiveReturn').hidden = !selected || selected.start === current?.start;
        if (!selected) {
            $('archiveRange').textContent = $('archiveStatus').textContent = '';
            status.textContent = picker.disabled ? '尚无周期档案，确认周期起点后即可建档。' : '当日尚无已确认周期，可从上方选择其他档案。';
            return;
        }
        status.textContent = '';
        $('archiveName').textContent = selected.headline || selected.name;
        $('archiveRange').textContent = selected.end ? selected.start + ' — ' + selected.end : '起点 ' + selected.start;
        $('archiveStatus').textContent = selected.status;
        $('archiveStatus').dataset.current = String(selected.start === current?.start);
        $('archiveExcerpt').textContent = selected.excerpt || '周期描述待填写';
    }
    function updateOverview(result) {
        opened = result;
        $('archiveName').textContent = result.headline || result.name;
        $('archiveDescription').innerHTML = reviewJournal.overview(result, false);
        $('descriptionStamp').textContent = result.stamp ? '上次修改　' + result.stamp.slice(0,16).replace('T',' ') : '';
        $('archiveRange').textContent = result.end ? result.start + ' — ' + result.end : '起点 ' + result.start;
        $('archiveStatus').textContent = result.status;
        $('archiveExcerpt').textContent = result.excerpt || '周期描述待填写';
    }
    function paintPhases(result) {
        $('cycleCount').textContent = result.days.length + ' 个交易日';
        const rail = $('phaseRail');
        const markup = cyclePhases.legend(result, true);
        if (rail.innerHTML !== markup) rail.innerHTML = markup;
        rail.hidden = !rail.querySelector('button');
        track.style.setProperty('--day-count',Math.max(1,result.days.length));
        cyclePhases.paint(lane, result);
        reviewJournal.observeCards(lane);
    }
    async function open(signal) {
        if (!selected) return;
        collapse();
        const start = selected.start, serial = ticket;
        const controller = request = new AbortController();
        const combined = signal ? AbortSignal.any([signal,controller.signal]) : controller.signal;
        toggle.setAttribute('aria-busy','true');
        status.textContent = '正在读取逐日演绎…';
        let result;
        try {
            result = await api('archive?start=' + encodeURIComponent(start),null,combined);
        } catch (error) {
            if (!combined.aborted && serial === ticket) {
                status.textContent = '逐日演绎读取失败，' + marketLabel(error.message);
                toggle.textContent = '重试逐日演绎';
            }
            return;
        } finally {
            if (serial === ticket) {
                request = null;
                toggle.removeAttribute('aria-busy');
                if (combined.aborted) status.textContent = '';
            }
        }
        if (combined.aborted || serial !== ticket) return;
        updateOverview(result);
        status.textContent = '';
        toggle.setAttribute('aria-expanded','true');
        toggle.textContent = '收起逐日演绎';
        detailPanel.hidden = false;
        $('editDescription').disabled = readOnly;
        $('archiveTrack').hidden = !result.days.length;
        $('archiveEmpty').hidden = !!result.days.length;
        lane.innerHTML = result.days.map(d => card(d,start,data.day,result.mainline)).join('');
        paintPhases(result);
        const left = history.state?.cycleLeft;
        track.scrollLeft = left ?? 0;
        const currentCard = lane.querySelector('.is-current');
        if (left == null && currentCard) {
            const viewport = track.getBoundingClientRect(), cardRect = currentCard.getBoundingClientRect();
            if (cardRect.right > viewport.right) track.scrollLeft += cardRect.right - viewport.right;
        }
        controls();
    }
    picker.onchange = () => {
        selectArchive(data.archives.find(a => a.start === picker.value));
        saveView(false);
    };
    $('archiveReturn').onclick = () => {
        selectArchive(current);
        saveView(false);
        picker.focus({preventScroll:true});
    };
    toggle.onclick = () => {
        if (request) return;
        if (opened) { collapse(); saveView(false); return; }
        saveView(true);
        return open();
    };
    $('editDescription').onclick = e => run(() => reviewJournal.editDescription(opened))(e);
    $('descriptionHistory').onclick = e => run(async () => {
        const cycle = opened;
        const versions = await api('archive/history?start=' + cycle.start);
        if (opened !== cycle) return;
        modal(cycle.name + ' · 修改记录', versions.map(v => '<details><summary>第 ' + v.rev + ' 版　' +
            safe(v.stamp.slice(0,16).replace('T',' ')) + '</summary>' +
            reviewJournal.overview({...v, description:v.body}) + '</details>').join('') || '尚无修改记录');
    })(e);
    return {
        async refreshArchive(signal) {
            if (!opened) {
                if (request && !signal) await open();
                return;
            }
            const start=opened.start, serial=ticket, refresh=++refreshId;
            const result=await api('archive?start='+encodeURIComponent(start),null,signal);
            if (signal?.aborted || serial!==ticket || refresh!==refreshId || opened?.start!==start) return;
            const previousDays = new Map(opened.days.map(d=>[d.day,d]));
            for (const [index,day] of result.days.entries()) {
                const anchor=lane.querySelector('[data-cycle-day="'+CSS.escape(day.day)+'"]');
                const existing=anchor?.closest('.cycle-stop');
                const fragment=document.createElement('template');
                fragment.innerHTML=card(day,start,data.day,result.mainline);
                const fresh=fragment.content.firstElementChild;
                if (!existing) {
                    lane.insertBefore(fresh,lane.children[index] || null);
                    continue;
                }
                const priorDay = previousDays.get(day.day);
                // Compare the saved inputs, since the visible markup also reflects sorting and disclosure state.
                if (result.mainline!==opened.mainline || !priorDay ||
                    ['node','tags','journal','cycle_lines','inherited_focus'].some(key=>
                        JSON.stringify(priorDay[key])!==JSON.stringify(day[key]))) {
                    existing.querySelector('header').replaceWith(fresh.querySelector('header'));
                    const body = existing.querySelector('.day-body'), updated = fresh.querySelector('.day-body');
                    const scroll = body.scrollTop;
                    body.replaceChildren(...Array.from(updated.children).filter(el=>!el.matches('.daily-more')),
                        body.querySelector('.daily-more'));
                    body.scrollTop = scroll;
                }
                for (const selector of ['.day-themes','.cycle-market']) {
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
            const dates = new Set(result.days.map(day => day.day));
            for (const item of Array.from(lane.children)) {
                if (!dates.has(item.querySelector('[data-cycle-day]').dataset.cycleDay)) item.remove();
            }
            $('archiveTrack').hidden = !dates.size;
            $('archiveEmpty').hidden = !!dates.size;
            if (result.end !== opened.end || result.revision !== opened.revision || result.status !== opened.status) {
                updateOverview(result);
            } else {
                opened.days = result.days;
            }
            paintPhases(result);
            controls();
        },
        draw(model) {
            const rows = model.archives;
            current = rows.find(a => a.start <= model.day && a.status !== '起点已撤销') || null;
            const pinned = new URL(location.href).searchParams.get('cycle');
            const requested = pinned && rows.find(a => a.start === pinned);
            picker.disabled = !rows.length;
            picker.replaceChildren(...rows.map(a => new Option(a.start + (a.headline ? ' · ' +
                Array.from(a.headline).slice(0,24).join('') : '') + ' · ' + a.status,a.start)));
            if (!current) picker.prepend(new Option(rows.length ? '请选择周期' : '暂无周期',''));
            selectArchive(requested || current);
            if (pinned && !requested) status.textContent = '当前空间未找到链接指定的周期。' + status.textContent;
        },
        async restore(signal) {
            const query = new URL(location.href).searchParams;
            if (selected && selected.start === query.get('cycle') && query.get('cycleView') !== 'summary') await open(signal);
        }
    };
})();
