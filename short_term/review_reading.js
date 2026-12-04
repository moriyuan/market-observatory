// Step around the RGB hue wheel by ~136 degrees to separate neighboring cycles.
// 113 and 300 are coprime. Each subsequent lap varies the pastel range so
// the actual 8-bit colors stay distinct, not just their CSS hue values.
function calendarPastel(index) {
    const step = (215 + 113 * index) % 300;
    const lap = Math.floor(index / 300);
    const low = 180 + (step + lap) % 19;
    const high = 248 + Math.floor(lap / 19) % 8;
    const hue = step / 50;
    const mid = Math.round(low + (high - low) * (1 - Math.abs(hue % 2 - 1)));
    const rgb = [[high,mid,low], [mid,high,low], [low,high,mid],
        [low,mid,high], [mid,low,high], [high,low,mid]][Math.floor(hue)];
    return '#' + rgb.map(channel => channel.toString(16)).join('');
}

// Assign from the full timeline so paging months and appending cycles preserve colors.
function calendarCycleLookup(archives, sessions, today) {
    const trading = new Set(sessions);
    const cycles = (archives || [])
        .filter(a => a.start && a.status !== '起点已撤销' && a.start <= today)
        .sort((a,b) => a.start.localeCompare(b.start))
        .map((a,i) => ({...a,tone:calendarPastel(i)}));
    return day => {
        if (day > today || !trading.has(day)) return null;
        const cycle = cycles.findLast(a => a.start <= day);
        return cycle && (day === cycle.start || day <= cycle.end) ? cycle : null;
    };
}

function judgmentNodeText(tags, node) {
    const labels = Array.isArray(tags) ? tags.filter(tag => typeof tag === 'string' && tag.trim()) : [];
    const marker = node?.level === 1 ? '节点日' : node?.level === 2 ? '小节点' : '';
    return [labels.length ? labels.join(' · ') : '未填写', marker].filter(Boolean).join(' · ');
}

function calendarStatus(tags) {
    const labels = Array.isArray(tags) ? tags.filter(tag => typeof tag === 'string' && tag.trim()) : [];
    return {first: labels[0] || '', remaining: Math.max(0, labels.length - 1)};
}

