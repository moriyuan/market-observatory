const judgmentChoices = (() => {
    const nodeDialog = $('choiceDialog');
    // Keep the journal's picker in this document if the judgment panel is in PiP.
    const journalDialog = nodeDialog.cloneNode(true);
    for (const el of [journalDialog,...journalDialog.querySelectorAll('[id]')]) el.id = 'journal-' + el.id;
    journalDialog.setAttribute('aria-labelledby','journal-choiceTitle');
    journalDialog.querySelector('input').setAttribute('aria-describedby','journal-choiceHelp journal-choiceError');
    document.body.append(journalDialog);
    function stateOptions(states, selected) {
        const names = new Set(states);
        if (selected) names.add(selected);
        return '<option value="">待标注</option>' + [...names].map(name =>
            '<option value="' + safe(name) + '"' + (selected === name ? ' selected' : '') + '>' +
            safe(name) + '</option>').join('') + (readOnly ? '' : '<option data-new-state>＋ 新增状态</option>');
    }
    function values(kind) {
        const n = judgmentView.node;
        const current = kind === 'states' ? Object.values(n.theme_states) : n.forms;
        return [...new Set([...data.judgment_choices[kind], ...judgmentView.additions[kind], ...current])];
    }
    function drawForms() {
        buttons('forms', values('forms'), judgmentView.node.forms, 'forms');
        if (!readOnly) {
            const add = document.createElement('button');
            add.type = 'button';
            add.id = 'addProfitForm';
            add.textContent = '＋ 新增形式';
            add.onclick = () => open('forms');
            $('forms').append(add);
        }
    }
    function open(kind, theme, journal = null) {
        if (readOnly) return;
        const dialog = journal ? journalDialog : nodeDialog;
        const field = id => dialog.querySelector('#' + (journal ? 'journal-' : '') + id);
        const input = field('choiceName');
        const state = kind === 'states';
        const day = data.day;
        const library = journal ? journal.states : values(kind);
        field('choiceTitle').textContent = state ? '新增状态 · ' + theme : '新增赚钱形式';
        field('choiceLabel').textContent = state ? '状态名称' : '形式名称';
        input.placeholder = state ? '如 分歧转强' : '如 趋势加速';
        input.value = '';
        input.oninput = () => {
            field('choiceError').textContent = '';
            input.removeAttribute('aria-invalid');
            field('choiceApply').textContent = library.includes(input.value.trim()) ? '选用已有项' : '添加并选用';
        };
        input.oninput();
        field('choiceCancel').onclick = () => dialog.close();
        field('choiceEditor').onsubmit = event => {
            event.preventDefault();
            if (readOnly || data.day !== day) return;
            const name = input.value.trim(), n = judgmentView.node;
            const existing = library.includes(name);
            const selected = state ? n.theme_states[theme] === name : n.forms.includes(name);
            let error = '';
            if (!name) error = '请输入名称';
            else if ([...name].length > 24 || /[\x00-\x1f\x7f]/.test(name)) error = '请输入 24 字以内的单行名称';
            else if (state && ['待标注', '＋ 新增状态'].includes(name)) error = '请使用其他状态名称';
            else if (!state && !selected && n.forms.length >= 100) error = '每天最多勾选 100 种形式';
            if (error) {
                field('choiceError').textContent = error;
                input.setAttribute('aria-invalid','true');
                input.focus();
                return;
            }
            if (journal) {
                journal.apply(name);
                dialog.close();
                return;
            }
            if (!existing) {
                judgmentView.additions[kind].push(name);
            }
            if (!selected || !existing) {
                if (state) {
                    n.theme_states[theme] = name;
                    cycleTimeline.editor(data, n);
                } else {
                    if (!selected) n.forms.push(name);
                    drawForms();
                }
                refreshNode();
            }
            dialog.close();
            const target = state ? $('themeStates').querySelector('[data-state-for="' + CSS.escape(theme) + '"]')
                : $('forms').querySelector('input[value="' + CSS.escape(name) + '"]');
            target?.focus({preventScroll:true});
        };
        dialog.showModal();
    }
    return {values, stateOptions, drawForms, open};
})();
