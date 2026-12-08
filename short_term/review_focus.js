// Recommendations use the same ranked closing pool as 今日主线.
const reviewFocus = (() => {
    function canonical(f,name) {
        return name && f.mainline && f.alias===name ? f.mainline : name;
    }
    function rank(model,f) {
        const rows = model.themes || [], [a,b] = rows;
        const tie = b && ['count','multi','high'].every(k => (a[k] || 0)===(b[k] || 0));
        const reason = !a ? '暂无榜单' : !model.fact.complete ? '涨停池未全' : tie ? '榜首并列' : '';
        return {reason,first:reason?'':canonical(f,a.name),
            other:rows.filter(t=>canonical(f,t.name)!==f.mainline).slice(0,2)};
    }
    function badges(f,name) {
        if (!name) return '';
        return ((f.cycle_lines ? f.cycle_lines.some(line=>line.name===name) : f.mainline===name)?'<span class="focus-label is-main">周期主线</span>':'')+
            (f.strongest===name?'<span class="focus-label is-best" title="'+
            (f.source==='rank'?'收盘涨停池榜首':'作者选择')+'">◆ 日内最强题材</span>':'');
    }
    function identity(s) {
        return s.identity ?? (s.leader ? '龙头' : '');
    }
    function create(model, saved, context=model.focus_context || {}) {
        const f = {start:context.start || '',mainline:context.mainline || '',alias:context.alias || '',
            roster:context.roster || [],strongest:'',source:'none',...saved};
        const first = rank(model,f).first;
        if (!saved && !model.note?.node?.confirmed && !Object.keys(model.note?.journal || {}).length && first) {
            f.strongest=first;
            f.source='rank';
        }
        return f;
    }
    function bareDirection(f,name,state,alreadyRecorded) {
        return Boolean(name && name!==f.mainline && !alreadyRecorded &&
            (state || (name===f.strongest && f.source==='manual')));
    }
    function archiveAlias(start,mainline,day) {
        return start === '2026-11-27' && mainline === '华为国产算力' &&
            day >= start && day <= '2026-12-04' ? '华为概念' : '';
    }
    function stockReference(input) {
        const value = input.trim();
        if (!value) return null;
        const match = /^(\d{6})(?:\s+(.+))?$/.exec(value);
        return {code:match?.[1] || '',name:match ? (match[2] || '') : value};
    }
    return {canonical,rank,badges,identity,create,bareDirection,archiveAlias,stockReference};
})();

// The edit text belongs to the stock object so switching themes keeps incomplete rows.
const reviewStockRow = (() => {
    const drafts = new WeakMap();
    let sequence = 0;
    const label = s => [s.code,s.name].filter(Boolean).join(' ');
    const value = s => drafts.get(s) ?? label(s);
    const setValue = (s,text) => drafts.set(s,text);
    const reference = s => reviewFocus.stockReference(value(s));
    const lookup = (day,q) => api('journal/stocks?day='+day+'&q='+encodeURIComponent(q));

    async function resolve(stock, day) {
        const raw = value(stock).trim();
        if (raw && raw===label(stock)) return {code:stock.code,name:stock.name};
        if (!raw) {
            if (stock.code || stock.name || stock.identity?.trim() || stock.leader)
                throw Error('请填写股票代码或名称，或点击 × 移除这一行');
            return null;
        }
        const parsed = reviewFocus.stockReference(raw);
        if (parsed.code && parsed.name) return parsed;
        const matches = await lookup(day,raw);
        const hits = matches.filter(s=>s.code===raw || s.name===raw);
        if (hits.length!==1) throw Error('「'+raw+'」无法唯一匹配，请从候选中选择或填写完整代码和名称');
        return {code:hits[0].code,name:hits[0].name};
    }

    function create(stock, day, {identity, hint, onIdentity, onEdit, onRemove}) {
        const item = document.createElement('li');
        item.className = 'review-stock-row';
        item.innerHTML = '<input data-stock-value aria-label="股票代码或名称" placeholder="股票代码或名称" autocomplete="off" maxlength="165">'+
            '<datalist></datalist><input data-stock-identity maxlength="16" aria-label="股票身份（选填）" placeholder="身份">'+
            '<button type="button" data-stock-action hidden></button><button type="button" data-stock-remove aria-label="移除个股">×</button>';
        const field = item.querySelector('[data-stock-value]'), choices = item.querySelector('datalist');
        const role = item.querySelector('[data-stock-identity]');
        choices.id = 'review-stock-options-'+(++sequence);
        field.setAttribute('list',choices.id);
        field.value = value(stock);
        role.value = identity || '';
        if (hint) role.placeholder = hint;
        role.oninput = () => onIdentity(role.value);
        item.querySelector('[data-stock-remove]').onclick = onRemove;
        let timer;
        field.oninput = () => {
            setValue(stock,field.value);
            onEdit(field.value);
            clearTimeout(timer);
            choices.replaceChildren();
            const q = field.value.trim();
            const ref = reference(stock);
            if (!q || ref.code && ref.name) return;
            timer = setTimeout(async () => {
                if (!field.isConnected) return;
                try {
                    const rows = await lookup(day,q);
                    if (field.value.trim()!==q || !field.isConnected) return;
                    choices.replaceChildren(...rows.map(s=>new Option(label(s),label(s))));
                } catch { /* Saving retries the lookup for an incomplete reference. */ }
            },160);
        };
        field.addEventListener('keydown',e=>{
            if (e.key==='Enter' && !e.isComposing) e.preventDefault();
        });
        return item;
    }
    return {create,resolve,value,setValue,reference,edited:s=>drafts.has(s)};
})();