const judgmentView = (() => {
    const dialog = $('judgmentDialog'), panel = $('judgmentPanel'), choices = $('choiceDialog');
    const drafts = new Map();
    let pip, day, draft, opening = false, submitting = false;
    const visible = () => dialog.open || !!(pip && !pip.closed);
    const published = () => data.note.published_node?.confirmed ? data.note.published_node :
        (note.node.confirmed ? note.node : null);

    function summary() {
        const n = published();
        const boundary = cycleBoundary.current();
        if (!n) return '<p>' + safe(boundary.title) + '</p><p class="empty">当日判断未提交</p>';
        const pair = (title,html) => html ? '<dt>' + title + '</dt><dd>' + html + '</dd>' : '';
        const carriers = n.carriers || [], states = n.theme_states || {};
        const strength = new Map((data.fact.strength || []).map(r => [r.name,r.strength]));
        const items = [...new Set([...carriers,...Object.keys(states)])].map(name =>
            '<span class="reading-theme"><b>' + safe(name) + '</b>' +
            (states[name] ? ' ' + safe(states[name]) : '') +
            (carriers.includes(name) ? '' : ' · 非载体') +
            (strength.has(name) ? ' · 强度 ' + num(strength.get(name)) : '') + '</span>').join('');
        const links = (n.tags || []).filter(t => n.links?.[t]).map(t => safe(t + ' · ' + n.links[t])).join('<br>');
        const nodeText = judgmentNodeText(n.tags, boundary);
        const short = (title,value) => value ? '<div>' + pair(title,safe(value)) + '</div>' : '';
        const fields = pair('题材与状态',items) + pair('节点关联',links) + pair('判断依据',safe(n.assessment));
        const nodeField = '<div>' + pair('周期节点','<span title="' + safe(boundary.title) + '">' + safe(nodeText) + '</span>') + '</div>';
        return '<dl class="judgment-facts">' + nodeField +
            short('赚钱形式',n.forms?.join('、')) + short('龙头与代表标的',n.leaders) + '</dl>' +
            (fields ? '<dl class="judgment-summary">' + fields + '</dl>' : '');
    }
    function render() {
        $('judgmentDraftHint').hidden = !drafts.has(data.day);
        $('judgmentDraftHint').textContent = data.day + ' 有未提交修改';
        if (day !== data.day || opening) return;
        $('judgmentArchiveHint').hidden = Object.keys(data.fact).length > 0;
        $('judgmentTitle').textContent = day + ' · 当日判断';
        $('beginJudgment').hidden = !!draft || readOnly;
        $('judgmentEditor').hidden = !draft;
        $('judgmentDetail').hidden = !!draft;
        if (!draft) {
            const journal = data.note.journal;
            $('judgmentDetail').innerHTML = summary() + (journal?.market || journal?.profit
                ? '<div class="judgment-context">' + reviewJournal.summary({
                    market:journal.market, profit:journal.profit, formats:journal.formats
                },'judgment') + '</div>' : '');
            const saved = drafts.get(day);
            const oldDraft = published() && data.note.node && !note.node.confirmed;
            $('judgmentNotice').textContent = readOnly ? '' :
                saved && saved.boundary?.version !== data.boundary_version ? '周期档案有更新。请核对当前节点，再点编辑恢复输入。' :
                saved && saved.base !== JSON.stringify(note.node) ? '记录有更新。请先核对，再点编辑恢复本页输入。' :
                saved || oldDraft ? '有未提交的修改，点编辑可继续填写。' : '';
        }
    }
    function leaveEditor() {
        if (choices.open) choices.close();
        draft = null;
        $('choiceStatus').textContent = '';
        $('judgmentNotice').textContent = '';
        panel.scrollTop = 0;
    }
    function begin() {
        if (readOnly || draft || day !== data.day || submitting) return;
        draft = drafts.get(day) || {day, node:structuredClone(note.node),
            additions:{states:[],forms:[]}, base:JSON.stringify(note.node)};
        const changedBase = draft.base !== JSON.stringify(note.node);
        draft.base = JSON.stringify(note.node);
        $('judgmentNotice').textContent = changedBase ? '已恢复本页输入，提交后将更新刚才查看的记录。' : '';
        render();
        drawJudgmentEditor();
        if (draft.boundary && draft.boundary.version !== data.boundary_version) {
            if (!draft.boundaryEdited) delete draft.boundary;
            $('judgmentNotice').textContent = '当前记录为「' + cycleBoundary.current().title + '」。请核对层级和名称后再提交。';
        }
        cycleBoundary.edit(draft);
        $('custom').value = draft.custom || '';
    }
    function home() {
        ++session;
        opening = false;
        $('judgmentArchiveHint').hidden = true;
        if (choices.open) choices.close();
        dialog.append(panel);
        document.body.append(choices);
        pip = null;
        leaveEditor();
        day = null;
        resumeFollowing();
    }
    function close() {
        if (pip) {
            const old = pip;
            home();
            old.close();
        } else if (dialog.open) {
            dialog.close();
            home();
        }
    }
    dialog.addEventListener('cancel', e => { e.preventDefault(); close(); });
    $('closeJudgment').onclick = close;

    // A browser can accept requestWindow without exposing the window to the user.
    // Always open in the page. Detach only on an explicit click, keeping the same inputs.
    const popout = $('popoutJudgment');
    let session = 0;
    function attach() {
        if (pip) {
            const win = pip;
            pip = null;
            dialog.append(panel);
            document.body.append(choices);
            win.close();
        }
        popout.hidden = !(window.isSecureContext && window.top === window &&
            window.documentPictureInPicture?.requestWindow);
        popout.textContent = '画中画';
        if (!dialog.open) dialog.showModal();
    }
    popout.onclick = async () => {
        if (pip) { attach(); return; }
        const facility = window.documentPictureInPicture;
        if (facility?.window) {
            $('judgmentNotice').textContent = '已有画中画，可继续在这里编辑。';
            return;
        }
        const current = session;
        popout.disabled = true;
        let win;
        try {
            win = await facility.requestWindow({width:860,height:520});
            if (session !== current || !dialog.open || choices.open) { win.close(); return; }
            const doc = win.document;
            doc.documentElement.lang = 'zh-CN';
            doc.title = $('judgmentTitle').textContent;
            for (const style of document.querySelectorAll('head style,head link[rel="stylesheet"]'))
                doc.head.append(doc.importNode(style,true));
            const sync = () => doc.documentElement.dataset.appearance = document.documentElement.dataset.appearance;
            sync();
            const observer = new MutationObserver(sync);
            observer.observe(document.documentElement,{attributes:true,attributeFilter:['data-appearance']});
            win.addEventListener('pagehide',() => {
                observer.disconnect();
                if (pip === win) home();
            },{once:true});
            if (win.closed) throw new Error('Window closed');
            pip = win;
            doc.body.className = 'judgment-pip';
            doc.body.append(panel,choices);
            dialog.close();
            popout.textContent = '移回页面';
        } catch {
            if (current === session && day) {
                attach();
                $('judgmentNotice').textContent = '画中画未能打开，可继续在这里编辑。';
            }
            win?.close();
        } finally { if (session === current) popout.disabled = false; }
    };
    async function open(target, useCurrent = false) {
        if (submitting) { message('当日判断正在提交，请稍后重试。'); return; }
        const current = ++session;
        opening = true;
        leaveEditor();
        day = target;
        $('judgmentArchiveHint').hidden = true;
        $('judgmentTitle').textContent = day + ' · 当日判断';
        $('beginJudgment').hidden = $('judgmentEditor').hidden = true;
        $('judgmentDetail').hidden = false;
        $('judgmentDetail').textContent = '正在读取…';
        popout.disabled = true;
        attach();
        try {
            if (loading || !useCurrent || data.day !== target) await load(target);
            if (session !== current || day !== target || !visible()) return;
            if (data.day !== target) throw new Error('日期已变化');
            opening = false;
            popout.disabled = false;
            render();
            const retained = drafts.get(day);
            // "Mark cycle start" is an explicit edit action. Calendar and search
            // default to the last submitted judgment, even when a draft exists.
            if ((useCurrent || !published()) && (!retained || retained.base === JSON.stringify(note.node) &&
                retained.boundary?.version === data.boundary_version)) begin();
        } catch (error) {
            if (session !== current || day !== target) return;
            opening = true;
            $('beginJudgment').hidden = $('judgmentEditor').hidden = true;
            $('judgmentDetail').hidden = false;
            $('judgmentDetail').textContent = '读取失败，请关闭后重选日期。' + error.message;
        }
    }
    $('beginJudgment').onclick = begin;
    $('cancelJudgment').onclick = () => {
        drafts.delete(day);
        leaveEditor();
        render();
    };
    function changed() {
        if (!draft) return;
        draft.custom = $('custom').value;
        drafts.set(day,draft);
        $('judgmentDraftHint').hidden = false;
        $('choiceStatus').textContent = '未提交';
    }
    $('custom').oninput = changed;
    $('confirmNode').onclick = async () => {
        if (!draft || submitting || readOnly || loading || day !== data.day) return;
        if ($('custom').value.trim()) {
            $('choiceStatus').textContent = '请先添加或清空输入的题材';
            $('custom').focus();
            return;
        }
        if (draft.base !== JSON.stringify(note.node)) {
            leaveEditor();
            render();
            $('judgmentNotice').textContent = '当日判断有更新，请核对后再点编辑。';
            return;
        }
        const edit = draft;
        const editor = $('judgmentEditor');
        submitting = editor.inert = true;
        $('choiceStatus').textContent = '提交中…';
        try {
            await save('draft',{...edit,node:{...edit.node,confirmed:true,carriers_ready:true}});
            drafts.delete(edit.day);
            if (edit.day === day) leaveEditor();
            if (edit.day === data.day) {
                render();
                if (!loading) await load(data.day,true,followLatest);
            }
        } catch (error) {
            if (draft === edit) {
                $('choiceStatus').textContent = error.status === 409
                    ? '其他窗口已修改。请关闭并重选日期核对最新记录，本页输入仍保留。'
                    : error.message;
            } else message(error.message);
        } finally { submitting = editor.inert = false; }
    };
    return {
        open, render, changed, visible,
        get node() { return draft?.node || note.node; },
        get additions() { return draft?.additions || {states:[],forms:[]}; },
        hasDraft: () => drafts.size > 0,
        switchDay(target) { if (day && day !== target) close(); }
    };
})();
