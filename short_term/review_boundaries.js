const cycleBoundary = (() => {
    const ids = ['ordinaryDay','start','stageDay'];
    const active = a => a.status !== '起点已撤销';
    const ordinal = n => '第' + ('一二三四五六七八九十'[n-1] || n) + '阶段';
    const titles = ['普通日','节点 · 周期起点','小节点 · 阶段起点'];
    function info(cycle,day) {
        if (!cycle || !active(cycle)) return {level:0,title:'普通日'};
        const nodes = cycle.phase_nodes || [];
        const i = nodes.findLastIndex(p => p.start <= day);
        const phase = nodes[i];
        const level = day === cycle.start ? 1 : i > 0 && phase.day === day ? 2 : 0;
        const name = phase?.name || '';
        let title = titles[level];
        if (phase) title += (level === 1 ? '，兼第一阶段起点' : ' · ' + ordinal(i+1)) + (name ? ' · ' + name : '');
        if (level === 2 && phase.start !== day) title += '（分界 ' + phase.start + '）';
        return {level,title,name,index:i+1};
    }
    function current() {
        return info((data.archives || []).find(a => active(a) && a.start <= data.day),data.day);
    }
    function badge(node, compact=false) {
        if (!node.level) return '';
        const main = node.level === 1;
        const text = compact ? (main ? '节点' : '小节点') : titles[node.level];
        return '<b class="boundary-badge '+(main ? 'primary' : 'secondary')+'" title="'+safe(node.title)+
            '" aria-label="'+safe(node.title)+'">'+text+'</b>';
    }
    function edit(draft) {
        const day = draft.day, old = current();
        const parent = (data.archives || []).find(a => active(a) && a.start < day);
        const choice = draft.boundary ||= {level:old.level,name:old.level === 2 ? old.name : ''};
        choice.version = data.boundary_version;
        $('stageName').value = choice.name;
        $('stageDay').disabled = !parent;
        function draw() {
            $(ids[choice.level]).checked = true;
            draft.node.start = choice.level === 1;
            $('stageField').hidden = choice.level !== 2;
            let hint = old.title;
            if (choice.level === 2 && parent) {
                const previous = (parent.phase_nodes || []).filter(p => p.day && p.day < day).length;
                hint = parent.start + ' 周期 · ' + ordinal(Math.max(1,previous)+1) +
                    (old.level === 2 ? '起点' : '从当天开始');
                const initial = parent.phase_nodes?.find(p => p.day === day);
                if (initial && initial.start !== day) hint += ' · 原分界 ' + initial.start;
            } else if (choice.level === 1 && old.level !== 1) hint = '从当天开启新周期，追踪当天涨停股';
            else if (!choice.level && old.level === 2) hint = '撤销阶段起点，合并到上一阶段';
            else if (!choice.level && old.level === 1) hint = '撤销周期起点，保留原档案';
            else if (!choice.level && parent) hint = parent.start + ' 周期 · ' + old.title;
            if (!parent) hint += ' · 此前没有周期起点，无法设为小节点';
            if (choice.level !== old.level) hint += '。提交前可核对变更。';
            $('boundaryHint').textContent = hint;
            $('confirmNode').textContent = choice.level === old.level ? '提交' : '核对变更';
            $('confirmNode').disabled = choice.level === 2 && !parent;
        }
        ids.forEach((id,level) => $(id).onchange = () => {
            draft.boundaryEdited = true;
            choice.level = level;
            draw();
            if (typeof dailyReview !== 'undefined') dailyReview.updateBoundary?.(draft);
            judgmentView.changed();
        });
        $('stageName').oninput = () => {
            draft.boundaryEdited = true;
            choice.name = $('stageName').value;
            judgmentView.changed();
        };
        draw();
    }
    function confirmChanges(doc, lines) {
        return new Promise(resolve => {
            const box = doc.createElement('dialog');
            box.className = 'boundary-preview';
            box.setAttribute('aria-label','核对复盘变更');
            box.innerHTML = '<h2>核对复盘变更</h2><div>' +
                lines.map(s => '<p>'+safe(s)+'</p>').join('') +
                '</div><form method="dialog"><button value="cancel" autofocus>返回编辑</button>' +
                '<button value="apply" class="accent">确认提交</button></form>';
            const win = doc.defaultView;
            const cancel = () => { box.remove(); resolve(false); };
            win.addEventListener('pagehide',cancel,{once:true});
            box.onclose = () => {
                win.removeEventListener('pagehide',cancel);
                box.remove();
                resolve(box.returnValue === 'apply');
            };
            doc.body.append(box);
            box.showModal();
        });
    }
    async function submit(url,body) {
        const result = await api(url,body);
        if (!result.preview) return result;
        const judgment = !!body.boundary;
        if (!(judgment ? judgmentView.visible() : $('journalDialog').open)) throw Error('未提交节点变更');
        const doc = $(judgment ? 'judgmentPanel' : 'journalDialog').ownerDocument;
        if (!await confirmChanges(doc,result.preview)) throw Error('尚未提交，可继续修改');
        return api(url,{...body,confirm_boundary:true});
    }
    return {info,current,badge,edit,submit};
})();
