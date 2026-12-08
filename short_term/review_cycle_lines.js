// Confirmed lines and their rosters belong to the cycle. The dialog saves them together.
function editCycleLines(root, archive, markChanged, editingDay) {
    const find = selector => root.querySelector(selector);
    const choices = find('[data-line-choices]'), entry = find('[data-line-entry]');
    const name = find('[data-line-name]'), error = find('[data-line-error]');
    const addStock = find('[data-add-core]');
    const list = find('[data-line-stocks]');
    const asOf = archive.end && editingDay > archive.end ? archive.end : editingDay;
    const saved = archive.cycle_lines ?? archive.legacy_cycle_lines ??
        [...new Set((archive.mainline || '').split(/[、，,；;\n]/).map(s=>s.trim()).filter(Boolean))]
            .map(name=>({name,stocks:[]}));
    const lines = saved.map(line=>({name:line.name,stocks:line.stocks.map(stock=>({...stock}))}));
    let active = lines[0], renaming = null;
    const undo = document.createElement('button');
    undo.type = 'button';
    undo.hidden = true;
    root.append(undo);

    function offerUndo(label, restore) {
        undo.textContent = '撤销移除「'+label+'」';
        undo.hidden = false;
        undo.onclick = () => {
            restore();
            undo.hidden = true;
            render();
            markChanged();
        };
    }
    function setError(message) {
        error.textContent = message;
        name.setAttribute('aria-invalid',String(!!message));
        if (message) name.focus();
    }
    function beginEntry(line = null) {
        undo.hidden = true;
        renaming = line;
        entry.hidden = false;
        name.value = line?.name || '';
        setError('');
        render();
        name.focus();
        name.select();
    }
    function finishEntry() {
        renaming = null;
        name.value = '';
        entry.hidden = lines.length > 0;
        setError('');
    }
    function lineAction(label, handler, attribute) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = label;
        button.setAttribute(attribute,'');
        button.onclick = handler;
        return button;
    }
    function render() {
        choices.replaceChildren();
        for (const line of lines) {
            const button = lineAction(line.name,()=>{
                if (!entry.hidden && name.value.trim()) {
                    setError('请先确认或取消正在编辑的主线');
                    return;
                }
                active = line;
                finishEntry();
                render();
                choices.querySelector('[aria-pressed=true]').focus();
            },'data-line-select');
            button.setAttribute('aria-pressed',String(active===line));
            choices.append(button);
        }
        if (active && entry.hidden) {
            const actions = document.createElement('span');
            actions.className = 'line-actions';
            choices.append(actions);
            actions.append(lineAction('修改名称',()=>beginEntry(active),'data-rename-line'));
            actions.append(lineAction('移除',()=>{
                const removed = active, index = lines.indexOf(active);
                lines.splice(index,1);
                active = lines[Math.min(index,lines.length-1)];
                finishEntry();
                render();
                markChanged();
                offerUndo(removed.name,()=>{
                    for (const stock of removed.stocks) {
                        const code = reviewStockRow.reference(stock)?.code;
                        const peer = code && lines.flatMap(l=>l.stocks).find(s=>reviewStockRow.reference(s)?.code===code);
                        if (peer) stock.leader = peer.leader;
                    }
                    lines.splice(index,0,removed);
                    active = removed;
                    finishEntry();
                });
            },'data-delete-line'));
        }
        find('[data-new-line]').hidden = !entry.hidden;
        find('[data-cancel-line]').hidden = !lines.length;
        find('[data-core-context]').textContent = active ? active.name+' · '+active.stocks.length+' 只' : '';
        addStock.disabled = !active || !entry.hidden;
        const empty = find('[data-core-empty]');
        empty.textContent = active ? '这条主线还没有核心个股。' : '确认周期主线后，即可添加核心个股。';
        empty.hidden = !!active?.stocks.length;
        list.replaceChildren();
        for (const stock of active?.stocks || []) {
            const item = reviewStockRow.create(stock,asOf,{
                identity:stock.identity,
                onIdentity(value) { stock.identity = value; markChanged(); },
                onEdit() {
                    const current = reviewStockRow.reference(stock);
                    const peer = current?.code && lines.flatMap(l=>l.stocks).find(s=>s!==stock &&
                        reviewStockRow.reference(s)?.code===current.code);
                    stock.leader = !!peer?.leader;
                    paint();
                    markChanged();
                },
                onRemove() {
                    const line = active, index = line.stocks.indexOf(stock);
                    line.stocks.splice(index,1);
                    render();
                    markChanged();
                    offerUndo(reviewStockRow.value(stock) || '空行',()=>{
                        const code = reviewStockRow.reference(stock)?.code;
                        const peer = code && lines.flatMap(l=>l.stocks).find(s=>reviewStockRow.reference(s)?.code===code);
                        if (peer) stock.leader = peer.leader;
                        line.stocks.splice(index,0,stock);
                    });
                }
            });
            const leader = item.querySelector('[data-stock-action]');
            leader.hidden = false;
            function paint() {
                leader.disabled = !reviewStockRow.value(stock).trim();
                leader.setAttribute('aria-pressed',String(!!stock.leader));
                leader.textContent = stock.leader ? '✓ 周期龙头' : '标为龙头';
                leader.title = stock.leader ? '解除周期龙头标记' : '标为周期龙头';
            }
            paint();
            leader.onclick = () => {
                stock.leader = !stock.leader;
                const ref = reviewStockRow.reference(stock);
                for (const line of lines) for (const peer of line.stocks) {
                    const other = reviewStockRow.reference(peer);
                    if (ref?.code && ref.code===other?.code || ref?.name && ref.name===other?.name)
                        peer.leader = stock.leader;
                }
                paint();
                markChanged();
            };
            list.append(item);
        }
    }
    function confirm() {
        const value = name.value.trim();
        if (!value) { setError('请填写主线题材名称'); return; }
        if (lines.some(line=>line!==renaming && line.name===value)) {
            setError('这条主线已经存在'); return;
        }
        if (renaming) renaming.name = value;
        else { active = {name:value,stocks:[]}; lines.push(active); }
        finishEntry();
        undo.hidden = true;
        render();
        markChanged();
        addStock.focus();
    }
    find('[data-confirm-line]').onclick = confirm;
    find('[data-new-line]').onclick = () => beginEntry();
    find('[data-cancel-line]').onclick = () => { finishEntry(); render(); find('[data-new-line]').focus(); };
    name.setAttribute('aria-describedby','cycleLineError');
    error.id = 'cycleLineError';
    name.oninput = () => setError('');
    name.onkeydown = e => {
        if (e.key==='Enter' && !e.isComposing) { e.preventDefault(); confirm(); }
    };

    addStock.onclick = () => {
        active.stocks.push({code:'',name:''});
        render();
        markChanged();
        list.lastElementChild.querySelector('[data-stock-value]').focus();
    };
    finishEntry();
    render();
    return async () => {
        if (!entry.hidden && (name.value.trim() || renaming)) {
            setError('请先点击「确认主线」，或取消本次名称编辑');
            throw Error('主线名称尚未确认');
        }
        const result = [];
        for (const line of lines) {
            const stocks = [], seen = new Set();
            for (const stock of line.stocks) {
                try {
                    const ref = await reviewStockRow.resolve(stock,asOf);
                    if (!ref) continue;
                    if (seen.has(ref.code)) throw Error('「'+ref.name+'」在该主线中重复');
                    seen.add(ref.code);
                    stocks.push({...ref,...(stock.identity?.trim() && {identity:stock.identity.trim()}),
                        ...(stock.leader && {leader:true})});
                } catch (err) {
                    active = line;
                    render();
                    throw Error(line.name+' · '+err.message);
                }
            }
            result.push({name:line.name,stocks});
        }
        return result;
    };
}
