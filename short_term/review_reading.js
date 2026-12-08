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

    const submitted = () => !!(published() || Object.keys(data.note.journal || {}).length);
    const base = () => JSON.stringify([note.node,data.note.journal]);
    function summary(scope) {
        const n = published() || {}, boundary = cycleBoundary.current();
        if (!submitted()) return '<p class="empty">尚未提交当日复盘，点编辑开始填写。</p>' +
            (data.focus_context?.cycle_lines?.length ? reviewJournal.summary({},scope+'-'+data.day,{}, {cycleLines:data.focus_context.cycle_lines}) : '');
        const marker = boundary.level === 1 ? ' · 节点日' : boundary.level === 2 ? ' · 小节点' : '';
        const status = '<div class="daily-mood" title="'+safe(boundary.title)+'"><small>周期节点</small> <span>'+
            judgmentChoices.emotions(n.tags,'未填写') + marker + '</span></div>';
        const reference = (data.themes || []).map(t =>
            '<span><b>'+safe(t.name)+'</b>　'+num(t.count)+' / '+num(t.previous)+' 只</span>').join('');
        return status + reviewJournal.summary(data.note.journal || {},scope+'-'+data.day,n,
            {cycleName:data.focus_context?.mainline,cycleStart:data.focus_context?.start,
                day:data.day,inheritedFocus:data.focus_context,cycleLines:data.focus_context?.cycle_lines}) +
            (reference ? '<details class="daily-more"><summary>行情参考</summary><div class="daily-watch"><small>主线涨停 / 昨日</small>'+
                reference+'</div></details>' : '');
    }
    function renderEntry() {
        const button = $('openDaily');
        const retained = drafts.has(data.day);
        button.hidden = !data.day || readOnly && !submitted();
        button.textContent = submitted() ? '查看复盘' : '写复盘';
        button.setAttribute('data-draft', String(retained));
        button.title = data.day + ' · ' + button.textContent + (retained ? ' · 有未提交草稿' : '');
        button.setAttribute('aria-label', button.title);
    }
    function render() {
        renderEntry();
        $('judgmentDraftHint').hidden = !drafts.has(data.day);
        $('judgmentDraftHint').textContent = data.day + ' 有未提交修改';
        if (day !== data.day || opening) return;
        $('judgmentArchiveHint').hidden = Object.keys(data.fact).length > 0;
        $('judgmentTitle').textContent = day + ' · 当日复盘';
        $('beginJudgment').hidden = !!draft || readOnly;
        $('dailyHistory').hidden = !submitted();
        $('judgmentEditor').hidden = !draft;
        $('judgmentDetail').hidden = !!draft;
        if (!draft) {
            $('judgmentDetail').innerHTML = summary('judgment');
            const saved = drafts.get(day);
            const oldDraft = published() && data.note.node && !note.node.confirmed;
            $('judgmentNotice').textContent = readOnly ? '' :
                saved && saved.boundary?.version !== data.boundary_version ? '周期档案有更新。请核对当前节点，再点编辑恢复输入。' :
                saved && saved.base !== base() ? '记录有更新。请先核对，再点编辑恢复本页输入。' :
                saved || oldDraft ? '有未提交的修改，点编辑可继续填写。' : '';
        }
    }
    function leaveEditor() {
        if (choices.open) choices.close();
        dailyReview.leave();
        draft = null;
        $('choiceStatus').textContent = '';
        $('judgmentNotice').textContent = '';
        panel.scrollTop = 0;
    }
    function begin() {
        if (readOnly || draft || day !== data.day || submitting) return;
        draft = drafts.get(day) || {day, node:structuredClone(note.node),
            additions:{states:[],forms:[]}, emotionAdditions:Object.create(null), base:base()};
        draft.node.links = Object.assign(Object.create(null),draft.node.links);
        const changedBase = draft.base !== base();
        draft.base = base();
        $('judgmentNotice').textContent = changedBase ? '已恢复本页输入，提交后将更新刚才查看的记录。' : '';
        if (!changedBase && data.note.node && !note.node.confirmed &&
            (published() || note.node.assessment || note.node.leaders || note.node.carriers?.length ||
                note.node.forms?.length || note.node.tags?.length || Object.keys(note.node.theme_states || {}).length))
            $('judgmentNotice').textContent = '节点部分含原有草稿，请核对后再提交。';
        render();
        dailyReview.begin(draft);
        drawJudgmentEditor();
        if (draft.boundary && draft.boundary.version !== data.boundary_version) {
            if (!draft.boundaryEdited) delete draft.boundary;
            $('judgmentNotice').textContent = '当前记录为「' + cycleBoundary.current().title + '」。请核对层级和名称后再提交。';
        }
        cycleBoundary.edit(draft);
        const nextButton = $('saveNextReview'), next = nextReviewDay();
        nextButton.hidden = !next;
        nextButton.textContent = next ? '保存并填写 '+next.slice(5).replace('-','/')+' →' : '';
        if (draft.ui?.original?.version !== data.focus_context?.version)
            $('judgmentNotice').textContent = '周期或名单已更新。请先复制要保留的草稿，再点取消并重新编辑，以载入新名单。';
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
            doc.addEventListener('selectionchange', dailyText.refresh);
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
    async function open(target, useCurrent = false, edit = useCurrent) {
        if (submitting) { message('当日复盘正在提交，请稍后重试。'); return; }
        const current = ++session;
        opening = true;
        leaveEditor();
        day = target;
        $('dailyHistory').hidden = true;
        $('judgmentArchiveHint').hidden = true;
        $('judgmentTitle').textContent = day + ' · 当日复盘';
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
            if ((edit || !submitted()) && (!retained || retained.base === base() &&
                retained.boundary?.version === data.boundary_version)) begin();
        } catch (error) {
            if (session !== current || day !== target) return;
            opening = true;
            $('beginJudgment').hidden = $('judgmentEditor').hidden = true;
            $('judgmentDetail').hidden = false;
            $('judgmentDetail').textContent = '读取失败，请关闭后重选日期。' + marketLabel(error.message);
        }
    }
    // Reuse the visible date without reloading or changing follow-latest mode.
    $('openDaily').onclick = () => data?.day && !loading && open(data.day, true, false);
    $('beginJudgment').onclick = begin;
    $('cancelJudgment').onclick = () => {
        drafts.delete(day);
        leaveEditor();
        render();
    };
    function changed() {
        if (!draft) return;
        drafts.set(day,draft);
        renderEntry();
        $('judgmentDraftHint').hidden = false;
        $('choiceStatus').textContent = '未提交';
    }
    function nextReviewDay() {
        const next = data.next;
        const today = new Date().toLocaleDateString('sv-SE',{timeZone:'Asia/Shanghai'});
        return next && next <= today && data.focus_context?.start && next <= data.focus_context.end ? next : null;
    }
    $('confirmNode').onclick = () => submitAndContinue(false);
    $('saveNextReview').onclick = () => submitAndContinue(true);
    async function submitAndContinue(advance) {
        if (!draft || submitting || readOnly || loading || day !== data.day) return;
        if (draft.ui?.original?.version !== data.focus_context?.version) {
            $('choiceStatus').textContent = $('judgmentNotice').textContent;
            return;
        }
        if (draft.base !== base()) {
            leaveEditor();
            render();
            $('judgmentNotice').textContent = '当日复盘有更新，请核对后再点编辑。';
            return;
        }
        const edit = draft, pane = edit.ui.tab;
        let next;
        const editor = $('judgmentEditor');
        submitting = editor.inert = true;
        $('choiceStatus').textContent = '提交中…';
        try {
            const node = {...edit.node,confirmed:true,carriers_ready:true};
            const journal = await dailyReview.collect(node);
            await submitDaily(edit,node,journal,dailyReview.promotionCodes());
            drafts.delete(edit.day);
            if (edit.day === day) leaveEditor();
            if (edit.day === data.day) {
                render();
                if (!loading) await load(data.day,true,followLatest);
                if (advance) next = nextReviewDay();
            }
        } catch (error) {
            if (draft === edit) {
                $('choiceStatus').textContent = error.status === 409
                    ? '其他窗口已修改。请关闭并重选日期核对最新记录，本页输入仍保留。'
                    : marketLabel(error.message);
            } else message(error.message);
        } finally { submitting = editor.inert = false; }
        if (next && day===edit.day) {
            await open(next,false,true);
            if (draft?.day===next) dailyReview.selectPane(pane);
        }
    }
    return {
        open, render, changed, visible, summary, submitted,
        get node() { return draft?.node || note.node; },
        get additions() { return draft?.additions || {states:[],forms:[]}; },
        get emotionAdditions() { return draft?.emotionAdditions || {}; },
        hasDraft: () => drafts.size > 0,
        switchDay(target) { if (day && day !== target) close(); }
    };
})();
