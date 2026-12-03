const builtInPlanModes = ['题材启动领涨', '高位接力', '抱团龙头', '低位补涨', '轮动分支龙头', '前排核心容量低吸', '拐点最高标'];
const pendingPlanModes = new Set();
const blankMainline = () => ({name: '', outlook: ''});

function outlookField(label, value, attrs, editing, hint = '') {
    const caption = '<span class="outlook-label">' + label + '</span>';
    if (!editing) return '<div class="outlook-field">' + caption + '<p>' + safe(value || '—') + '</p></div>';
    return '<label class="outlook-field">' + caption + '<textarea rows="2" maxlength="6000" ' + attrs +
        ' placeholder="' + hint + '">\n' + safe(value) + '</textarea></label>';
}

function legacyOutlook(plan, key, label, editing) {
    if (!plan[key]) return '';
    return '<div class="outlook-legacy">' +
        outlookField(label + '（原文）', plan[key], 'data-plan="' + key + '"', editing) + '</div>';
}

function mainlineCards(lines, editing, historical = false) {
    return lines.map((line, index) => {
        const name = editing
            ? '<label class="line-name"><span class="outlook-label">主线名称</span><input data-line-field="name" maxlength="150" value="' +
                safe(line.name) + '" placeholder="填写题材名称"></label>'
            : '<h4>' + safe(line.name || '未命名主线') + '</h4>';
        const remove = editing ? '<button type="button" class="line-remove" data-line-remove aria-label="移除主线 ' +
            safe(line.name || String(index + 1)) + '">移除</button>' : '';
        return '<div class="mainline-card" data-line-index="' + index + '"><div class="mainline-head">' +
            name + remove + '</div>' + outlookField(historical ? '主线预期' : '明日演绎预期', line.outlook, 'data-line-field="outlook"', editing,
                '写下这条主线可能的走势和验证信号') + '</div>';
    }).join('');
}

function availablePlanModes() {
    return [...new Set([...builtInPlanModes, ...data.plan_mode_library, ...note.plan.selected_modes])];
}

function modeChips(plan, editing) {
    const selected = plan.selected_modes || [];
    return (editing ? availablePlanModes() : selected).map(name => editing
        ? '<button type="button" class="plan-mode" data-mode-name="' + safe(name) + '" aria-pressed="' +
            selected.includes(name) + '"><span aria-hidden="true" class="mode-check"></span>' + safe(name) + '</button>'
        : '<span class="plan-mode selected-mode">' + safe(name) + '</span>').join('');
}

function planOutlook(plan, editing, historical = false) {
    const market = editing || plan.node_expectation || plan.market_outlook
        ? '<div class="outlook-market">' +
            outlookField(historical ? '节点预期' : '明天节点预期', plan.node_expectation, 'data-plan="node_expectation"', editing, '如分歧、修复或回流') +
            outlookField(historical ? '大盘演绎预期' : '明日大盘演绎预期', plan.market_outlook, 'data-plan="market_outlook"', editing, '写下指数、量能和承接的预期') + '</div>'
        : '';
    const lines = (plan.mainlines || []).filter(line => editing || hasPlanText(line));
    const addLine = editing ? '<button type="button" class="outlook-add" data-line-add>＋ 添加主线</button>' : '';
    const addMode = editing ? '<button type="button" class="outlook-add" data-mode-add>＋ 添加模式</button>' +
        '<div class="mode-entry" hidden><input aria-label="新模式名称" maxlength="150" placeholder="新模式名称">' +
        '<button type="button" data-mode-confirm>添加</button><button type="button" data-mode-cancel>取消</button></div>' : '';
    const empty = '<p class="outlook-empty">未填写</p>';
    return '<section class="outlook-section"><h3>大盘预期</h3>' + market + legacyOutlook(plan, 'market', '大盘预期', editing) +
        (!market && !plan.market ? empty : '') + '</section>' +
        '<section class="outlook-section"><h3>' + (historical ? '主线演绎' : '明天主线演绎') +
        '</h3><div class="outlook-lines">' + mainlineCards(lines, editing, historical) +
        '</div>' + addLine + legacyOutlook(plan, 'themes', '主线演绎', editing) + (!lines.length && !plan.themes && !editing ? empty : '') + '</section>' +
        '<section class="outlook-section"><h3>适合模式</h3><div class="outlook-modes"><div class="mode-choices">' + modeChips(plan, editing) +
        '</div>' + addMode + '</div>' + legacyOutlook(plan, 'modes', '适合模式', editing) +
        (!editing && !plan.selected_modes?.length && !plan.modes ? empty : '') + '</section>';
}

