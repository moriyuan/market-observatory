const reviewJournal = (() => {
    const dialog = $('journalDialog');
    const fields = $('journalFields');
    let target, revision, changed = false, saving = false, suggestTimer, searchTicket = 0, editTicket = 0;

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
    function summary(journal = {}, scope) {
        const paragraph = (title, text) => '<div class="journal-entry"><small>' + title + '</small><p>' + safe(text || '待记录') + '</p></div>';
        const groups = (journal.groups || []).map((g,index) => {
            const pool = StockPoolSort.pool(scope + '-group-' + index);
            const stocks = (g.stocks || []).map((s,i) => ({...s, index:i}));
            const controls = stocks.length ? stockControls(pool) : '';
            return '<li data-journal-group><b>' + safe([g.theme,g.form].filter(Boolean).join(' · ')) +
                '</b> <span data-journal-order>' + controls + '</span><p>' + safe(g.evidence || '') + '</p><div data-journal-stocks>' +
                pool.rows(stocks).map(s => '<span class="carrier-stock" data-index="' + s.index + '" data-code="' + safe(s.code || '') +
                    '" data-change="' + (Number.isFinite(s.change) ? s.change : '') + '">' + safe(s.name || '名称待补') +
                    ' <small>' + safe(s.code || '代码待核') + '</small>　' +
                    (s.change == null ? '涨幅待补' : (s.change > 0 ? '+' : '') + pct(s.change)) + '</span>').join('') +
                '</div></li>';
        }).join('');
        return '<div class="journal-read">' + paragraph('盘面发生了什么',journal.market) +
            paragraph('赚钱效应如何变化',journal.profit) + (groups ? '<ul class="profit-list">' + groups + '</ul>' : '') +
            (journal.stamp ? '<small>记录于 ' + safe(journal.stamp.slice(0,16).replace('T',' ')) + '</small>' : '') + '</div>';
    }
    function stockRow(stock = {}) {
        return '<div class="stock-row"><input data-stock list="journalStockHints" maxlength="165" aria-label="代表个股代码或名称" placeholder="输入代码或名称，可手动录入" value="' +
            safe([stock.code,stock.name].filter(Boolean).join(' ')) + '"><button type="button" data-remove-stock aria-label="移除个股">移除</button></div>';
    }
    function groupRow(g = {}) {
        return '<fieldset class="profit-group"><legend>赚钱方向</legend><div class="profit-pair"><label>题材<input data-theme maxlength="150" value="' +
            safe(g.theme) + '"></label><label>赚钱形式<input data-form maxlength="150" list="journalForms" placeholder="例如：大容量趋势" value="' +
            safe(g.form) + '"></label></div><label>表现依据<textarea data-evidence rows="2" maxlength="6000">' +
            safe(g.evidence) + '</textarea></label><label>代表个股</label><div class="stock-rows">' +
            (g.stocks || []).map(stockRow).join('') + '</div><div class="actions"><button type="button" data-add-stock>添加个股</button>' +
            '<button type="button" data-remove-group>移除此方向</button></div></fieldset>';
    }
    function show(edit, title, rev, html) {
        target = edit;
        revision = rev;
        changed = false;
        $('journalTitle').textContent = title;
        $('journalError').textContent = '';
        $('journalHistory').replaceChildren();
        $('journalVersions').hidden = edit.type !== 'day';
        $('journalSave').disabled = false;
        fields.innerHTML = html;
        if (!dialog.open) dialog.showModal();
    }
    async function editDay(day) {
        const serial = ++editTicket;
        await save();
        const info = await api('journal?day=' + day);
        if (serial !== editTicket) return;
        const j = info.journal;
        const html = '<label>今天盘面发生了什么<textarea id="journalMarket" rows="3" maxlength="6000">' + safe(j.market) +
            '</textarea></label><label>赚钱效应比昨天怎样变化<textarea id="journalProfit" rows="3" maxlength="6000">' + safe(j.profit) +
            '</textarea></label>' + (info.assessment ? '<details><summary>已有当日判断</summary><p class="journal-text">' + safe(info.assessment) +
            '</p></details>' : '') + '<div id="profitGroups">' + (j.groups || []).map(groupRow).join('') + '</div>' +
            '<button type="button" data-add-group>添加赚钱方向</button><datalist id="journalStockHints"></datalist><datalist id="journalForms">' +
            forms.map(v => '<option value="' + safe(v) + '"></option>').join('') + '</datalist>';
        show({type:'day', day}, day + ' · 盘面与赚钱效应', info.revision, html);
    }
    async function editDescription(archive) {
        ++editTicket;
        await save();
        show({type:'archive', day:archive.start}, archive.name + ' · 周期描述', archive.revision,
            '<label>整轮行情怎样演绎<textarea id="descriptionInput" rows="7" maxlength="6000">' +
            safe(archive.description) + '</textarea></label>');
    }
    function collect() {
        return Array.from(fields.querySelectorAll('.profit-group'), group => ({
            theme:group.querySelector('[data-theme]').value.trim(),
            form:group.querySelector('[data-form]').value.trim(),
            evidence:group.querySelector('[data-evidence]').value.trim(),
            stocks:Array.from(group.querySelectorAll('[data-stock]'), input => input.value.trim()).filter(Boolean).map(value => {
                const match = /^(\d{6})(?:\s+(.+))?$/.exec(value);
                return match ? {code:match[1],name:match[2] || ''} : {code:'',name:value};
            })
        }));
    }
    function close() {
        if (saving) return;
        changed = false;
        clearTimeout(suggestTimer);
        ++searchTicket;
        dialog.close();
    }
    fields.onclick = e => {
        const button = e.target.closest('button');
        if (!button) return;
        if (button.hasAttribute('data-add-group')) {
            $('profitGroups').insertAdjacentHTML('beforeend',groupRow());
            $('profitGroups').lastElementChild.querySelector('input').focus();
        } else if (button.hasAttribute('data-add-stock')) {
            const list = button.closest('fieldset').querySelector('.stock-rows');
            list.insertAdjacentHTML('beforeend',stockRow());
            list.lastElementChild.querySelector('input').focus();
        } else if (button.hasAttribute('data-remove-group')) button.closest('fieldset').remove();
        else if (button.hasAttribute('data-remove-stock')) button.closest('.stock-row').remove();
        else return;
        changed = true;
    };
    fields.oninput = e => {
        changed = true;
        if (!e.target.hasAttribute('data-stock')) return;
        const serial = ++searchTicket;
        const q = e.target.value.trim();
        clearTimeout(suggestTimer);
        $('journalStockHints').replaceChildren();
        if (!q) return;
        suggestTimer = setTimeout(async () => {
            try {
                const results = await api('journal/stocks?day=' + target.day + '&q=' + encodeURIComponent(q));
                if (serial === searchTicket && dialog.open) $('journalStockHints').innerHTML = results.map(s =>
                    '<option value="' + safe(s.code + ' ' + s.name) + '"></option>').join('');
            } catch { if (serial === searchTicket) $('journalError').textContent = '行情候选暂不可用，可手动填写。'; }
        }, 200);
    };
    $('journalForm').onsubmit = async e => {
        e.preventDefault();
        if (saving) return;
        saving = true;
        $('journalSave').disabled = true;
        fields.inert = true;
        $('journalError').textContent = '';
        try {
            if (target.type === 'archive') {
                await api('archive?start=' + target.day,{revision,description:$('descriptionInput').value});
            } else {
                const result = await api('journal?day=' + target.day,{revision,market:$('journalMarket').value,
                    profit:$('journalProfit').value,groups:collect()});
                if (data.day === target.day) rev = result.revision;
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
    $('journalVersions').onclick = async () => {
        try {
            const rows = await api('journal/history?day=' + target.day);
            $('journalHistory').innerHTML = rows.map(r => '<details><summary>' + safe(r.stamp.slice(0,19).replace('T',' ')) +
                ' · 第 ' + r.rev + ' 版</summary>' + summary(r.journal, 'history-' + target.day + '-' + r.rev) + '</details>').join('') || '尚无已保存的记录';
        } catch (e) { $('journalError').textContent = e.message; }
    };
    $('editDaily').onclick = e => run(() => editDay(data.day))(e);
    window.addEventListener('beforeunload', e => {
        if (dialog.open && (changed || saving)) { e.preventDefault(); e.returnValue = ''; }
    });
    return {summary,editDay,editDescription};
})();
