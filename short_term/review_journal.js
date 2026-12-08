const reviewJournal = (() => {
    const dialog = $('journalDialog');
    const fields = $('journalFields');
    let target, revision, changed = false, saving = false, editTicket = 0;
    const cycleFields = {mainline:'周期主线', leaders:'周期龙头', height:'周期高度', description:'周期描述'};
    const dayFields = {market:'盘面演绎', profit:'赚钱效应体现'};

    function overview(archive, includePhases = true) {
        const lines = archive.cycle_lines ?? archive.legacy_cycle_lines;
        const leaders = [...new Map((lines || []).flatMap(line=>line.stocks)
            .filter(stock=>stock.leader).map(stock=>[stock.code,stock.name])).values()];
        const fields = includePhases ? {...cycleFields, phases:'周期阶段划分'} :
            {mainline:cycleFields.mainline,leaders:cycleFields.leaders,description:cycleFields.description};
        const cells = Object.entries(fields).map(([key,title]) => {
            const text = key === 'mainline' && !includePhases && lines?.length ? lines.map(line=>safe(line.name)).join('、') :
                key === 'mainline' && lines?.length ? lines.map(line=>
                '<b>'+safe(line.name)+'</b> '+line.stocks.map(s=>safe(s.name)+' '+safe(s.code)+
                    (s.identity ? ' <small class="stock-identity">'+safe(s.identity)+'</small>' : '')).join('、')).join('<br>') :
                key === 'leaders' && archive.cycle_lines != null ? (leaders.length ? leaders.map(safe).join('、') : '尚未标记')+
                    (includePhases && archive.leaders ? '<small class="cycle-legacy-leaders">以往手填：'+reviewText.render(archive,key)+'</small>' : '') :
                key === 'phases' ? cyclePhases.legend(archive)
                : reviewText.render(archive,key) || '<span class="awaiting-note">待填写</span>';
            const content = '<span class="overview-label">' + title + '</span><span class="overview-value">' + text + '</span>';
            return '<div>' + content + '</div>';
        });
        return '<div class="cycle-overview">' + cells.join('') + '</div>';
    }

    function stockControls(pool) {
        return pool.button('change','涨幅') + pool.reset('记录顺序');
    }
    document.addEventListener('stockorderchange', event => {
        const group = event.target.closest('[data-journal-group]');
        if (!group) return;
        const pool = event.detail;
        const list = group.querySelector('[data-journal-stocks]');
        const items = [...list.children].sort((a,b) => Number(a.dataset.index) - Number(b.dataset.index));
        const ordered = pool.rows(items, el => el.dataset.change === '' ? null : Number(el.dataset.change), el => el.dataset.code);
        list.replaceChildren(...ordered);
        group.querySelector('[data-journal-order]').innerHTML = stockControls(pool);
    });
    const openNotes = new Set();
    const fullModeCollapsed = new Set();
    let previewObserver;

    function firstSentence(journal, field) {
        const original = journal[field], text = original.trim();
        const paragraph = text.split(/[\r\n\u2028\u2029]/,1)[0].trimEnd();
        const stop = /(?:[。！？!?…]|[.．](?![0-9０-９]))[。！？!?….．\p{Pe}\p{Pf}"']*/u.exec(paragraph);
        const sentence = stop ? paragraph.slice(0,stop.index + stop[0].length) : paragraph;
        // Saved ranges count Unicode code points, not UTF-16 units.
        const from = Array.from(original.slice(0,original.length - original.trimStart().length)).length;
        const to = from + Array.from(sentence).length;
        const marks = (journal.formats?.[field] || []).filter(m => m.end > from && m.start < to)
            .map(m => ({...m,start:Math.max(from,m.start)-from,end:Math.min(to,m.end)-from}));
        return {html:reviewText.render({[field]:sentence,formats:{[field]:marks}},field), more:sentence.length < text.length};
    }
    function cycleNote(journal, scope, field, title) {
        if (!journal[field].trim()) return '';
        const first = firstSentence(journal,field);
        const key = scope + '-' + field, id = safe(key);
        const button = (label,open,suffix = '') => '<button type="button" class="note-toggle" aria-controls="' + id +
            '" aria-expanded="' + open + '" aria-label="' + label + ' ' + safe(scope.slice(-10)) + ' ' + title + suffix + '">' + label + '</button>';
        return '<div class="journal-entry cycle-note" data-note-key="' + id + '"' +
            (first.more ? ' data-more' : ' data-measure') + (first.more && openNotes.has(key) ? ' data-open' : '') +
            (fullModeCollapsed.has(key) ? ' data-closed' : '') +
            '><h4>' + title + button('收起',true,'（段首）') + '</h4>' +
            '<p class="note-preview"><span class="note-first">' + first.html + '</span>' + button('展开',false) + '</p>' +
            '<p id="' + id + '" class="note-full">' + reviewText.render(journal,field) + ' ' + button('收起',true) + '</p></div>';
    }
    function observeCards(lane) {
        previewObserver ??= new ResizeObserver(entries => {
            const previews = entries.map(e => e.target).filter(p => p.clientWidth);
            // Test the width without reserving space for an existing button.
            for (const p of previews) p.firstElementChild.style.flex = '0 0 100%';
            const clipped = previews.map(p => p.firstElementChild.scrollHeight > p.firstElementChild.clientHeight + 1);
            previews.forEach((p,i) => {
                p.firstElementChild.style.flex = '';
                const note = p.parentElement;
                note.toggleAttribute('data-more',clipped[i]);
                note.toggleAttribute('data-open',clipped[i] && openNotes.has(note.dataset.noteKey));
            });
        });
        previewObserver.disconnect();
        for (const p of lane.querySelectorAll('[data-measure] .note-preview')) previewObserver.observe(p);
    }
    document.addEventListener('click', event => {
        const button = event.target.closest('.note-toggle');
        const note = button?.closest('.cycle-note');
        if (!note) return;
        const open = button.getAttribute('aria-expanded') === 'false';
        const full = note.closest('#archiveTrack').dataset.reading === 'full';
        const states = full ? fullModeCollapsed : openNotes;
        const retain = full ? !open : open;
        note.toggleAttribute(full ? 'data-closed' : 'data-open',retain);
        if (retain) states.add(note.dataset.noteKey);
        else states.delete(note.dataset.noteKey);
        note.querySelector(open ? 'h4 .note-toggle' : '.note-preview .note-toggle').focus({preventScroll:open});
    });
    function summary(journal, scope, node, {showTracked = false, cycleName = '', cycleStart = '',
        day = '', inheritedFocus, cycleLines} = {}) {
        const cycle = scope.startsWith('cycle-');
        const paragraphs = Object.entries(dayFields).filter(([key]) => journal[key]).map(([key,title]) => {
            if (cycle) return cycleNote(journal,scope,key,title);
            return '<div class="journal-entry"><h4>' + title + '</h4><p>' +
                (reviewText.render(journal,key) || '<span class="awaiting-note">待记录</span>') + '</p></div>';
        }).join('');
        const saved = journal.focus;
        // Author-confirmed alias for this archive's original six sessions.
        const alias = !showTracked && cycleStart && reviewFocus.archiveAlias(cycleStart,cycleName,day);
        const legacyMatch = !showTracked && cycleName && journal.groups?.some(g=>g.theme===cycleName);
        const inherited = !showTracked && inheritedFocus?.roster?.length && Object.keys(journal).length &&
            inheritedFocus.start === cycleStart && inheritedFocus.mainline === cycleName;
        let focus = saved || (inherited ? inheritedFocus : legacyMatch ? {mainline:cycleName} : {});
        if (alias && (!focus.start || focus.start === cycleStart) &&
            (!focus.mainline || focus.mainline === cycleName) && (!focus.alias || focus.alias === alias) &&
            (focus.mainline === cycleName || journal.groups?.some(g=>g.theme===alias))) {
            focus = {...focus, mainline:cycleName, alias,
                strongest:focus.strongest === alias ? cycleName : focus.strongest};
        }
        if (cycleLines) {
            const names = new Set(cycleLines.map(line=>line.name));
            let mainline = '', alias = '';
            if (focus.alias && focus.mainline && (!focus.start || focus.start===cycleStart)) {
                if (names.has(focus.mainline) && !names.has(focus.alias)) [mainline,alias] = [focus.mainline,focus.alias];
                if (names.has(focus.alias) && !names.has(focus.mainline)) [mainline,alias] = [focus.alias,focus.mainline];
            }
            focus = {...focus, mainline, alias, roster:[],cycle_lines:cycleLines};
            focus.strongest = reviewFocus.canonical(focus,focus.strongest);
        }
        const themes = dailyThemes(node,journal.groups || [],focus);
        const extra = new Set((node.leaders || '').split(/[、,，;；\n]+/).map(x => x.trim()).filter(Boolean));
        for (const s of [...(focus.roster || []),...(cycleLines || []).flatMap(line=>line.stocks),
            ...(journal.groups || []).flatMap(g=>g.stocks || [])]) {
            for (const key of [s.name,s.code,[s.code,s.name].join(' ')]) extra.delete(key);
        }
        function identity(s) {
            const role = reviewFocus.identity(s);
            return role ? ' <small class="stock-identity">'+safe(role)+'</small>' : '';
        }
        let index = 0;
        function stockGroup(stocks, compact, label = '当日代表股') {
            const pool = StockPoolSort.pool(scope + '-group-' + index++);
            const controls = stocks.length ? stockControls(pool) : '';
            const listLabel = compact ? ' role="group" aria-label="' + label + '"' : '';
            const stockList = '<div data-journal-stocks' + (compact ? ' data-front-list' : '') + listLabel + '>' +
                pool.rows(stocks.map((s,i)=>({...s,index:i}))).map(s => {
                    const notes = s.quoteConflict ? '历史报价不一致' : '';
                    return '<span class="carrier-stock" data-index="' + s.index + '" data-code="' + safe(s.code || '') +
                    '" data-change="' + (Number.isFinite(s.change) ? s.change : '') + '"' +
                    (notes ? ' title="' + notes + '"' : '') + '>' +
                    (compact ? '<span class="front-title">' : '') + safe(s.name || '名称待补') + identity(s) +
                    (compact ? '</span> <span class="front-quote">' : ' ') + '<small>' + safe(s.code || '代码待核') + '</small>' + (compact ? ' ' : '　') +
                    '<span class="' + cycleDirectionClass(s.change) + '">' +
                    (s.change == null ? '—' : (s.change > 0 ? '+' : '') + pct(s.change)) + '</span>' + (compact ? '</span>' : '') + '</span>';
                }).join('') + '</div>';
            return {sort:'<span data-journal-order>' + controls + '</span>',stockList};
        }
        function direction(g, hiddenCodes = new Set(), front = false) {
            const stocks = (g.stocks || []).filter(s=>!hiddenCodes.has(s.code));
            if (!stocks.length && !g.evidence && !g.form) return '';
            const state = !g.theme && g.state ? '<span class="profit-state">'+safe(g.state)+'</span>' : '';
            const {sort,stockList} = stockGroup(stocks,front);
            return '<div class="daily-form" data-journal-group><b>' + safe(g.form) + '</b> ' +
                state + ' ' + sort + '<p>' + reviewText.render(g,'evidence') + '</p>' + stockList + '</div>';
        }
        function topicStockSection(stocks, label) {
            if (!stocks.length) return '';
            const {sort,stockList} = stockGroup(stocks,true,label);
            return '<div class="topic-stock-section" data-journal-group><div class="topic-form-name"><b>' +
                label + '</b>' + sort + '</div>' + stockList + '</div>';
        }
        function topicDetails(topic, coreStocks) {
            const rows = new Map();
            function add(stock) {
                // An unidentified stock has no reliable key for deduplication.
                const key = stock.code || Symbol();
                const prior = rows.get(key);
                const change = Number.isFinite(stock.change) ? stock.change : null;
                if (!prior) {
                    rows.set(key,{...stock,change});
                    return;
                }
                if (!prior.quoteConflict && change !== null) {
                    prior.quoteConflict = prior.change !== null && prior.change !== change;
                    prior.change = prior.quoteConflict ? null : change;
                }
                prior.name ||= stock.name;
                prior.identity ??= stock.identity;
                prior.leader ||= stock.leader;
            }
            for (const group of topic.groups) for (const stock of group.stocks || []) add(stock);
            const forms = [...new Set(topic.groups.map(g=>g.form).filter(Boolean))].join(' · ');
            const states = topic.name ? '' : [...new Set(topic.groups.map(g=>g.state).filter(Boolean))].join(' · ');
            const evidence = topic.groups.filter(g=>g.evidence?.trim()).map(g=>
                '<p class="topic-evidence">' + reviewText.render(g,'evidence') + '</p>').join('');
            const stocks = [...rows.values()];
            const stockList = topicStockSection(coreStocks,'主线核心股') + topicStockSection(stocks,'当日代表股');
            if (!stockList && !forms && !states && !evidence) return '<p class="topic-missing">暂无补充记录</p>';
            const heading = forms || states ? '<div class="topic-form-name">' +
                (forms ? '<b>' + safe(forms) + '</b>' : '') +
                (states ? '<span class="profit-state">' + safe(states) + '</span>' : '') +
                '</div>' : '';
            return '<div class="daily-form topic-form" data-journal-group>' +
                heading + evidence + stockList + '</div>';
        }
        const groups = [], watch = [];
        for (const t of themes.values()) {
            const badge = reviewFocus.badges(focus,t.name);
            if (!showTracked && !badge && !t.groups.length) continue;
            const title = '<b>' + safe(t.name || (cycle ? '独立形式' : '未关联题材')) + '</b>' +
                badge + (t.carrier && !badge ? '<small class="daily-carrier">载体</small>' : '') +
                (!t.name ? '' : t.conflict ? '<span class="daily-conflict">待核对 · ' + safe(t.conflict) + '</span>' :
                    t.state ? '<span class="profit-state">' + safe(t.state) + '</span>' :
                        badge || cycle ? '<small class="profit-state">待判断</small>' : '');
            const shared = cycleLines?.find(line=>line.name===t.name);
            const isMain = !!shared || !!t.name && t.name===focus.mainline;
            const roster = shared?.stocks || (isMain ? (focus.roster || []) : []);
            if (badge || t.groups.length) {
                const codes = new Set(roster.map(s=>s.code));
                const details = !showTracked ? topicDetails(t,shared?.stocks || []) :
                    t.groups.map(g=>direction(g,codes,isMain && !roster.length)).join('') +
                    (roster.length ? direction({theme:t.name,form:'主线前排',stocks:roster},undefined,true) : '');
                groups.push('<li' + (showTracked ? '' : ' data-topic-card') + '><div class="direction-title">' + title + '</div>' +
                    details + '</li>');
            }
            else watch.push('<span>' + title + '</span>');
        }
        const forms = (node.forms || []).filter(f => !(journal.groups || []).some(g => g.form === f));
        const pair = (key,value) => value ? '<p><small>' + key + '　</small>' + safe(value) + '</p>' : '';
        const links = Object.entries(node.links || {}).filter(([,v]) => v).map(([k,v]) => k + ' · ' + v).join('、');
        const assessment = [journal.market,journal.profit].includes(node.assessment) ? '' : node.assessment;
        const more = pair('补充观点',assessment) + pair('节点关联',links);
        return '<div class="journal-read">' + paragraphs +
            (groups.length ? '<ul class="profit-list">' + groups.join('') + '</ul>' : '') +
            (watch.length ? '<div class="daily-watch"><small>跟踪题材</small>' + watch.join('') + '</div>' : '') +
            pair('其他形式',forms.join('、')) + pair('其他龙头',[...extra].join('、')) +
            (more ? '<details class="daily-more"><summary>补充记录</summary>' + more + '</details>' : '') + '</div>';
    }
    function show(edit, title, rev, html, focus) {
        target = edit;
        revision = rev;
        changed = false;
        $('journalTitle').textContent = title;
        $('journalError').textContent = '';
        $('journalSave').disabled = false;
        const toolbar = $('textTools');
        $('journalTitle').after(toolbar);
        fields.innerHTML = html;
        fields.querySelector('[data-cycle-format]')?.append(toolbar);
        if (!edit.phaseOnly) edit.lines = editCycleLines($('cycleLineEditor'),edit.archive,()=>{
            changed = true;
            edit.linesEdited = true;
        },data.day);
        if (edit.archive?.end) edit.phases = cyclePhases.edit($('phaseEditor'), edit.archive);
        $('textTools').hidden = focus === 'phases';
        fields.parentElement.scrollTop = 0;
        if (!dialog.open) dialog.showModal();
        const first = focus === 'phases' ? '#phaseEditor input, #phaseEditor button' :
            focus === 'mainline' ? '[data-line-select][aria-pressed=true], [data-line-entry]:not([hidden]) input' : '[data-rich="' + focus + '"]';
        fields.querySelector(first)?.focus({preventScroll:true});
    }
    async function editDescription(archive, focus = 'mainline') {
        const serial = ++editTicket;
        await save();
        if (serial !== editTicket) return;
        reviewText.prepare();
        const phaseOnly = focus === 'phases';
        const heading = phaseOnly ? '周期阶段划分' : '编辑周期';
        let html = '';
        if (!phaseOnly) {
            html = '<div id="cycleLineEditor"><section aria-labelledby="lineHeading"><header><h3 id="lineHeading">周期主线</h3>'+
                '<button type="button" data-new-line>＋ 添加主线</button></header>'+
                '<div class="line-choices" data-line-choices></div><div data-line-entry>'+
                '<label for="cycleThemeName">主线题材名称</label><div class="line-entry-controls">'+
                '<input id="cycleThemeName" data-line-name maxlength="150" autocomplete="off" placeholder="输入题材名称">'+
                '<button type="button" class="accent" data-confirm-line>确认主线</button>'+
                '<button type="button" data-cancel-line>取消</button></div><small data-line-error role="alert"></small></div></section>'+
                '<section class="cycle-roster" aria-labelledby="coreHeading"><header><div><h3 id="coreHeading">主线核心个股</h3>'+
                '<small data-core-context></small></div></header><ul data-line-stocks></ul><p data-core-empty></p>'+
                '<button type="button" class="stock-add" data-add-core>＋ 添加核心个股</button></section></div>'+
                '<section class="cycle-notes"><details class="cycle-format"><summary>文字格式</summary><div data-cycle-format></div></details>'+reviewText.editor(archive,'description','周期描述')+
                reviewText.editor(archive,'height','周期高度')+
                '<details'+(archive.leaders?'':' hidden')+'><summary>以往手填的龙头记录</summary>'+
                reviewText.editor(archive,'leaders','原始记录')+'</details></section>';
            if (archive.end) html += '<h3 class="phase-heading">周期阶段划分</h3>';
        }
        if (archive.end) html += '<div id="phaseEditor"></div>';
        show({type:'archive', day:archive.start, archive, phaseOnly}, heading + ' · ' + archive.start,
            archive.revision, html, focus);
    }
    function close() {
        if (saving) return;
        changed = false;
        dialog.close();
    }
    fields.oninput = fields.onchange = () => { changed = true; };
    $('journalForm').onsubmit = async e => {
        e.preventDefault();
        if (saving) return;
        saving = true;
        $('journalSave').disabled = true;
        $('journalError').textContent = '';
        try {
            if (target.type === 'archive') {
                const content = target.phaseOnly ? {description:target.archive.description}
                    : reviewText.collect(fields,Object.keys(cycleFields).filter(key=>key!=='mainline'));
                if (target.lines) {
                    fields.inert = true;
                    const lines = await target.lines();
                    content.mainline = target.archive.mainline || '';
                    if (target.linesEdited || target.archive.cycle_lines != null) {
                        content.cycle_lines = lines;
                        content.mainline = lines.map(line=>line.name).join('、');
                    }
                    if (content.mainline===target.archive.mainline && target.archive.formats?.mainline)
                        content.formats.mainline = target.archive.formats.mainline;
                }
                if (target.phases) content.phases = target.phases();
                fields.inert = true;
                await cycleBoundary.submit('archive?start=' + target.day,
                    {revision, boundary_version:data.boundary_version, ...content});
            }
            saving = false;
            close();
            history.replaceState({...history.state,cycleLeft:$('cycleDays').scrollLeft},'',location.href);
            await load(data.day,false,followLatest);
            message('已保存');
        } catch (error) {
            if (dialog.open) $('journalError').textContent = marketLabel(error.message);
            else message(error.message);
        } finally {
            saving = false;
            fields.inert = false;
            $('journalSave').disabled = false;
        }
    };
    $('journalCancel').onclick = close;
    dialog.oncancel = e => {
        if (changed || saving) { e.preventDefault(); $('journalError').textContent = '编辑内容仍在这里，可保存或点击取消放弃。'; }
    };
    window.addEventListener('beforeunload', e => {
        if (dialog.open && (changed || saving)) { e.preventDefault(); e.returnValue = ''; }
    });
    return {overview,summary,observeCards,editDescription};
})();
