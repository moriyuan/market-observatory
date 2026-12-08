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
    if (focus.cycle_lines) {
        for (const line of focus.cycle_lines) get(line.name);
    } else if (focus.mainline) get(focus.mainline);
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

function reviewTopicStocks(topic) {
    const entries = new Map();
    for (const {row} of topic.groups) {
        for (const stock of row.stocks) {
            const key = stock.code || stock.name || stock;
            if (!entries.has(key)) entries.set(key,{stock:{...stock},members:[]});
            const entry = entries.get(key);
            entry.stock.name ||= stock.name;
            entry.members.push({row,stock});
        }
    }
    return entries;
}

const dailyReview = (() => {
    const editor = $('judgmentEditor'), history = $('dailyHistory');
    let ui;
    const options = values => [...values].map(v => '<option value="'+safe(v)+'"></option>').join('');
    const formHints = () => $('journalForms').innerHTML = options(judgmentChoices.values('forms'));
    const entries = () => (ui?.rows || []).map(row => ({
        row,theme:row.dataset.theme,form:row.querySelector('[data-form]')?.value.trim() || '',state:row.dataset.state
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
        if (ui.context.cycle_lines) return {...f,mainline:'',alias:'',cycle_lines:ui.context.cycle_lines};
        const names = f.mainline.split(/[、，,；;\n]/).map(s=>s.trim()).filter(Boolean);
        if (names.length>1) return {...f,mainline:'',alias:'',cycle_lines:names.map(name=>({name}))};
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
        if (ctx.cycle_lines) Object.assign(ui.focus,{start:ctx.start,mainline:ctx.mainline,alias:'',roster:[]});
        ui.active = displayFocus().cycle_lines?.[0]?.name || ui.focus.mainline || canonical(entries()[0]?.theme) || ui.focus.strongest || null;
        ui.activeRow = null;
        ui.formOpen = false;
        ui.aliasCleared = false;
        ui.changeMainline = false;
        ui.cycleOpen = false;
    }
    function updateBoundary(draft) {
        const ctx=ui.original;
        const fresh=draft.node.start && ctx.start!==data.day;
        ui.lock=!draft.node.start && ctx.start===data.day;
        if (fresh!==ui.fresh) {
            const backup={focus:ui.focus,context:ui.context,changeMainline:ui.changeMainline};
            if (ui.alternate) Object.assign(ui,ui.alternate);
            else setupFocus({...ctx.restore,start:data.day},null);
            ui.alternate=backup;
            ui.fresh=fresh;
        }
        redraw();
    }
    function representatives(name = ui.active) {
        const topic = topics().get(name);
        return topic ? reviewTopicStocks(topic) : new Map();
    }
    function strongestLine() {
        const f = ui.focus;
        if (!f.start || ui.lock || !f.strongest) return null;
        if (ui.context.cycle_lines) return ui.context.cycle_lines.find(line=>line.name===f.strongest);
        const names = f.mainline.split(/[、，,；;\n]/).map(s=>s.trim());
        return names.includes(f.strongest) ? {name:f.strongest,stocks:names.length===1 ? f.roster : []} : null;
    }
    function refreshRepresentatives() {
        const line = strongestLine();
        if (line?.name !== ui.pendingLine) {
            ui.pendingLine = line?.name;
            ui.pendingStocks.clear();
        }
        paintRepresentatives();
    }
    function addRepresentative() {
        const topic = topics().get(ui.active);
        const row = topic.name ? $('themeDescription').firstElementChild : ui.activeRow;
        if (!ui.rows.includes(row)) ui.rows.push(row);
        const stock = {code:'',name:''};
        row.stocks.push(stock);
        ui.undo = null;
        paintRepresentatives(stock);
        judgmentView.changed();
    }
    function paintRepresentatives(focusStock) {
        const list = $('topicStockList');
        if (!list) return;
        const entries = representatives(), line = strongestLine();
        $('topicStockCount').textContent = entries.size;
        list.replaceChildren();
        for (const [key,entry] of entries) {
            const {members} = entry, stock = members[0].stock;
            const roles = new Set(members.map(m=>reviewFocus.identity(m.stock)));
            const item = reviewStockRow.create(stock,data.day,{
                identity:roles.size===1 ? [...roles][0] : '',
                hint:roles.size>1 ? '各记录身份不同' : '',
                onIdentity(value) {
                    for (const m of members) { m.stock.identity=value.trim(); delete m.stock.leader; }
                    judgmentView.changed();
                },
                onEdit(text) {
                    for (const member of members) reviewStockRow.setValue(member.stock,text);
                    ui.pendingStocks.delete(stock);
                    paintAction();
                    judgmentView.changed();
                },
                onRemove() {
                    removeRepresentative(key);
                    redraw();
                    $('themeRepresentatives').querySelector('h4').focus();
                    judgmentView.changed();
                }
            });
            const action = item.querySelector('[data-stock-action]');
            function paintAction() {
                action.hidden = !line || line.name!==ui.active;
                const ref = reviewStockRow.reference(stock);
                const already = ref && line?.stocks.some(s=>ref.code ? s.code===ref.code : s.name===ref.name);
                const pending = ui.pendingStocks.has(stock);
                action.disabled = !ref || already;
                action.textContent = already ? '已入前排' : pending ? '撤销入前排' : '入前排';
                action.title = '保存时加入周期主线核心股池';
                action.setAttribute('aria-pressed',String(!!already || pending));
            }
            paintAction();
            action.onclick = () => {
                if (!ui.pendingStocks.delete(stock)) ui.pendingStocks.add(stock);
                paintAction();
                judgmentView.changed();
            };
            list.append(item);
            if (stock===focusStock) item.querySelector('[data-stock-value]').focus();
        }
    }
    function removeRepresentative(key) {
        const entry = representatives().get(key);
        if (!entry) return false;
        const theme = ui.active, activeRow = ui.activeRow;
        const positions = entry.members.map(({row,stock})=>({row,stock,index:row.stocks.indexOf(stock)}));
        for (const {row,stock} of positions) row.stocks.splice(row.stocks.indexOf(stock),1);
        ui.undo = {message:'已移除「'+(reviewStockRow.value(entry.members[0].stock) || '空行')+'」',restore() {
            for (const {row,stock,index} of positions) row.stocks.splice(index,0,stock);
            ui.active = theme;
            ui.activeRow = activeRow;
        }};
        return true;
    }
    function group(g) {
        const row = document.createElement('fieldset');
        row.className = 'daily-direction';
        row.dataset.theme = g.theme || '';
        row.dataset.state = g.state || '';
        row.stocks = (g.stocks || []).map(({code,name,identity,leader})=>({
            code,name,...(identity!=null ? {identity} : leader ? {leader:true} : {})
        }));
        if (g.theme && !g.form) {
            row.classList.add('theme-description');
            row.innerHTML = dailyText.editor(g,'evidence','题材描述');
            return row;
        }
        row.innerHTML = '<label>赚钱形式<input data-form list="journalForms" maxlength="150" placeholder="选择或输入" value="'+
            safe(g.form)+'"></label>'+
            '<label data-free-state>今日状态<select></select></label>'+
            dailyText.editor(g,'evidence','表现依据')+
            '<div class="direction-actions"><button type="button" data-remove-group>移除这条记录</button></div>';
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
            ui = draft.ui = {words,rows,added:new Set(),pendingStocks:new Set(),tab:'dailyNode',original:data.focus_context,fresh:false};
            setupFocus(data.focus_context,j.focus);
        }
        ui = draft.ui;
        $('dailyWords').replaceChildren(ui.words);
        $('dailyExtra').open = $('independent').open = false;
        $('themePicker').hidden = true;
        $('addReviewTheme').setAttribute('aria-expanded','false');
        tab(ui.tab);
        formHints();
    }
    function leave() {
        ui = null;
        history.open = false;
        history.lastElementChild.replaceChildren();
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
        const cycleButton = editor.querySelector('[data-edit-cycle]');
        cycleButton.textContent = f.start && f.mainline ? '修改周期' : '确认周期';
        cycleButton.setAttribute('aria-expanded',String(!!ui.cycleOpen));
        $('dailyCycleFields').hidden = !ui.cycleOpen;
        $('dailyCycleLabel').textContent = ui.lock ? '待撤销起点 · ' + data.day :
            f.start ? f.start + ' 起 · ' + (f.mainline || '主线待确认') : '待确认周期起点';
        $('dailyCycleName').disabled = editor.querySelector('[data-apply-cycle]').disabled = !!ui.lock;
        $('dailyCycleName').closest('label').hidden = editor.querySelector('[data-apply-cycle]').hidden = !!ui.context.cycle_lines;
        $('cycleSharedHelp').hidden = !ui.context.cycle_lines;
        $('focusMarketNames').innerHTML = options(new Set([
            ...themes.keys(),...data.themes.map(t=>t.name),...(data.fact.strength || []).map(t=>t.name)]));
        const tool = $('dailyFormat');
        if ($('themeDetail').contains(tool)) formatVisibility();
        $('themeList').innerHTML = [...themes.values()].map(t =>
            '<button type="button" data-select-theme="'+safe(t.name)+'" aria-pressed="'+String(t===active)+'"><span><b>'+
            safe(t.name || '独立形式')+'</b> '+reviewFocus.badges(displayFocus(),t.name)+'</span><small>'+
            safe(t.conflict ? '状态待核对' : t.state || (t.groups.length ? '待标注' : '待填写'))+'</small></button>'
        ).join('');
        $('themeList').hidden = !themes.size;
        const undo = $('themeUndo');
        undo.hidden = !ui.undo;
        undo.firstElementChild.textContent = ui.undo?.message || '';

        const box = $('themeDetail');
        const stale = !ui.changeMainline && (f.start!==ui.context.start || ui.context.mainline && f.mainline!==ui.context.mainline);
        if (!active) {
            box.innerHTML = '<p class="theme-empty">用「＋ 添加题材」开始记录。</p>' +
                (stale && !ui.lock ? '<button type="button" data-use-cycle>改用当前周期</button>' : '');
            return;
        }
        const {name,groups,carrier,state,conflict} = active;
        const isMain = !ui.context.cycle_lines && !!name && name===f.mainline;
        const isBest = !!name && name===f.strongest;
        const rank = reviewFocus.rank(data,f);
        const stateOptions = judgmentChoices.stateOptions(judgmentChoices.values('states'),state);

        const descriptions = groups.map(g=>g.row).filter(row=>row.classList.contains('theme-description'));
        const formGroups = groups.filter(g=>!g.row.classList.contains('theme-description'));
        ui.activeRow = formGroups.some(g=>g.row===ui.activeRow) ? ui.activeRow : formGroups[0]?.row;
        const choices = formGroups.map(g=>'<button type="button" data-edit-form="'+ui.rows.indexOf(g.row)+'" aria-pressed="'+
            (g.row===ui.activeRow)+'">'+safe(g.form || '记录')+'</button>').join('');
        const formLabel = formGroups.length ? '＋ 再记一种形式' : '＋ 记录赚钱形式';
        const formPicker = ui.formOpen ?
            '<div class="theme-form-picker"><label>选择或输入赚钱形式<input id="reviewFormName" list="journalForms" maxlength="150"></label>'+
            '<button type="button" data-choose-form>打开或添加</button><button type="button" data-cancel-form>取消</button></div>' : '';
        const settings = isMain && !ui.lock ?
            '<label>关联行情名称<input data-link-name list="focusMarketNames" maxlength="150" value="'+safe(displayFocus().alias)+'"></label>'+
            '<button type="button" data-link>应用关联</button>' : '';
        const extra = (name ? '<label class="theme-check"><input type="checkbox" data-theme-carrier'+(carrier?' checked':'')+'>标为节点载体</label>' : '')+
            settings+(stale && !ui.lock ? '<button type="button" data-use-cycle>改用当前周期</button>' : '')+
            (name && !isMain && !ui.context.cycle_lines?.some(line=>line.name===name) ? '<button type="button" data-remove-theme>移除当日题材</button>' : '');
        box.innerHTML = '<div class="theme-detail-head"><h4 tabindex="-1">'+safe(name || '独立形式')+'</h4>'+
            (name ? '<button type="button" data-best aria-pressed="'+isBest+'">'+
                (isBest?'取消日内最强标记':canonical(rank.first)===name?'设为日内最强题材 · 榜首推荐':'设为日内最强题材')+'</button>' : '')+'</div>'+
            (name ? '<label class="theme-state-label">当日状态<select data-state-for="'+safe(name)+'">'+
                (conflict?'<option selected disabled>保留待核对</option>':'')+stateOptions+'</select></label>' : '')+
            (conflict?'<p class="daily-conflict">'+safe(conflict)+'</p>':'')+
            (name ? '<div id="themeDescription"></div>' : '')+
            '<section id="themeRepresentatives" class="daily-representatives"><h4 tabindex="-1">当日代表股 <small>身份选填 · <span id="topicStockCount"></span></small></h4>'+
            '<ul id="topicStockList"></ul>'+
            (name || ui.activeRow ? '<button type="button" class="stock-add" data-add-representative>＋ 添加代表股</button>' : '')+'</section>'+
            '<div class="theme-section-head"><strong>赚钱记录</strong><button type="button" data-add-form aria-expanded="'+
            ui.formOpen+'">'+formLabel+'</button></div>'+
            (choices?'<div class="theme-form-list" aria-label="已记赚钱形式">'+choices+'</div>':'')+formPicker+
            '<div id="activeThemeForm"></div>'+
            (extra ? '<details id="themeSettings"><summary>题材设置</summary>'+extra+'</details>' : '');
        if (name) {
            if (!descriptions.length) {
                const row = group({theme:name,state:conflict ? '' : state});
                row.dataset.newDirection = '';
                descriptions.push(row);
            }
            // A historical theme can have several separately formatted paragraphs.
            const written = descriptions.filter(row=>row.querySelector('[data-rich]').textContent.trim());
            $('themeDescription').append(...(written.length ? written : descriptions.slice(0,1)));
        }
        if (conflict) box.querySelector('[data-state-for]').selectedIndex = 0;
        const settingsPanel = $('themeSettings');
        if (settingsPanel) settingsPanel.open = ui.settingsOpen === name;
        if (ui.activeRow) {
            const label = ui.activeRow.querySelector('[data-free-state]');
            label.hidden = !!name;
            if (!name) label.querySelector('select').innerHTML = judgmentChoices.stateOptions(
                judgmentChoices.values('states'),ui.activeRow.dataset.state);
            $('activeThemeForm').append(ui.activeRow);
        }
        refreshRepresentatives();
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
        if ('editCycle' in d) {
            ui.cycleOpen = !ui.cycleOpen;
            $('dailyCycleName').value = f.mainline || ui.active || '';
            redraw();
            if (ui.cycleOpen) $('dailyCycleName').focus();
            return;
        }
        if ('cycleBoundary' in d) {
            tab('dailyNode');
            editor.querySelector('input[name="boundary"]:checked')?.focus();
            return;
        }
        if ('applyCycle' in d) {
            const field = $('dailyCycleName'), name = field.value.trim();
            if (!name) { field.focus(); field.setCustomValidity('请填写周期主线'); field.reportValidity(); return; }
            const strongest = f.strongest, source = f.source;
            if (!ui.context.start) $('start').click();
            const current = ui.focus;
            if (current.start !== ui.context.start || current.mainline !== name) {
                current.start = ui.context.start;
                current.mainline = name;
                const inherited = name === ui.context.mainline ? ui.context : {};
                current.alias = inherited.alias || '';
                current.roster = inherited.roster || [];
                ui.aliasCleared = true;
            }
            current.strongest = source==='rank' ? reviewFocus.rank(data,current).first : strongest;
            current.source = current.strongest ? source : 'none';
            ui.changeMainline = name !== ui.context.mainline;
            ui.cycleOpen = false;
            selectTheme(name);
            judgmentView.changed();
            return;
        }
        if ('addRepresentative' in d) { addRepresentative(); return; }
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
        } else if ('removeGroup' in d) {
            const index = ui.rows.indexOf(row), name = ui.active;
            ui.rows.splice(index,1);
            // Deleting a named theme's earning form should retain its representatives.
            const remaining = representatives();
            const orphaned = name ? row.stocks.filter(s=>!remaining.has(s.code || s.name)) : [];
            let holder;
            if (orphaned.length) {
                holder = entries().find(g=>g.theme===row.dataset.theme && !g.form)?.row;
                if (!holder) {
                    holder = group({theme:row.dataset.theme,state:row.dataset.state});
                    holder.dataset.newDirection = '';
                    ui.rows.push(holder);
                }
                holder.stocks.push(...orphaned);
            }
            ui.undo = {message:'已移除记录',restore() {
                if (holder) holder.stocks = holder.stocks.filter(s=>!orphaned.includes(s));
                ui.rows.splice(index,0,row);
                ui.active = name;
                ui.activeRow = row;
            }};
        } else if ('removeTheme' in d) {
            removeTopic(topics().get(ui.active));
        } else return;
        redraw();
        judgmentView.changed();
    });

    editor.addEventListener('toggle', e => {
        if (!ui || !e.target.isConnected) return;
        if (e.target.id==='themeSettings') ui.settingsOpen = e.target.open ? ui.active : null;
    },true);
    editor.addEventListener('keydown',e => {
        if (!ui || e.key!=='Enter' || e.isComposing) return;
        if (e.target.id==='dailyCycleName') { e.preventDefault(); editor.querySelector('[data-apply-cycle]').click(); return; }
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
        if (ui && e.target.id==='dailyCycleName') { e.target.setCustomValidity(''); return; }
        if (ui && e.target.id==='themeQuery') { paintPicker(); return; }
        const description = e.target.closest('#themeDescription .theme-description');
        if (ui && description && !ui.rows.includes(description)) ui.rows.push(description);
        if (ui && e.target.closest('.daily-direction,#dailyWords')) judgmentView.changed();
    });
    async function collect(node) {
        const f=ui.focus, rows = entries(), themes = topics(node);
        const resolved = new Map(), promotions = new Set();
        for (const theme of themes.values()) {
            const seen = new Set();
            for (const {members} of reviewTopicStocks(theme).values()) {
                const stock = members[0].stock;
                let ref;
                try {
                    ref = await reviewStockRow.resolve(stock,data.day);
                    const key = ref && (ref.code || ref.name);
                    if (key && seen.has(key)) throw Error('「'+(ref.name || ref.code)+'」在当日代表股中重复');
                    if (key) seen.add(key);
                } catch (error) {
                    tab('dailyThemesPane');
                    selectTheme(theme.name);
                    throw Error((theme.name || '独立形式')+' · '+error.message);
                }
                for (const member of members) {
                    resolved.set(member.stock,reviewStockRow.edited(stock) ? ref :
                        ref && {code:member.stock.code,name:member.stock.name});
                }
                if (ref?.code && ui.pendingStocks.has(stock) && strongestLine()?.name===theme.name)
                    promotions.add(ref.code);
            }
        }
        ui.promotionCodes = [...promotions];
        if (ui.cycleOpen && !ui.context.cycle_lines && $('dailyCycleName').value.trim() !== f.mainline) {
            tab('dailyThemesPane');
            $('dailyCycleName').focus();
            throw Error('请先将周期主线应用到草稿，或关闭周期编辑。');
        }
        const groups = [], bare = [...ui.added].map(canonical);
        for (let {row,theme,form,state} of rows) {
            const text = dailyText.collect(row,['evidence']);
            const stocks = row.stocks.filter(s=>resolved.get(s)).map(s=>({...s,...resolved.get(s)}));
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
        const roster = f.roster.map(({code,name,identity})=>({code,name,identity}));
        let focus={start:f.start,mainline:f.mainline,alias:f.alias,roster,strongest:f.strongest,
            source:f.source, version:ui.original.version};
        if (ui.changeMainline) focus.change_mainline = true;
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
    const promotionCodes = () => ui.promotionCodes || [];
    return {selectPane:tab,promotionCodes,begin,leave,collect,mount,setState,formHints,updateBoundary,
        openThemes() { if (ui) tab('dailyThemesPane'); }};
})();
