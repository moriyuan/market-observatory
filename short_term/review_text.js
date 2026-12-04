function createReviewText(tools,fields) {
    const names = {red:'红色', green:'绿色', blue:'蓝色', orange:'橙色', purple:'紫色'};
    const doc = () => fields.ownerDocument;
    const colors = {};
    let active, selection;

    function render(record, key, editing = false) {
        const marks = record.formats?.[key];
        if (!marks?.length) return safe(record[key]);
        const letters = Array.from(record[key] || '');
        const slice = (start, end) => safe(letters.slice(start, end).join(''));
        let html = '', position = 0;
        for (const {start,end,color,bold} of marks) {
            if (start < position || end > letters.length || end <= start) continue;
            html += slice(position, start);
            let part = slice(start, end);
            if (Object.hasOwn(names, color)) {
                part = editing ? '<font color="' + colors[color] + '">' + part + '</font>'
                    : '<span style="color:var(--note-' + color + ')">' + part + '</span>';
            }
            html += bold ? '<b>' + part + '</b>' : part;
            position = end;
        }
        return html + slice(position);
    }

    function editor(record, key, title) {
        return '<div class="text-field"><div class="text-label">' + title + '</div>' +
            '<div class="note-editor" data-rich="' + key + '" contenteditable="true" role="textbox" aria-multiline="true" aria-label="' +
            title + '" spellcheck="false">' + render(record, key, true) + '</div></div>';
    }

    // Read text and whitelisted styles only. Browser-created paragraphs and breaks
    // both represent newlines. Count code points so emoji offsets match Python.
    function read(root) {
        let body = '', length = 0;
        const marks = [];
        function append(text, bold, color) {
            if (!text) return;
            const start = length;
            length += Array.from(text).length;
            body += text;
            if (!bold && !color) return;
            const last = marks.at(-1);
            if (last?.end === start && last.bold === bold && last.color === color) last.end = length;
            else marks.push({start, end:length, bold, color});
        }
        function visit(parent, bold, color) {
            let afterBlock = false;
            for (const node of parent.childNodes) {
                const block = /^(DIV|P)$/.test(node.nodeName);
                if (afterBlock || (block && node.previousSibling)) append('\n', bold, color);
                afterBlock = block;
                if (node.nodeType === Node.TEXT_NODE) append(node.data, bold, color);
                else if (node.nodeName === 'BR') {
                    if (node.nextSibling || node.previousSibling) append('\n', bold, color);
                } else if (node.nodeType === Node.ELEMENT_NODE) {
                    const weight = node.style.fontWeight;
                    const isBold = weight ? weight === 'bold' || Number(weight) >= 600
                        : bold || /^(B|STRONG)$/.test(node.nodeName);
                    const ink = node.style.color || node.getAttribute('color');
                    visit(node, isBold, ink ? colorName(ink) : color);
                }
            }
        }
        visit(root, false, '');
        const text = body.trim();
        const offset = Array.from(body.slice(0, body.length - body.trimStart().length)).length;
        const size = Array.from(text).length;
        if (size > 6000) throw new Error(root.getAttribute('aria-label') + '超过 6000 字，请缩短后保存。');
        for (const mark of marks) {
            mark.start = Math.max(0, mark.start - offset);
            mark.end = Math.min(size, mark.end - offset);
        }
        return {text, marks:marks.filter(m => m.end > m.start)};
    }
    function collect(container, keys) {
        const record = {formats:{}};
        for (const key of keys) {
            const {text, marks} = read(container.querySelector('[data-rich="' + key + '"]'));
            record[key] = text;
            if (marks.length) record.formats[key] = marks;
        }
        return record;
    }

    tools.innerHTML = '<button type="button" data-command="bold" title="加粗 (Ctrl+B)">加粗</button>' +
        Object.entries({'':'默认字色', ...names}).map(([key,name]) =>
            '<button type="button" data-color="' + key + '" aria-label="' + name + '" title="' + name +
            '"><span style="background:var(--' + (key ? 'note-' + key : 'text') + ')"></span></button>').join('') +
        '<button type="button" data-command="removeFormat">清除格式</button>';

    function prepare() {
        active = selection = null;
        const style = doc().defaultView.getComputedStyle(tools);
        for (const key of Object.keys(names)) colors[key] = style.getPropertyValue('--note-' + key).trim();
        colors[''] = style.getPropertyValue('--text').trim();
    }
    function colorName(ink) {
        const style = document.createElement('span').style;
        style.color = ink;
        const rgb = style.color;
        return Object.keys(names).find(name => {
            style.color = colors[name];
            return style.color === rgb;
        }) || '';
    }
    function refresh() {
        if (!fields.getClientRects().length || tools.contains(doc().activeElement)) return;
        const field = fields.contains(doc().activeElement) ? doc().activeElement.closest('[data-rich]') : null;
        const range = doc().getSelection();
        active = field?.contains(range.anchorNode) && field.contains(range.focusNode) ? field : null;
        selection = active && range.rangeCount ? range.getRangeAt(0).cloneRange() : null;
        const color = active && colorName(doc().queryCommandValue('foreColor'));
        for (const button of tools.children) {
            button.disabled = !selection;
            if (button.dataset.command === 'removeFormat') continue;
            const pressed = button.dataset.command === 'bold' ? !!active && doc().queryCommandState('bold')
                : color === button.dataset.color;
            button.setAttribute('aria-pressed', String(pressed));
        }
    }
    fields.addEventListener('focusin', refresh);
    document.addEventListener('selectionchange', refresh);
    tools.onmousedown = e => e.preventDefault();
    tools.onclick = e => {
        const button = e.target.closest('button');
        if (!button || !selection || !fields.contains(active) || fields.inert) return;
        if (doc().activeElement !== active) {
            const previous = selection;
            active.focus({preventScroll:true});
            doc().getSelection().removeAllRanges();
            doc().getSelection().addRange(previous);
        }
        // Native editing commands preserve the browser's undo stack.
        doc().execCommand('styleWithCSS', false, false);
        doc().execCommand(button.dataset.command || 'foreColor', false, colors[button.dataset.color]);
        refresh();
    };
    fields.addEventListener('paste', e => {
        if (!e.target.closest('[data-rich]')) return;
        e.preventDefault();
        doc().execCommand('insertText', false, e.clipboardData.getData('text/plain'));
    });
    fields.addEventListener('drop', e => {
        if (e.target.closest('[data-rich]')) e.preventDefault();
    });
    fields.addEventListener('beforeinput', e => {
        if (e.inputType.startsWith('format') && !['formatBold','formatFontColor','formatRemove'].includes(e.inputType))
            e.preventDefault();
    });
    return {prepare, editor, render, collect, refresh};
}
const reviewText = createReviewText($('textTools'),$('journalFields'));
const dailyText = createReviewText($('dailyFormat'),$('judgmentEditor'));
