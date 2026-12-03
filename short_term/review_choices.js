const judgmentChoices = (() => {
    const dialog = $('choiceDialog'), input = $('choiceName');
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
    function open(kind, theme) {
        if (readOnly) return;
        const state = kind === 'states';
        const day = data.day;
        const library = values(kind);
        $('choiceTitle').textContent = state ? '新增状态 · ' + theme : '新增赚钱形式';
        $('choiceLabel').textContent = state ? '状态名称' : '形式名称';
        input.placeholder = state ? '如 分歧转强' : '如 趋势加速';
        input.value = '';
        input.oninput = () => {
            $('choiceError').textContent = '';
            input.removeAttribute('aria-invalid');
            $('choiceApply').textContent = library.includes(input.value.trim()) ? '选用已有项' : '添加并选用';
        };
        input.oninput();
        $('choiceEditor').onsubmit = event => {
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
                $('choiceError').textContent = error;
                input.setAttribute('aria-invalid','true');
                input.focus();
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
    $('choiceCancel').onclick = () => dialog.close();
    return {values, drawForms, open};
})();
