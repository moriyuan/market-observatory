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

function reviewThemeChoices(model, themes, focus, query) {
    const results = new Map();
    const keyword = query.trim().toLowerCase();
    function add(raw, market, strength) {
        if (!raw) return;
        const name = reviewFocus.canonical(focus,raw);
        if (keyword && ![raw,name].some(value=>value.toLowerCase().includes(keyword))) return;
        const row = results.get(name) || {name,existing:themes.has(name)};
        if (market && !row.market) row.market = market;
        if (strength != null && row.strength == null) row.strength = strength;
        results.set(name,row);
    }
    for (const market of model.themes) add(market.name,market);
    for (const row of model.fact.strength || []) add(row.name,null,row.strength);
    if (keyword) {
        for (const name of themes.keys()) add(name);
        add(focus.alias);
    }
    return [...results.values()];
}

function reviewFormMatch(groups, name) {
    return groups.find(group=>group.form === name.trim());
}

function reviewCarrierChange(carriers, focus, name, checked) {
    const remaining = carriers.filter(key=>reviewFocus.canonical(focus,key)!==name);
    if (!checked) return remaining;
    const linked = name===focus.mainline && focus.alias;
    return [...remaining, linked && !carriers.includes(name) ? linked : name];
}

function reviewTopicStocks(topic, front) {
    const frontRows = [...(front?.querySelectorAll('.stock-row') || [])];
    const representatives = topic.groups.flatMap(g=>[...g.row.querySelectorAll('.stock-row')]);
    const entries = new Map();
    for (const row of [...frontRows,...representatives]) {
        const stock = reviewFocus.stockReference(row.querySelector('[data-stock]').value);
        if (!stock) continue;
        const key = stock.code || stock.name;
        if (!entries.has(key)) entries.set(key,{stock,front:frontRows.includes(row),rows:[]});
        const entry = entries.get(key);
        entry.stock.name ||= stock.name;
        entry.rows.push(row);
    }
    return entries;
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
        const tools = $('dailyFormat');
        editor.insertBefore(tools,$('dailyNode'));
        tools.hidden = ui.tab !== 'dailyWords';
    }
    const manual = () => new Set((judgmentView.node.leaders || '').split(/[、,，;；\n]+/).map(x=>x.trim()).filter(Boolean));
    function displayFocus() {
        const f = ui.focus;
        const alias = !ui.aliasCleared && reviewFocus.archiveAlias(f.start,f.mainline,data.day);
        return alias && !f.alias ? {...f,alias} : f;
    }
    const canonical = name => reviewFocus.canonical(displayFocus(),name);
    function topics(node = judgmentView.node) {
        const themes = dailyThemes(node,entries(),displayFocus());
        for (const name of ui.added) {
            const key = canonical(name);
            if (!themes.has(key)) themes.set(key,{name:key,carrier:false,groups:[],state:'',conflict:''});
        }
        return themes;
    }
    function setupFocus(ctx,saved) {
        ui.context=ctx;
        ui.focus=reviewFocus.create(data,saved,ctx);
        ui.front=reviewFocus.rosterPanel(ui.focus,ctx,data.day);
        ui.active = ui.focus.mainline || canonical(entries()[0]?.theme) || ui.focus.strongest || null;
        ui.activeRow = null;
        ui.formOpen = false;
        ui.aliasCleared = false;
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
        paintCoreStocks();
    }
    function coreStocks() {
        const topic = topics().get(ui.active);
        const isMain = !!topic?.name && topic.name===ui.focus.mainline;
        return topic ? reviewTopicStocks(topic,isMain ? ui.front : null) : new Map();
    }
    function paintCoreStocks() {
        const list = $('topicStockList');
        if (!list) return;
        const entries = coreStocks();
        $('topicStockCount').textContent = entries.size;
        list.innerHTML = [...entries].map(([key,{stock,front}]) =>
            '<li><span><b>'+safe(stock.name || stock.code)+'</b>' +
            (stock.name && stock.code ? '<small>'+safe(stock.code)+'</small>' : '') +
            (front ? '<small>主线前排</small>' : '')+'</span>' +
            '<button type="button" data-remove-core="'+safe(key)+'" aria-label="移除 '+safe(stock.name || stock.code)+
            '" title="从此题材的代表股和前排移除"'+(front && ui.lock ? ' disabled' : '')+'>移除</button></li>'
        ).join('') || '<li class="theme-empty">暂无个股</li>';
    }
    function removeCoreStock(key) {
        const entry = coreStocks().get(key);
        if (!entry || entry.front && ui.lock) return false;
        const theme = ui.active, activeRow = ui.activeRow;
        const positions = entry.rows.map(row=>({row,parent:row.parentElement,next:row.nextElementSibling}));
        for (const {row} of positions) row.remove();
        ui.undo = {message:'已移除「'+(entry.stock.name || entry.stock.code)+'」',restore() {
            for (const {row,parent,next} of positions.toReversed())
                parent.insertBefore(row,next?.parentElement===parent ? next : null);
            ui.active = theme;
            ui.activeRow = activeRow;
            ui.coreOpen = true;
        }};
        return true;
    }
    function group(g) {
        const row = document.createElement('fieldset');
        row.className = 'daily-direction';
        row.dataset.theme = g.theme || '';
        row.dataset.state = g.state || '';
        row.innerHTML = '<label>赚钱形式<input data-form list="journalForms" maxlength="150" placeholder="选择或输入" value="'+
            safe(g.form)+'"></label>'+
            '<label data-free-state>今日状态<select></select></label>'+
            dailyText.editor(g,'evidence','表现依据')+'<div class="daily-stock-title">代表股 <small>身份选填</small></div>'+
            '<div class="stock-rows">'+(g.stocks || []).map(s=>reviewFocus.stock(s)).join('')+'</div>'+
            '<div class="direction-actions"><button type="button" data-add-stock>＋ 添加代表股</button><button type="button" data-remove-group>移除这条记录</button></div>';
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
            ui = draft.ui = {words,rows,added:new Set(),tab:'dailyNode',original:data.focus_context,fresh:false};
            setupFocus(data.focus_context,j.focus);
        }
        ui = draft.ui;
        $('dailyWords').replaceChildren(ui.words);
        $('dailyExtra').open = $('independent').open = false;
        $('journalStockHints').replaceChildren();
        $('themePicker').hidden = true;
        $('addReviewTheme').setAttribute('aria-expanded','false');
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
        const alias = displayFocus().alias;
        if (alias && name===ui.focus.mainline && Object.hasOwn(states,alias)) {
            if (value) states[alias]=value;
            else delete states[alias];
        }
        redraw();
    }
    function paintPicker() {
        const query = $('themeQuery').value.trim();
        const choices = reviewThemeChoices(data,topics(),displayFocus(),query);
        const rows = choices.slice(0,12).map(({name,market,strength,existing}) => {
            const value = market ? num(market.count) + ' 只涨停 · 昨日 ' + num(market.previous) +
                (data.fact.complete ? '' : ' · 暂列') : strength != null ? '收盘强度 ' + num(strength) : '';
            return '<button type="button" data-choose-theme="'+safe(name)+'"><strong>'+safe(name)+'</strong>' +
                '<small>'+safe(value)+'</small><span>'+(existing?'打开记录':'添加')+'</span></button>';
        });
        if (query && !choices.some(row=>row.name===canonical(query)))
            rows.push('<button type="button" data-choose-theme="'+safe(query)+'"><strong>新建「'+safe(query)+'」</strong><span>添加</span></button>');
        $('themeOptions').innerHTML = rows.join('') || '<p class="focus-help">暂无行情推荐，可输入名称添加题材。</p>';
    }
    function setPicker(open) {
        $('themePicker').hidden = !open;
        $('addReviewTheme').setAttribute('aria-expanded',String(open));
        if (open) {
            $('themeQuery').value = '';
            paintPicker();
            $('themeQuery').focus();
        }
    }
    function selectTheme(name) {
        ui.active = canonical(name);
        ui.activeRow = null;
        ui.formOpen = false;
        redraw();
        const field = $('themeDetail').querySelector('[data-state-for],h4');
        field?.focus();
    }
    function mount(node = judgmentView.node) {
        if (!ui) return;
        const themes = topics(node), f = ui.focus;
        if (!themes.has(ui.active)) ui.active = themes.keys().next().value ?? null;
        const active = themes.get(ui.active);
        const tool = $('dailyFormat');
        if ($('themeDetail').contains(tool)) formatVisibility();
        $('themeList').innerHTML = [...themes.values()].map(t =>
            '<button type="button" data-select-theme="'+safe(t.name)+'" aria-pressed="'+String(t===active)+'"><span><b>'+
            safe(t.name || '独立形式')+'</b> '+reviewFocus.badges(f,t.name)+'</span><small>'+
            safe(t.conflict ? '状态待核对' : t.state || (t.groups.length ? '待标注' : '待填写'))+'</small></button>'
        ).join('');
        $('themeList').hidden = !themes.size;
        const undo = $('themeUndo');
        undo.hidden = !ui.undo;
        undo.firstElementChild.textContent = ui.undo?.message || '';

        const box = $('themeDetail');
        const stale = f.start!==ui.context.start || ui.context.mainline && f.mainline!==ui.context.mainline;
        const canRegister = !f.mainline && f.start===data.day && !ui.lock;
        if (!active) {
            box.innerHTML = '<p class="theme-empty">用「＋ 添加题材」开始记录。</p>' +
                (canRegister ? '<div class="focus-setup"><input data-init-name aria-label="登记周期主线" placeholder="周期主线"><button type="button" data-init-main>设为主线</button></div>' : '') +
                (stale && !ui.lock ? '<button type="button" data-use-cycle>改用当前周期</button>' : '');
            return;
        }
        const {name,groups,carrier,state,conflict} = active;
        const isMain = !!name && name===f.mainline;
        const isBest = !!name && name===f.strongest;
        const rank = reviewFocus.rank(data,f);
        const stateOptions = judgmentChoices.stateOptions(judgmentChoices.values('states'),state);
        ui.activeRow = groups.some(g=>g.row===ui.activeRow) ? ui.activeRow : groups[0]?.row;
        const choices = groups.map(g=>'<button type="button" data-edit-form="'+ui.rows.indexOf(g.row)+'" aria-pressed="'+
            (g.row===ui.activeRow)+'">'+safe(g.form || '记录')+'</button>').join('');
        const formLabel = groups.length ? '＋ 再记一种形式' : '＋ 记录赚钱形式';
        const formPicker = ui.formOpen ?
            '<div class="theme-form-picker"><label>选择或输入赚钱形式<input id="reviewFormName" list="journalForms" maxlength="150"></label>'+
            '<button type="button" data-choose-form>打开或添加</button><button type="button" data-cancel-form>取消</button></div>' : '';
        const settings = isMain && !ui.lock ?
            '<label>关联行情名称<input data-link-name list="focusMarketNames" maxlength="150" value="'+safe(displayFocus().alias)+'"></label>'+
            '<button type="button" data-link>应用关联</button>' : '';
        const extra = (name ? '<label class="theme-check"><input type="checkbox" data-theme-carrier'+(carrier?' checked':'')+'>标为节点载体</label>' : '')+
            settings+(stale && !ui.lock ? '<button type="button" data-use-cycle>改用当前周期</button>' : '')+
            (canRegister && name ? '<button type="button" data-init-main>将此题材设为周期主线</button>' : '')+
            (name && !isMain ? '<button type="button" data-remove-theme>移除当日题材</button>' : '');
        box.innerHTML = '<div class="theme-detail-head"><h4 tabindex="-1">'+safe(name || '独立形式')+'</h4>'+
            (name ? '<button type="button" data-best aria-pressed="'+isBest+'">'+
                (isBest?'取消最强标记':canonical(rank.first)===name?'设为最强 · 榜首推荐':'设为最强')+'</button>' : '')+'</div>'+
            (name ? '<label class="theme-state-label">当日状态<select data-state-for="'+safe(name)+'">'+
                (conflict?'<option selected disabled>保留待核对</option>':'')+stateOptions+'</select></label>' : '')+
            (conflict?'<p class="daily-conflict">'+safe(conflict)+'</p>':'')+
            '<div class="theme-section-head"><strong>赚钱记录</strong><button type="button" data-add-form aria-expanded="'+
            ui.formOpen+'">'+formLabel+'</button></div>'+
            (choices?'<div class="theme-form-list" aria-label="已记赚钱形式">'+choices+'</div>':'')+formPicker+
            '<div id="activeThemeForm"></div>'+
            (isMain ? '<details id="themeRoster"><summary>主线前排</summary></details>' : '')+
            '<details id="themeCoreStocks"><summary>核心个股 <span id="topicStockCount"></span></summary>' +
            '<ul id="topicStockList"></ul></details>'+
            (extra ? '<details id="themeSettings"><summary>题材设置</summary>'+extra+'</details>' : '');
        $('themeCoreStocks').open = !!ui.coreOpen;
        if (conflict) box.querySelector('[data-state-for]').selectedIndex = 0;
        $('focusMarketNames').innerHTML = options(new Set([
            ...data.themes.map(t=>t.name),...(data.fact.strength || []).map(t=>t.name)]));
        if (isMain) {
            ui.front.inert = !!ui.lock;
            $('themeRoster').open = ui.rosterOpen;
            $('themeRoster').append(ui.front);
        }
        const settingsPanel = $('themeSettings');
        if (settingsPanel) settingsPanel.open = ui.settingsOpen === name;
        if (ui.activeRow) {
            const label = ui.activeRow.querySelector('[data-free-state]');
            label.hidden = !!name;
            if (!name) label.querySelector('select').innerHTML = judgmentChoices.stateOptions(
                judgmentChoices.values('states'),ui.activeRow.dataset.state);
            $('activeThemeForm').append(ui.activeRow);
        }
        syncRoles();
    }
    const redraw = () => mount();

    function chooseTheme(raw) {
        const name = canonical(raw.trim());
        if (!name) return;
        if (!topics().has(name)) ui.added.add(name);
        setPicker(false);
        selectTheme(name);
        judgmentView.changed();
    }
    function chooseForm() {
        const name = $('reviewFormName').value.trim();
        if (!name) return;
        const topic = topics().get(ui.active);
        const existing = reviewFormMatch(topic.groups,name);
        ui.formOpen = false;
        if (existing) ui.activeRow = existing.row;
        else {
            const row = group({theme:topic.name,form:name,state:topic.conflict?'':topic.state});
            row.dataset.newDirection = '';
            ui.rows.push(row);
            ui.activeRow = row;
        }
        redraw();
        ui.activeRow.querySelector('[data-rich="evidence"]').focus();
        judgmentView.changed();
    }
    function removeTopic(topic) {
        const node = judgmentView.node, name = topic.name;
        const rows = ui.rows.map((row,index)=>({row,index})).filter(({row})=>canonical(row.dataset.theme)===name);
        const states = Object.entries(node.theme_states).filter(([key])=>canonical(key)===name);
        const carriers = node.carriers.filter(key=>canonical(key)===name);
        const previous = ui.focus.strongest===name ? ui.focus.source : '';
        const additions = [...ui.added].filter(key=>canonical(key)===name);
        ui.undo = {message:'已移除「'+name+'」', restore() {
            for (const {row,index} of rows) ui.rows.splice(index,0,row);
            for (const [key,value] of states) if (!Object.hasOwn(node.theme_states,key))
                Object.defineProperty(node.theme_states,key,{value,configurable:true,writable:true,enumerable:true});
            node.carriers = [...new Set([...node.carriers,...carriers])];
            if (previous && !ui.focus.strongest) Object.assign(ui.focus,{strongest:name,source:previous});
            for (const key of additions) ui.added.add(key);
            ui.active = name;
        }};
        ui.rows = ui.rows.filter(row=>canonical(row.dataset.theme)!==name);
        for (const [key] of states) delete node.theme_states[key];
        node.carriers = node.carriers.filter(key=>canonical(key)!==name);
        for (const key of additions) ui.added.delete(key);
        if (previous) Object.assign(ui.focus,{strongest:'',source:'none'});
    }
    editor.addEventListener('click',e => {
        const b = e.target.closest('button');
        if (!b || !ui) return;
        const d = b.dataset, row = b.closest('fieldset'), f = ui.focus;
        if (d.pane) { tab(d.pane); return; }
        if ('addTheme' in d) { setPicker($('themePicker').hidden); return; }
        if ('chooseTheme' in d) { chooseTheme(d.chooseTheme); return; }
        if ('selectTheme' in d) { selectTheme(d.selectTheme); return; }
        if ('editForm' in d) {
            ui.activeRow = ui.rows[Number(d.editForm)];
            ui.formOpen = false;
            redraw();
            ui.activeRow.querySelector('[data-form]').focus();
            return;
        }
        if ('addForm' in d || 'cancelForm' in d) {
            ui.formOpen = 'addForm' in d && !ui.formOpen;
            redraw();
            ($('reviewFormName') || $('themeDetail').querySelector('[data-add-form]'))?.focus();
            return;
        }
        if ('chooseForm' in d) { chooseForm(); return; }
        if ('independent' in d) {
            ui.added.add('');
            selectTheme('');
            $('themeDetail').querySelector('[data-add-form]').click();
            return;
        }
        if ('undoTheme' in d) {
            ui.undo?.restore();
            ui.undo = null;
        } else if ('useCycle' in d) {
            setupFocus(ui.context,null);
        } else if ('initMain' in d) {
            const name = ($('themeDetail').querySelector('[data-init-name]')?.value ?? ui.active)?.trim();
            if (!name) return;
            f.mainline = name;
            ui.active = name;
        } else if ('link' in d) {
            const name = $('themeDetail').querySelector('[data-link-name]').value.trim();
            f.alias = name===f.mainline?'':name;
            ui.aliasCleared = !f.alias;
            f.strongest = f.source==='rank' ? reviewFocus.rank(data,f).first : canonical(f.strongest);
            if (!f.strongest) f.source='none';
        } else if ('best' in d) {
            const name = ui.active;
            const winner = reviewFocus.rank(data,f).first;
            f.strongest = f.strongest === name ? '' : name;
            f.source = !f.strongest ? 'none' : winner===name ? 'rank' : 'manual';
        } else if ('frontAdd' in d || 'promote' in d) {
            const s='promote' in d?reviewFocus.readStock(b.closest('.stock-row'),true):{};
            if ($('themeRoster')) $('themeRoster').open = true;
            const list=ui.front.querySelector('.stock-rows');
            list.insertAdjacentHTML('beforeend',reviewFocus.stock(s,true));
            list.lastElementChild.querySelector(s.code?'[data-identity]':'[data-stock]').focus();
            syncRoles();
            judgmentView.changed();
            return;
        } else if ('removeGroup' in d) {
            const index = ui.rows.indexOf(row), name = ui.active;
            ui.undo = {message:'已移除记录',restore() {
                ui.rows.splice(index,0,row);
                ui.active = name;
                ui.activeRow = row;
            }};
            ui.rows.splice(index,1);
        } else if ('removeTheme' in d) {
            removeTopic(topics().get(ui.active));
        } else if ('removeCore' in d) {
            if (!removeCoreStock(d.removeCore)) return;
            redraw();
            $('themeCoreStocks').querySelector('summary').focus();
            judgmentView.changed();
            return;
        } else if ('addStock' in d || 'removeStock' in d) {
            if ('addStock' in d) {
                const list = row.querySelector('.stock-rows');
                list.insertAdjacentHTML('beforeend',reviewFocus.stock());
                list.lastElementChild.querySelector('input').focus();
            } else b.closest('.stock-row').remove();
            syncRoles();
            judgmentView.changed();
            return;
        } else return;
        redraw();
        judgmentView.changed();
    });

    editor.addEventListener('toggle', e => {
        if (!ui || !e.target.isConnected) return;
        if (e.target.id==='themeRoster') ui.rosterOpen = e.target.open;
        if (e.target.id==='themeCoreStocks') ui.coreOpen = e.target.open;
        if (e.target.id==='themeSettings') ui.settingsOpen = e.target.open ? ui.active : null;
    },true);
    editor.addEventListener('keydown',e => {
        if (!ui || e.key!=='Enter' || e.isComposing) return;
        if (e.target.id==='themeQuery' || e.target.id==='reviewFormName') {
            e.preventDefault();
            if (e.target.id==='reviewFormName') chooseForm();
            else {
                const raw = e.target.value.trim();
                const choices = reviewThemeChoices(data,topics(),displayFocus(),raw);
                const match = choices.find(item=>item.name===canonical(raw));
                if (match || raw) chooseTheme(match?.name || raw);
            }
        }
    });
    editor.addEventListener('focusin',e => {
        if (ui?.tab !== 'dailyThemesPane' || e.target.closest('#dailyFormat')) return;
        if (e.target.matches('[data-rich="evidence"]')) {
            e.target.before($('dailyFormat'));
            $('dailyFormat').hidden = false;
        } else $('dailyFormat').hidden = true;
    });
    editor.addEventListener('change',e => {
        const field = e.target, row = field.closest('.daily-direction');
        if (!ui) return;
        if (field.matches('[data-state-for]')) {
            const name = field.dataset.stateFor;
            if (field.selectedOptions[0]?.hasAttribute('data-new-state')) {
                redraw();
                judgmentChoices.open('states',name);
            } else {
                setState(name,field.value);
                $('themeDetail').querySelector('[data-state-for]')?.focus({preventScroll:true});
                judgmentView.changed();
            }
        } else if (field.matches('[data-theme-carrier]')) {
            const node = judgmentView.node;
            node.carriers = reviewCarrierChange(node.carriers,displayFocus(),ui.active,field.checked);
            node.carriers_ready = false;
            judgmentView.changed();
        } else if (row && field.matches('[data-free-state] select')) {
            if (field.selectedOptions[0]?.hasAttribute('data-new-state')) {
                field.value = row.dataset.state;
                judgmentChoices.open('states','赚钱方向',v => { row.dataset.state=v; redraw(); });
            } else row.dataset.state = field.value;
            judgmentView.changed();
        } else if (row && field.matches('[data-form]')) {
            const selected = $('themeDetail').querySelector('[data-edit-form][aria-pressed="true"]');
            if (selected) selected.textContent = field.value.trim() || '记录';
        }
    });
    editor.addEventListener('input',e => {
        if (ui && e.target.id==='themeQuery') { paintPicker(); return; }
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
        const f=ui.focus, rows = entries(), themes = topics(node);
        const stocksOf = (box,front) => [...box.querySelectorAll('.stock-row')]
            .map(row=>reviewFocus.readStock(row,front)).filter(Boolean);
        const groups = [], bare = [...ui.added].map(canonical);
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
    return {begin,leave,collect,mount,setState,formHints,updateBoundary,
        openThemes() { if (ui) tab('dailyThemesPane'); }};
})();
