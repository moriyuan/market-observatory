// Exact names only. Keep all original states until the user chooses a common one.
function dailyThemes(node, groups) {
    const result = new Map();
    const carriers = new Set(node.carriers || []);
    function get(name) {
        if (!result.has(name)) result.set(name,{name,carrier:carriers.has(name),groups:[]});
        return result.get(name);
    }
    for (const g of groups) get(g.theme || '').groups.push(g);
    for (const name of [...carriers,...Object.keys(node.theme_states || {})]) get(name);
    for (const t of result.values()) {
        const states = [['判断',Object.hasOwn(node.theme_states || {},t.name) ? node.theme_states[t.name] : ''],
            ...t.groups.map((g,i) => [g.form || '方向 '+(i+1),g.state])].filter(([,v]) => v);
        t.state = states[0]?.[1] || '';
        t.conflict = new Set(states.map(([,v]) => v)).size > 1 ?
            states.map(([k,v]) => k+'「'+v+'」').join(' / ') : '';
    }
    return result;
}

const dailyReview = (() => {
    const editor = $('judgmentEditor'), history = $('dailyHistory');
    let ui, ticket = 0, timer;
    const options = values => [...values].map(v => '<option value="'+safe(v)+'"></option>').join('');
    const formHints = () => $('journalForms').innerHTML = options(judgmentChoices.values('forms'));
    const entries = () => (ui?.rows || []).map(row => ({
        row,theme:row.dataset.theme,form:row.querySelector('[data-form]').value.trim(),state:row.dataset.state
    }));
    function tab(id) {
        ui.tab = id;
        for (const b of editor.querySelectorAll('[data-pane]')) {
            const selected = b.dataset.pane === id;
            b.setAttribute('aria-pressed',String(selected));
            $(b.dataset.pane).hidden = !selected;
        }
        formatVisibility();
        $('judgmentPanel').scrollTop = 0;
    }
    function formatVisibility() {
        $('dailyFormat').hidden = ui.tab === 'dailyNode' || ui.tab === 'dailyThemesPane' &&
            !ui.rows.some(r => !r.dataset.theme || ui.open.has(r.dataset.theme));
    }
    function stock(s = {}) {
        const manual = judgmentView.node.leaders.split(/[、,，;；\n]+/).map(x => x.trim()).filter(Boolean);
        const starred = !!s.leader || manual.some(x => [s.code,s.name,s.code+' '+s.name].includes(x));
        return '<div class="stock-row"><button type="button" data-star aria-label="标记龙头" title="标记龙头" aria-pressed="'+
            starred+'" data-marked="'+!!s.leader+'">'+(starred?'★':'☆')+'</button><input data-stock list="journalStockHints" maxlength="165" '+
            'aria-label="代表股" placeholder="代码或名称" value="'+safe([s.code,s.name].filter(Boolean).join(' '))+
            '"><button data-remove-stock aria-label="移除个股">×</button></div>';
    }
    function group(g) {
        const row = document.createElement('fieldset');
        row.className = 'daily-direction';
        row.dataset.theme = g.theme || '';
        row.dataset.state = g.state || '';
        row.innerHTML = '<div class="direction-layout"><label>关联题材<input data-theme list="dailyNames" maxlength="150" value="'+
            safe(g.theme)+'"></label><label>赚钱形式<input data-form list="journalForms" maxlength="150" placeholder="选择或输入" value="'+
            safe(g.form)+'"></label><button data-new-form>＋ 新增形式</button></div>'+
            '<label data-free-state>今日状态<select></select></label>'+
            dailyText.editor(g,'evidence','表现依据')+'<div class="daily-stock-title">代表股 <small>点 ☆ 标记龙头</small></div>'+
            '<div class="stock-rows">'+(g.stocks || []).map(stock).join('')+'</div>'+
            '<div class="direction-actions"><button data-add-stock>＋ 添加个股</button><button data-remove-group>移除方向</button></div>';
        return row;
    }
    function begin(draft) {
        // Retain the actual editor nodes, including incomplete and invalid inputs, across closes.
        const j = data.note.journal || {};
        dailyText.prepare();
        if (!draft.ui) {
            const words = document.createElement('div');
            words.innerHTML = dailyText.editor(j,'market','盘面演绎')+dailyText.editor(j,'profit','赚钱效应体现');
            const rows = (j.groups || []).map(group);
            draft.ui = {words,rows,open:new Set(rows.slice(0,1).map(r => r.dataset.theme)),tab:'dailyNode'};
        }
        ui = draft.ui;
        $('dailyWords').replaceChildren(ui.words);
        $('dailyExtra').open = $('independent').open = false;
        $('journalStockHints').replaceChildren();
        tab(ui.tab);
        formHints();
    }
    function leave() {
        ui = null;
        history.open = false;
        history.lastElementChild.replaceChildren();
        clearTimeout(timer);
        ++ticket;
    }
    function setState(name,value) {
        const states = judgmentView.node.theme_states;
        if (value) Object.defineProperty(states,name,{value,configurable:true,writable:true,enumerable:true});
        else delete states[name];
        for (const {row,theme} of entries()) if (theme === name) row.dataset.state = value;
        redraw();
    }
    const redraw = () => cycleTimeline.editor(data, judgmentView.node);
    function mount(node) {
        if (!ui) return;
        const themes = dailyThemes(node,entries()), names = [];
        const states = judgmentChoices.values('states');
        for (const select of $('themeStates').querySelectorAll('[data-state-for]')) {
            const name = select.dataset.stateFor, tr = select.closest('tr');
            names.push(name);
            const t = themes.get(name), rows = t?.groups || [];
            const b = document.createElement('button');
            b.className = 'direction-add';
            if (rows.length) {
                const expanded = ui.open.has(name);
                b.setAttribute('aria-expanded',String(expanded));
                b.textContent = (expanded?'收起':'编辑')+(rows.length>1?' · '+rows.length+' 项':'');
                b.setAttribute('aria-label',b.textContent+' '+name+'方向');
                b.dataset.toggleDirection = name;
                const below = document.createElement('tr');
                below.hidden = !expanded;
                const cell = below.insertCell();
                cell.colSpan = 4;
                cell.className = 'direction-cell';
                for (const g of rows) {
                    g.row.querySelector('[data-free-state]').hidden = true;
                    cell.append(g.row);
                }
                cell.insertAdjacentHTML('beforeend','<button class="direction-add" data-direction="'+safe(name)+'">＋ 再添一种形式</button>');
                tr.after(below);
            } else {
                b.dataset.direction = name;
                b.textContent = '＋ 新增方向';
                b.setAttribute('aria-label','新增方向 '+name);
            }
            tr.cells[0].append(b);
            select.innerHTML = judgmentChoices.stateOptions(states,t?.state);
            if (t?.conflict) {
                const keep = document.createElement('option');
                keep.textContent = '保留待核对';
                keep.disabled = true;
                select.prepend(keep);
                select.selectedIndex = 0;
                tr.insertAdjacentHTML('afterend','<tr><td colspan="4"><div class="daily-conflict">'+
                    safe(t.conflict)+' · 选择状态可统一</div></td></tr>');
            }
        }
        $('dailyNames').innerHTML = options(names);
        const free = $('freeDirections');
        free.replaceChildren();
        for (const g of themes.get('')?.groups || []) {
            const label = g.row.querySelector('[data-free-state]');
            label.hidden = false;
            label.querySelector('select').innerHTML = judgmentChoices.stateOptions(states,g.state);
            free.append(g.row);
        }
        formatVisibility();
        const conflicts = [...themes.values()].filter(t => t.name && t.conflict).length;
        editor.querySelector('[data-pane="dailyThemesPane"]').title = conflicts ? conflicts+' 个题材的历史状态待核对' : '';
        editor.querySelector('[data-pane="dailyThemesPane"]').textContent = '题材与方向'+(conflicts?' ('+conflicts+')':'');
    }
    editor.addEventListener('click',e => {
        const b = e.target.closest('button');
        if (!b || !ui) return;
        const d = b.dataset, row = b.closest('fieldset');
        if (d.pane) { tab(d.pane); return; }
        if ('toggleDirection' in d) {
            if (!ui.open.delete(d.toggleDirection)) ui.open.add(d.toggleDirection);
            redraw();
            return;
        }
        if ('direction' in d) {
            const t = dailyThemes(judgmentView.node,entries()).get(d.direction);
            const field = group({theme:d.direction,state:t?.conflict ? '' : t?.state});
            field.dataset.newDirection = '';
            ui.rows.push(field);
            ui.open.add(d.direction);
            redraw();
            field.querySelector('[data-form]').focus();
        } else if ('newForm' in d) {
            judgmentChoices.open('forms',null,name => {
                row.querySelector('[data-form]').value = name;
                formHints();
            });
            return;
        } else if ('removeGroup' in d) {
            ui.rows.splice(ui.rows.indexOf(row),1);
            redraw();
        } else if ('addStock' in d) {
            const list = row.querySelector('.stock-rows');
            list.insertAdjacentHTML('beforeend',stock());
            list.lastElementChild.querySelector('input').focus();
        } else if ('removeStock' in d) b.closest('.stock-row').remove();
        else if ('star' in d) {
            const on = b.getAttribute('aria-pressed') !== 'true';
            b.setAttribute('aria-pressed',String(on));
            b.dataset.marked = String(on);
            b.textContent = on ? '★' : '☆';
            if (!on) {
                const value = b.nextElementSibling.value.trim();
                const names = [value,...(/^(\d{6})\s+(.+)$/.exec(value) || []).slice(1)];
                const original = judgmentView.node.leaders.split(/[、,，;；\n]+/);
                const rest = original.filter(x => !names.includes(x.trim()));
                if (rest.length !== original.length)
                    $('lead').value = judgmentView.node.leaders = rest.join('、');
            }
        } else return;
        judgmentView.changed();
    });
    editor.addEventListener('change',e => {
        const field = e.target, row = field.closest('.daily-direction');
        if (!ui || !row) return;
        if (field.matches('[data-theme]')) {
            const name = field.value.trim();
            row.dataset.theme = name;
            ui.open.add(name);
            redraw();
        }
        if (field.matches('[data-free-state] select')) {
            if (field.selectedOptions[0]?.hasAttribute('data-new-state')) {
                field.value = row.dataset.state;
                judgmentChoices.open('states','赚钱方向',v => { row.dataset.state=v; redraw(); });
            } else row.dataset.state = field.value;
        }
        judgmentView.changed();
    });
    editor.addEventListener('input',e => {
        if (!ui || !e.target.closest('.daily-direction,#dailyWords')) return;
        judgmentView.changed();
        if (!e.target.matches('[data-stock]')) return;
        const q = e.target.value.trim(), serial = ++ticket, day = data.day;
        clearTimeout(timer);
        $('journalStockHints').replaceChildren();
        if (!q) return;
        timer = setTimeout(async () => {
            try {
                const results = await api('journal/stocks?day='+day+'&q='+encodeURIComponent(q));
                if (serial === ticket) $('journalStockHints').innerHTML = options(results.map(s => s.code+' '+s.name));
            } catch { if (serial === ticket) $('choiceStatus').textContent = '行情候选暂不可用，可手动填写。'; }
        },200);
    });
    function collect(node) {
        const rows = entries(), themes = dailyThemes(node,rows);
        const groups = [];
        for (let {row,theme,form,state} of rows) {
            const text = dailyText.collect(row,['evidence']);
            const inputs = [...row.querySelectorAll('[data-stock]')].filter(input => input.value.trim());
            if ('newDirection' in row.dataset && !form && !text.evidence.trim() && !inputs.length) continue;
            if (!theme && !form) {
                tab('dailyThemesPane');
                throw Error('请为未关联题材的方向填写赚钱形式，或移除此方向。');
            }
            const t = themes.get(theme);
            if (theme && !t.conflict) state = t.state;
            const stocks = [];
            for (const input of inputs) {
                const value = input.value.trim();
                const match = /^(\d{6})(?:\s+(.+))?$/.exec(value);
                stocks.push({code:match?.[1] || '',name:match?(match[2] || ''):value,
                    leader:input.previousElementSibling.dataset.marked==='true'});
            }
            groups.push({theme,form,state,stocks,...text});
        }
        for (const t of themes.values()) if (t.name && t.state && !t.conflict)
            node.theme_states = {...node.theme_states,[t.name]:t.state};
        return {...dailyText.collect(ui.words,['market','profit']),groups,state_additions:[]};
    }
    history.ontoggle = async () => {
        if (!history.open) return;
        const day = data.day, box = history.lastElementChild;
        box.textContent = '正在读取…';
        try {
            const rows = await api('daily/history?day='+day);
            if (day !== data.day || !history.open) return;
            box.innerHTML = rows.map(({rev,stamp,content:{node,journal}}) =>
                '<details><summary>'+safe(stamp.slice(0,16).replace('T',' '))+' · 版本 '+rev+'</summary>'+
                safe((node.tags || []).join(' · '))+reviewJournal.summary(journal,'version-'+day+'-'+rev,node,{showTracked:true})+'</details>'
            ).join('') || '尚无已提交记录';
        } catch(e) { if (day === data.day) box.textContent=e.message; }
    };
    return {begin,leave,collect,mount,setState,formHints,names:() => entries().map(g => g.theme).filter(Boolean)};
})();