function refreshMainlines(index, field) {
    const grid = $('plan').querySelector('.outlook-lines');
    grid.innerHTML = mainlineCards(note.plan.mainlines, true);
    fitPlanTextareas(grid);
    const target = grid.children[index]?.querySelector('[data-line-field="' + field + '"]');
    (target || $('plan').querySelector('[data-line-add]')).focus();
}

function bringMainlineIntoPlan(name) {
    const lines = note.plan.mainlines;
    let index = lines.findIndex(line => line.name.trim() === name);
    if (index < 0) {
        index = lines.findIndex(line => !hasPlanText(line));
        if (index < 0) {
            if (lines.length >= 100) return message('每份计划最多可填写 100 条主线');
            index = lines.push(blankMainline()) - 1;
        }
        lines[index].name = name;
        planChanged();
    }
    refreshMainlines(index, 'outlook');
}

function bindPlanOutlook(root) {
    const editable = () => planEditing && !readOnly && !planSubmission;
    root.oninput = ({target}) => {
        if (!editable()) return;
        if (target.dataset.plan) note.plan[target.dataset.plan] = target.value;
        else if (target.dataset.lineField) {
            note.plan.mainlines[target.closest('[data-line-index]').dataset.lineIndex][target.dataset.lineField] = target.value;
        } else return;
        fitPlanTextarea(target);
        planChanged();
    };
    function modeEntry(open) {
        const entry = root.querySelector('.mode-entry'), add = root.querySelector('[data-mode-add]');
        entry.hidden = !open;
        add.hidden = open;
        const field = entry.querySelector('input');
        field.value = '';
        (open ? field : add).focus();
    }
    function selectMode(name, selected) {
        const choices = new Set(note.plan.selected_modes);
        if (selected && !choices.has(name) && choices.size >= 100) return message('每份计划最多可选择 100 个模式');
        if (selected) choices.add(name); else choices.delete(name);
        note.plan.selected_modes = availablePlanModes().filter(mode => choices.has(mode));
        const group = root.querySelector('.mode-choices');
        group.innerHTML = modeChips(note.plan, true);
        [...group.children].find(button => button.dataset.modeName === name)?.focus();
        planChanged();
    }
    function confirmMode() {
        const field = root.querySelector('.mode-entry input');
        const name = field.value.trim();
        if (!name) return field.focus();
        if (!availablePlanModes().includes(name)) {
            if (note.plan.selected_modes.length >= 100) return message('每份计划最多可选择 100 个模式');
            data.plan_mode_library.push(name);
            pendingPlanModes.add(name);
        }
        modeEntry(false);
        selectMode(name, true);
    }
    root.onclick = ({target}) => {
        const button = target.closest('button');
        if (!button || !editable()) return;
        const lines = note.plan.mainlines;
        if (button.hasAttribute('data-line-add')) {
            if (lines.length >= 100) return message('每份计划最多可填写 100 条主线');
            lines.push(blankMainline());
            refreshMainlines(lines.length - 1, 'name');
        } else if (button.hasAttribute('data-line-remove')) {
            const index = Number(button.closest('[data-line-index]').dataset.lineIndex);
            if (hasPlanText(lines[index]) && !window.confirm('移除这条主线？')) return;
            lines.splice(index, 1);
            refreshMainlines(Math.min(index, lines.length - 1), 'name');
            planChanged();
        } else if (button.hasAttribute('data-mode-name')) selectMode(button.dataset.modeName, button.getAttribute('aria-pressed') !== 'true');
        else if (button.hasAttribute('data-mode-add')) modeEntry(true);
        else if (button.hasAttribute('data-mode-confirm')) confirmMode();
        else if (button.hasAttribute('data-mode-cancel')) modeEntry(false);
    };
    root.onkeydown = e => {
        if (!editable() || e.isComposing || !e.target.matches('.mode-entry input')) return;
        if (e.key === 'Enter') { e.preventDefault(); confirmMode(); }
        if (e.key === 'Escape') { e.preventDefault(); modeEntry(false); }
    };
}
