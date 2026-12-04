// Link only explicitly mapped names. Keep conflicting states until the author resolves them.
function dailyThemes(node, groups, focus = {}) {
    const result = new Map();
    const canonical = name => focus.alias && focus.mainline && name===focus.alias ? focus.mainline : name;
    const carriers = new Set((node.carriers || []).map(canonical));
    function get(name) {
        name = canonical(name);
        if (!result.has(name)) result.set(name,{name,carrier:carriers.has(name),groups:[]});
        return result.get(name);
    }
    if (focus.mainline) get(focus.mainline);
    if (focus.strongest) get(focus.strongest);
    for (const g of groups) get(g.theme || '').groups.push(g);
    for (const name of [...carriers,...Object.keys(node.theme_states || {})]) get(name);
    for (const t of result.values()) {
        const states = [...Object.entries(node.theme_states || {}).filter(([k])=>canonical(k)===t.name)
            .map(([k,v])=>[k===t.name?'判断':k,v]),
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
            !ui.rows.some(r => !r.dataset.theme || ui.open.has(canonical(r.dataset.theme)));
    }
    const manual = () => new Set((judgmentView.node.leaders || '').split(/[、,，;；\n]+/).map(x=>x.trim()).filter(Boolean));
    const stock = s => reviewFocus.stock(s,manual());
    const canonical = name => reviewFocus.canonical(ui.focus,name);
    const names = () => ui ? [ui.focus.mainline, ui.focus.strongest, ...entries().map(g=>canonical(g.theme))].filter(Boolean) : [];
    function setupFocus(ctx,saved) {
        ui.context=ctx;
        ui.focus=reviewFocus.create(data,saved,ctx);
        ui.front=reviewFocus.rosterPanel(ui.focus,ctx,data.day);
        ui.open.add(ui.focus.mainline || canonical(entries()[0]?.theme) || ui.focus.strongest);
    }
    function updateBoundary(draft) {
        const ctx=ui.original;
        const fresh=draft.node.start && ctx.start!==data.day;
        ui.lock=!draft.node.start && ctx.start===data.day;
        if (fresh!==ui.fresh) {
            const backup={focus:ui.focus,context:ui.context,front:ui.front};
            if (ui.alternate) Object.assign(ui,ui.alternate);
            else setupFocus({...ctx.restore,start:data.day},null);
            ui.alternate=backup;
            ui.fresh=fresh;
        }
        redraw();
    }
    function frontStock(input) {
        const code=input.value.trim().slice(0,6);
        return /^\d{6}$/.test(code) && [...ui.front.querySelectorAll('[data-stock]')]
            .find(item=>item.value.trim().slice(0,6)===code);
    }
    function syncRoles() {
        for (const g of entries()) {
            const main=ui.focus.mainline && canonical(g.theme)===ui.focus.mainline;
            for (const row of g.row.querySelectorAll('.stock-row')) {
                const input=row.querySelector('[data-stock]'), role=row.querySelector('[data-identity]');
                const front=main && frontStock(input);
                const b=row.querySelector('[data-promote]');
                b.hidden=!main;
                b.disabled=!!front || !input.value.trim() || ui.lock;
                b.textContent=front?'已入前排':'入前排';
                role.hidden=!!front;
                if (front) {
                    role.value=front.parentElement.querySelector('[data-identity]').value;
                    delete row.dataset.legacy;
                }
            }
        }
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
            dailyText.editor(g,'evidence','表现依据')+'<div class="daily-stock-title">代表股 <small>身份选填</small></div>'+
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
            ui = draft.ui = {words,rows,open:new Set(),tab:'dailyNode',original:data.focus_context,fresh:false};
            setupFocus(data.focus_context,j.focus);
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
        for (const {row,theme} of entries()) if (canonical(theme) === name) row.dataset.state = value;
        if (ui.focus.alias && name===ui.focus.mainline && Object.hasOwn(states,ui.focus.alias)) {
            if (value) states[ui.focus.alias]=value;
            else delete states[ui.focus.alias];
        }
        redraw();
    }
    const redraw = () => cycleTimeline.editor(data, judgmentView.node);
    function mount(node) {
        if (!ui) return;
        const themes = dailyThemes(node,entries(),ui.focus), names = [];
        const states = judgmentChoices.values('states');
        for (const select of $('themeStates').querySelectorAll('[data-state-for]')) {
            const name = select.dataset.stateFor, tr = select.closest('tr');
            names.push(name);
            const t = themes.get(name), rows = t?.groups || [];
            const b = document.createElement('button');
            b.className = 'direction-add';
            const main = name===ui.focus.mainline;
            tr.cells[0].insertAdjacentHTML('beforeend',reviewFocus.badges(ui.focus,name));
            if (rows.length || main || name===ui.focus.strongest) {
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
                if (main) {
                    ui.front.inert=!!ui.lock;
                    cell.append(ui.front);
                }
                for (const g of rows) {
                    g.row.querySelector('[data-free-state]').hidden = true;
                    cell.append(g.row);
                }
                cell.insertAdjacentHTML('beforeend','<button class="direction-add" data-direction="'+safe(name)+'">'+(rows.length?'＋ 再添一种形式':'＋ 填写形式与依据')+'</button>');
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
        syncRoles();
        $('focusControls').innerHTML=reviewFocus.controls(ui.focus,ui.context,
            entries().map(g=>canonical(g.theme)),data,ui.lock,node.carriers);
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
        const f=ui.focus;
        if ('useCycle' in d) {
            setupFocus(ui.context,null);
            redraw();
        } else if ('initMain' in d || 'link' in d) {
            if ('initMain' in d) {
                const name=$('focusControls').querySelector('[data-init-name]').value.trim();
                if (!name) return;
                f.mainline=name;
            } else {
                const name=$('focusControls').querySelector('[data-link-name]').value.trim();
                f.alias=name===f.mainline?'':name;
            }
            f.strongest=f.source==='rank'?reviewFocus.rank(data,f).first:canonical(f.strongest);
            if (!f.strongest) f.source='none';
            ui.open.add(f.mainline);
            redraw();
        } else if ('rank' in d) {
            f.strongest=reviewFocus.rank(data,f).first;
            f.source=f.strongest?'rank':'none';
            redraw();
        } else if ('frontAdd' in d || 'promote' in d) {
            const s='promote' in d?reviewFocus.readStock(b.closest('.stock-row'),true):{};
            const list=ui.front.querySelector('.stock-rows');
            list.insertAdjacentHTML('beforeend',reviewFocus.stock(s,manual(),true));
            list.lastElementChild.querySelector(s.code?'[data-identity]':'[data-stock]').focus();
            syncRoles();
        } else if ('direction' in d || 'pick' in d) {
            const name=d.direction ?? d.pick;
            const t = dailyThemes(judgmentView.node,entries(),f).get(name);
            if ('pick' in d && t?.groups.length) {
                ui.open.add(name);
                redraw();
                t.groups[0].row.querySelector('[data-form]').focus();
                return;
            }
            const field = group({theme:name,state:t?.conflict ? '' : t?.state});
            field.dataset.newDirection = '';
            ui.rows.push(field);
            ui.open.add(name);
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
            syncRoles();
        } else if ('removeStock' in d) {
            b.closest('.stock-row').remove();
            syncRoles();
        } else return;
        judgmentView.changed();
    });
    editor.addEventListener('change',e => {
        const field = e.target, row = field.closest('.daily-direction');
        if (!ui) return;
        if (field.matches('[data-best]')) {
            ui.focus.strongest=field.value;
            ui.focus.source=field.value?'manual':'none';
            redraw();
            judgmentView.changed();
            return;
        }
        if (!row) return;
        if (field.matches('[data-theme]')) {
            const name = field.value.trim();
            const old=canonical(row.dataset.theme);
            row.dataset.theme = name;
            if (old && old===ui.focus.strongest && old!==ui.focus.mainline &&
                !entries().some(g=>canonical(g.theme)===old)) {
                ui.focus.strongest=canonical(name);
                ui.focus.source=name?'manual':'none';
            }
            ui.open.add(canonical(name));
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
        if (!ui || !e.target.closest('.daily-direction,.front-panel,#dailyWords')) return;
        judgmentView.changed();
        if (e.target.matches('[data-identity]')) {
            delete e.target.parentElement.dataset.legacy;
            syncRoles();
        }
        if (!e.target.matches('[data-stock]')) return;
        syncRoles();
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
        const f=ui.focus, rows = entries(), themes = dailyThemes(node,rows,f);
        const stocksOf = (box,front) => [...box.querySelectorAll('.stock-row')]
            .map(row=>reviewFocus.readStock(row,front)).filter(Boolean);
        const groups = [], bare = [];
        for (let {row,theme,form,state} of rows) {
            const text = dailyText.collect(row,['evidence']);
            const stocks = stocksOf(row,false);
            if ('newDirection' in row.dataset && !form && !text.evidence.trim() && !stocks.length) {
                bare.push(canonical(theme));
                continue;
            }
            if (!theme && !form) {
                tab('dailyThemesPane');
                throw Error('请为未关联题材的方向填写赚钱形式，或移除此方向。');
            }
            const t = themes.get(canonical(theme));
            if (theme && !t.conflict) state = t.state;
            groups.push({theme,form,state,stocks,...text});
        }
        if (f.source==='manual' && !data.themes.some(t=>canonical(t.name)===f.strongest))
            bare.push(f.strongest);
        for (const name of new Set(bare)) {
            const state = themes.get(name)?.state || '';
            if (reviewFocus.bareDirection(f,name,state,groups.some(g=>canonical(g.theme)===name)))
                groups.push({theme:name,state,form:'',evidence:'',stocks:[]});
        }
        const roster=stocksOf(ui.front,true);
        let focus={start:f.start,mainline:f.mainline,alias:f.alias,roster,strongest:f.strongest,
            source:f.source, version:ui.original.version};
        if (ui.lock) {
            const saved=data.note.journal?.focus;
            focus=saved && {...saved,version:ui.original.version,
                roster:saved.roster.map(({code,name,identity})=>({code,name,identity}))};
        }
        // An explicit identity supersedes a legacy manual star even after clearing it.
        const overridden=new Set([...roster,...groups.flatMap(g=>g.stocks)]
            .filter(s=>s.identity!=null && s.identity!=='龙头').flatMap(s=>[s.code,s.name,s.code+' '+s.name]));
        const leaders=manual();
        if ([...leaders].some(x=>overridden.has(x)))
            node.leaders=[...leaders].filter(x=>!overridden.has(x)).join('、');
        for (const t of themes.values()) if (t.name && t.state && !t.conflict)
            node.theme_states = {...node.theme_states,[t.name]:t.state};
        return {...dailyText.collect(ui.words,['market','profit']),groups,state_additions:[],focus};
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
    return {begin,leave,collect,mount,setState,formHints,names,updateBoundary,get focus(){return ui?.focus;}};
})();
