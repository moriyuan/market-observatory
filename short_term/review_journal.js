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
    let previewObserver;

    function marketExcerpt(journal) {
        const original = journal.market, text = original.trim();
        const paragraph = text.split(/[\r\n\u2028\u2029]/,1)[0].trimEnd();
        const stop = /(?:[。！？!?…]|[.．](?![0-9０-９]))[。！？!?….．\p{Pe}\p{Pf}"']*/u.exec(paragraph);
        const market = stop ? paragraph.slice(0,stop.index + stop[0].length) : paragraph;
        // Saved ranges count Unicode code points, not UTF-16 units.
        const from = Array.from(original.slice(0,original.length - original.trimStart().length)).length;
        const to = from + Array.from(market).length;
        const marks = (journal.formats?.market || []).filter(m => m.end > from && m.start < to)
            .map(m => ({...m,start:Math.max(from,m.start)-from,end:Math.min(to,m.end)-from}));
        return {html:reviewText.render({market,formats:{market:marks}},'market'), more:market.length < text.length};
    }
    function marketNote(journal, scope) {
        if (!journal.market.trim()) return '';
        const first = marketExcerpt(journal), id = safe(scope) + '-market';
        const button = (label,open) => '<button type="button" class="market-toggle" aria-controls="' + id +
            '" aria-expanded="' + open + '" aria-label="' + label + ' ' + safe(scope.slice(-10)) + ' 盘面演绎">' + label + '</button>';
        return '<div class="journal-entry cycle-market-note" data-market-key="' + safe(scope) + '"' +
            (first.more ? ' data-more' : ' data-measure') + (first.more && openNotes.has(scope) ? ' data-open' : '') +
            '><h4>' + dayFields.market + button('收起',true) + '</h4>' +
            '<p class="market-preview"><span class="market-first">' + first.html + '</span>' + button('展开',false) + '</p>' +
            '<p id="' + id + '" class="market-full">' + reviewText.render(journal,'market') + '</p></div>';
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
                note.toggleAttribute('data-open',clipped[i] && openNotes.has(note.dataset.marketKey));
            });
        });
        previewObserver.disconnect();
        for (const p of lane.querySelectorAll('[data-measure] .market-preview')) previewObserver.observe(p);
    }
    document.addEventListener('click', event => {
        const note = event.target.closest('.market-toggle')?.closest('.cycle-market-note');
        if (!note) return;
        const open = note.toggleAttribute('data-open');
        if (open) openNotes.add(note.dataset.marketKey);
        else openNotes.delete(note.dataset.marketKey);
        note.closest('.day-body').scrollTop = 0;
        note.querySelector('[aria-expanded="' + open + '"]').focus({preventScroll:true});
    });
    function summary(journal, scope, node, {showTracked = false, cycleName = ''} = {}) {
        const paragraphs = Object.entries(dayFields).filter(([key]) => journal[key]).map(([key,title]) => {
            if (scope.startsWith('cycle-') && key === 'market') return marketNote(journal,scope);
            return '<div class="journal-entry"><h4>' + title + '</h4><p>' +
                (reviewText.render(journal,key) || '<span class="awaiting-note">待记录</span>') + '</p></div>';
        }).join('');
        // Old journals retain their own stocks and roles. Only project an exact
        // match for display, never a later roster or an inferred strongest theme.
        const legacyMatch = !showTracked && cycleName && journal.groups?.some(g=>g.theme===cycleName);
        const focus = journal.focus || (legacyMatch ? {mainline:cycleName} : {});
        const themes = dailyThemes(node,journal.groups || [],focus);
        const leaders = new Set((node.leaders || '').split(/[、,，;；\n]+/).map(x => x.trim()).filter(Boolean));
        const extra = new Set(leaders);
        function identity(s) {
            const names = [s.name,s.code,[s.code,s.name].join(' ')];
            for (const key of names) extra.delete(key);
            const role = reviewFocus.identity(s, leaders);
            return role ? ' <small class="stock-identity">'+safe(role)+'</small>' : '';
        }
        let index = 0;
        function direction(g, hiddenCodes = new Set(), front = false) {
            const pool = StockPoolSort.pool(scope + '-group-' + index++);
            const stocks = (g.stocks || []).filter(s=>!hiddenCodes.has(s.code)).map((s,i) => ({...s, index:i}));
            if (!stocks.length && !g.evidence && !g.form) return '';
            const controls = stocks.length ? stockControls(pool) : '';
            return '<div class="daily-form" data-journal-group><b>' + safe(g.form) + '</b> ' +
                (!g.theme && g.state ? '<span class="profit-state">'+safe(g.state)+'</span> ' : '') +
                '<span data-journal-order>' + controls + '</span><p>' + reviewText.render(g,'evidence') + '</p><div data-journal-stocks' + (front ? ' data-front-list' : '') + '>' +
                pool.rows(stocks).map(s => '<span class="carrier-stock" data-index="' + s.index + '" data-code="' + safe(s.code || '') +
                    '" data-change="' + (Number.isFinite(s.change) ? s.change : '') + '">' +
                    (front ? '<span class="front-title">' : '') + safe(s.name || '名称待补') + identity(s) +
                    (front ? '</span> <span class="front-quote">' : ' ') + '<small>' + safe(s.code || '代码待核') + '</small>' + (front ? ' ' : '　') +
                    '<span class="' + cycleDirectionClass(s.change) + '">' +
                    (s.change == null ? '—' : (s.change > 0 ? '+' : '') + pct(s.change)) + '</span>' + (front ? '</span>' : '') + '</span>').join('') +
                '</div></div>';
        }
        const groups = [], watch = [];
        for (const t of themes.values()) {
            const badge = reviewFocus.badges(focus,t.name);
            if (!showTracked && !badge && !t.groups.length) continue;
            const title = '<b>' + safe(t.name || '未关联题材') + '</b>' +
                badge + (t.carrier && !badge ? '<small class="daily-carrier">载体</small>' : '') +
                (!t.name ? '' : t.conflict ? '<span class="daily-conflict">待核对 · ' + safe(t.conflict) + '</span>' :
                    t.state ? '<span class="profit-state">' + safe(t.state) + '</span>' : badge ? '<small>待判断</small>' : '');
            const roster = t.name && t.name===focus.mainline ? (focus.roster || []) : [];
            const codes = new Set(roster.map(s=>s.code));
            if (badge || t.groups.length) groups.push('<li><div class="direction-title">' + title + '</div>' +
                t.groups.map(g=>direction(g,codes,Boolean(t.name && t.name===focus.mainline && !roster.length))).join('') +
                (roster.length ? direction({theme:t.name,form:'主线前排',stocks:roster}, undefined, true) : '') + '</li>');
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
            if (dialog.open) $('journalError').textContent = error.message;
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
