const judgmentChoices = (() => {
    const nodeDialog = $('choiceDialog');
    function emotionColor(name, editing) {
        const sources = [data.emotion_aliases, data.emotion_choices];
        if (editing) sources.push(judgmentView.emotionAdditions);
        for (const source of sources) {
            if (source && Object.hasOwn(source,name)) return source[name];
        }
    }
    function emotionWord(name, editing = false) {
        return '<span class="emotion-word" data-emotion-color="' +
            safe(emotionColor(name,editing) || 'neutral') + '">' + safe(name) + '</span>';
    }
    function emotions(names, empty = '情绪待标注') {
        return (names || []).filter(name => typeof name === 'string' && name.trim())
            .map(name => emotionWord(name)).join(' · ') || safe(empty);
    }
    function emotionHeaderTone(names) {
        const recorded = (names || []).filter(name => typeof name === 'string' && name.trim());
        const tone = recorded.map(name => emotionColor(name)).find(color => color && color !== 'neutral');
        return tone || (recorded.length ? 'neutral' : '');
    }
    function drawEmotions() {
        const selected = judgmentView.node.tags;
        buttons('tags', [...new Set([...values('emotions'),...selected])], selected, 'tags');
        $('addEmotion').onclick = () => open('emotions');
    }
    function stateOptions(states, selected) {
        const names = new Set(states);
        if (selected) names.add(selected);
        return '<option value="">待标注</option>' + [...names].map(name =>
            '<option value="' + safe(name) + '"' + (selected === name ? ' selected' : '') + '>' +
            safe(name) + '</option>').join('') + (readOnly ? '' : '<option data-new-state>＋ 新增状态</option>');
    }
    function values(kind) {
        if (kind === 'emotions')
            return [...Object.keys(data.emotion_choices), ...Object.keys(judgmentView.emotionAdditions)];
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
    function open(kind, theme, apply = null) {
        if (readOnly) return;
        const dialog = nodeDialog;
        const field = id => dialog.querySelector('#' + id);
        const input = field('choiceName');
        const state = kind === 'states';
        const emotion = kind === 'emotions';
        const color = field('choiceColor');
        const day = data.day;
        const library = values(kind);
        field('choiceTitle').textContent = emotion ? '新增当日状态' : state ? '新增状态 · ' + theme : '新增赚钱形式';
        field('choiceLabel').textContent = state || emotion ? '状态名称' : '形式名称';
        input.placeholder = state || emotion ? '如 分歧转强' : '如 趋势加速';
        field('choicePalette').hidden = !emotion;
        let chosen = 'neutral';
        color.onchange = () => {
            chosen = color.value;
            color.setAttribute('data-emotion-color',chosen);
        };
        input.value = '';
        input.oninput = () => {
            const name = input.value.trim();
            field('choiceError').textContent = '';
            input.removeAttribute('aria-invalid');
            field('choiceApply').textContent = library.includes(name) ? '选用已有项' : '添加并选用';
            if (emotion) {
                const fixed = emotionColor(name,true);
                color.disabled = !!fixed;
                color.value = fixed || chosen;
                color.setAttribute('data-emotion-color',color.value);
                field('choiceColorLabel').textContent = fixed ? '文字颜色（沿用已有配色）' : '文字颜色';
            }
        };
        input.oninput();
        field('choiceCancel').onclick = () => dialog.close();
        field('choiceEditor').onsubmit = event => {
            event.preventDefault();
            if (readOnly || data.day !== day) return;
            const name = input.value.trim(), n = judgmentView.node;
            const existing = library.includes(name);
            const selected = emotion ? n.tags.includes(name) : state ? n.theme_states[theme] === name : n.forms.includes(name);
            let error = '';
            if (!name) error = '请输入名称';
            else if ([...name].length > 24 || /[\x00-\x1f\x7f]/.test(name)) error = '请输入 24 字以内的单行名称';
            else if (state && ['待标注', '＋ 新增状态'].includes(name)) error = '请使用其他状态名称';
            else if (emotion && !selected && n.tags.length >= 100) error = '每天最多勾选 100 种当日状态';
            else if (emotion && !existing && Object.keys(judgmentView.emotionAdditions).length >= 100)
                error = '一次最多新增 100 种当日状态，请先提交';
            else if (kind === 'forms' && !selected && n.forms.length >= 100) error = '每天最多勾选 100 种形式';
            if (error) {
                field('choiceError').textContent = error;
                input.setAttribute('aria-invalid','true');
                input.focus();
                return;
            }
            if (emotion) {
                if (!existing) judgmentView.emotionAdditions[name] = emotionColor(name,true) || color.value;
                if (!selected) n.tags.push(name);
                if (!existing || !selected) {
                    drawEmotions();
                    drawTagLinks();
                    refreshNode();
                }
                dialog.close();
                $('tags').querySelector('input[value="' + CSS.escape(name) + '"]')?.focus();
                return;
            }
            if (!existing) {
                judgmentView.additions[kind].push(name);
            }
            if (apply) {
                apply(name);
                drawForms();
                refreshNode();
                dialog.close();
                return;
            }
            if (state || !selected || !existing) {
                if (state) {
                    dailyReview.setState(theme,name);
                } else {
                    if (!selected) n.forms.push(name);
                    drawForms();
                    dailyReview.formHints();
                }
                refreshNode();
            }
            dialog.close();
            const target = state ? $('themeDetail').querySelector('[data-state-for="' + CSS.escape(theme) + '"]')
                : $('forms').querySelector('input[value="' + CSS.escape(name) + '"]');
            target?.focus({preventScroll:true});
        };
        dialog.showModal();
    }
    return {values, stateOptions, drawForms, drawEmotions, emotionWord, emotions, emotionHeaderTone, open};
})();
