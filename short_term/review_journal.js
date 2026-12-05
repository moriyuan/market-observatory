const reviewJournal = (() => {
    const dialog = $('journalDialog');
    const fields = $('journalFields');
    let target, revision, changed = false, saving = false, editTicket = 0;
    const cycleFields = {mainline:'周期主线', leaders:'周期龙头', height:'周期高度', description:'周期描述'};
    const dayFields = {market:'盘面演绎', profit:'赚钱效应体现'};

    function overview(archive, includePhases = true) {
        const fields = includePhases ? {...cycleFields, phases:'周期阶段划分'} : cycleFields;
        const cells = Object.entries(fields).map(([key,title]) => {
            const text = key === 'phases' ? cyclePhases.legend(archive)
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
        day = '', inheritedFocus} = {}) {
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
        const themes = dailyThemes(node,journal.groups || [],focus);
        const extra = new Set((node.leaders || '').split(/[、,，;；\n]+/).map(x => x.trim()).filter(Boolean));
        for (const s of [...(focus.roster || []),...(journal.groups || []).flatMap(g=>g.stocks || [])]) {
            for (const key of [s.name,s.code,[s.code,s.name].join(' ')]) extra.delete(key);
        }
        function identity(s) {
            const role = reviewFocus.identity(s);
            return role ? ' <small class="stock-identity">'+safe(role)+'</small>' : '';
        }
        let index = 0;
        function stockGroup(stocks, compact, label = '核心个股') {
            const pool = StockPoolSort.pool(scope + '-group-' + index++);
            const controls = stocks.length ? stockControls(pool) : '';
            const listLabel = compact ? ' role="group" aria-label="' + label + '"' : '';
            const stockList = '<div data-journal-stocks' + (compact ? ' data-front-list' : '') + listLabel + '>' +
                pool.rows(stocks.map((s,i)=>({...s,index:i}))).map(s => {
                    const notes = [s.cycleFront && '周期前排',s.quoteConflict && '历史报价不一致'].filter(Boolean).join(' · ');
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
        function topicDetails(topic, roster, isMain) {
            const rows = new Map();
            function add(stock, cycleFront = false) {
                // An unidentified stock has no reliable key for deduplication.
                const key = stock.code || Symbol();
                const prior = rows.get(key);
                const change = Number.isFinite(stock.change) ? stock.change : null;
                if (!prior) {
                    rows.set(key,{...stock,change,cycleFront});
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
            for (const stock of roster) add(stock,true);
            for (const group of topic.groups) for (const stock of group.stocks || []) add(stock);
            const forms = [...new Set(topic.groups.map(g=>g.form).filter(Boolean))].join(' · ');
            const states = topic.name ? '' : [...new Set(topic.groups.map(g=>g.state).filter(Boolean))].join(' · ');
            const evidence = topic.groups.filter(g=>g.evidence?.trim()).map(g=>
                '<p class="topic-evidence">' + reviewText.render(g,'evidence') + '</p>').join('');
            const stocks = [...rows.values()];
            let sort = '', stockList = '';
            if (isMain) {
                const front = stocks.filter(s=>s.cycleFront);
                const representatives = stocks.filter(s=>!s.cycleFront);
                const selected = cycle ? representatives.filter(s=>s.code && s.change>0)
                    .sort((a,b)=>b.change-a.change).slice(0,3) : representatives;
                stockList = topicStockSection(front,'主线前排') +
                    topicStockSection(selected,cycle ? '当日强势' : '当日代表股');
            } else if (stocks.length) {
                ({sort,stockList} = stockGroup(stocks,true));
            }
            if (!stockList && !forms && !states && !evidence) return '<p class="topic-missing">暂无补充记录</p>';
            const heading = forms || states || sort ? '<div class="topic-form-name">' +
                (forms ? '<b>' + safe(forms) + '</b>' : '') +
                (states ? '<span class="profit-state">' + safe(states) + '</span>' : '') +
                sort + '</div>' : '';
            return '<div class="daily-form topic-form" data-journal-group>' +
                heading + evidence + stockList + '</div>';
        }
        const groups = [], watch = [];
        for (const t of themes.values()) {
            const badge = reviewFocus.badges(focus,t.name,cycle);
            if (!showTracked && !badge && !t.groups.length) continue;
            const title = '<b>' + safe(t.name || (cycle ? '独立形式' : '未关联题材')) + '</b>' +
                badge + (t.carrier && !badge ? '<small class="daily-carrier">载体</small>' : '') +
                (!t.name ? '' : t.conflict ? '<span class="daily-conflict">待核对 · ' + safe(t.conflict) + '</span>' :
                    t.state ? '<span class="profit-state">' + safe(t.state) + '</span>' :
                        badge || cycle ? '<small class="profit-state">待判断</small>' : '');
            const isMain = !!t.name && t.name===focus.mainline;
            const roster = isMain ? (focus.roster || []) : [];
            if (badge || t.groups.length) {
                const codes = new Set(roster.map(s=>s.code));
                const details = !showTracked ? topicDetails(t,roster,isMain) :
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
        fields.innerHTML = html;
        if (edit.archive?.end) edit.phases = cyclePhases.edit($('phaseEditor'), edit.archive);
        $('textTools').hidden = focus === 'phases';
        fields.parentElement.scrollTop = 0;
        if (!dialog.open) dialog.showModal();
        const first = focus === 'phases' ? '#phaseEditor input, #phaseEditor button' : '[data-rich="' + focus + '"]';
        fields.querySelector(first)?.focus();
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
            const inputs = Object.entries(cycleFields).map(([key,title]) => reviewText.editor(archive,key,title));
            html = '<div class="cycle-edit">' + inputs.join('') + '</div>';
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
        fields.inert = true;
        $('journalError').textContent = '';
        try {
            if (target.type === 'archive') {
                const content = target.phaseOnly ? {description:target.archive.description}
                    : reviewText.collect(fields,Object.keys(cycleFields));
                if (target.phases) content.phases = target.phases();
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
