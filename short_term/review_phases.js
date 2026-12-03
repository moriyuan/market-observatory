const cyclePhases = (() => {
    const ordinal = i => '第' + ('一二三四五六七八九十'[i] || i + 1) + '阶段';
    const label = (phase,i) => ordinal(i) + (phase.name ? ' · ' + phase.name : '');
    const tone = i => String(i % 6);
    function previousDate(day) {
        const date = new Date(day + 'T00:00:00Z');
        date.setUTCDate(date.getUTCDate() - 1);
        return date.toISOString().slice(0,10);
    }
    function ranges(archive) {
        const end = archive.end ?? archive.phase_end;
        const rows = (archive.phases || []).filter(p => end && p.start <= end);
        return rows.map((p,i) => ({
            ...p, end:rows[i+1] ? previousDate(rows[i+1].start) : end
        }));
    }
    function legend(archive, interactive = false) {
        const rows = ranges(archive);
        if (!rows.length) return '<span class="awaiting-note">' +
            (archive.phases?.length ? '周期起点已撤销' : '未划分') + '</span>';
        const sameYear = rows[0].start.slice(0,4) === rows.at(-1).end.slice(0,4);
        const date = d => (sameYear ? d.slice(5) : d).replaceAll('-','/');
        return '<span class="phase-legend">' + rows.map((p,i) => {
            const attrs = ' class="phase-line" data-phase-tone="' + tone(i) + '"';
            const badge = i ? '<b class="boundary-badge secondary">小节点</b>' :
                '<b class="boundary-badge primary">节点</b>';
            const name = (interactive ? badge + ' ' : '') + safe(label(p,i));
            const dates = date(p.start) + (p.start === p.end ? '' : ' – ' + date(p.end));
            const text = '<span class="phase-name">' + name + '</span><span class="phase-dates">' + dates + '</span>';
            if (!interactive) return '<span' + attrs + '>' + text + '</span>';
            const days = archive.days.filter(d => d.day >= p.start && d.day <= p.end);
            const weight = archive.days.length ? days.length / archive.days.length : 1 / rows.length;
            const target = archive.phase_nodes?.[i]?.day;
            const found = days.some(d => d.day === target);
            const hint = !target ? '起点交易日待核验' : !found ? date(target)+' 日卡待补' :
                target !== p.start ? '首个交易日 '+date(target) : '';
            const action = found ? ' data-target-day="' + safe(target) + '" title="' +
                (i ? '小节点 · 阶段起点' : '节点 · 周期起点') + ' · 定位到 ' + safe(target) + '"' : ' disabled="" title="' + hint + '"';
            return '<button type="button"' + attrs + action + ' style="--weight:' + weight + '">' + text +
                (hint ? '<small>'+hint+'</small>' : '') + '</button>';
        }).join('') + '</span>';
    }
    function paint(lane, archive) {
        const rows = ranges(archive);
        let i = 0;
        for (const card of lane.children) {
            const anchor = card.querySelector('[data-cycle-day]');
            const day = anchor.dataset.cycleDay;
            card.querySelector('.boundary-badge')?.remove();
            anchor.insertAdjacentHTML('afterend',cycleBoundary.badge(cycleBoundary.info(archive,day)));
            let marker = card.querySelector('.phase-name');
            while (rows[i] && day > rows[i].end) i++;
            if (!rows[i] || day < rows[i].start) {
                marker?.remove();
                delete card.dataset.phaseTone;
                continue;
            }
            card.dataset.phaseTone = tone(i);
            if (!marker) {
                marker = document.createElement('span');
                marker.className = 'phase-name';
                (card.querySelector('.boundary-badge') || anchor).after(marker);
            }
            marker.textContent = label(rows[i],i);
        }
    }

    function edit(root, archive) {
        const {start,end} = archive;
        const sessions = data.sessions.filter(d => d >= start && d <= end);
        let hidden = (archive.phases || []).filter(p => p.start > end);
        let rows = ranges(archive).map(p => ({start:p.start, name:p.name}));
        const controls = () => Array.from(root.querySelectorAll('.phase-edit-row'));
        function update() {
            const list = controls();
            rows = list.map(row => ({
                start:row.querySelector('input[type=date]').value,
                name:row.querySelector('input[type=text]').value.trim()
            }));
            list.forEach((row,i) => {
                const next = rows[i+1];
                const valid = next && next.start.length === 10 && next.start > rows[i].start && next.start <= end;
                const last = next ? (valid ? previousDate(next.start) : '') : end;
                row.querySelector('output').textContent = last ? '至 ' + last : '请核对分界';
            });
        }
        function draw() {
            root.innerHTML = '<p class="phase-hint">周期起点标为节点。第二阶段起，每个阶段的首个交易日标为小节点。' +
                (archive.status === '进行中' ? '最后一段随周期延长。' : '') + '</p>' +
                rows.map((p,i) =>
                    '<div class="phase-edit-row" data-phase-tone="' + tone(i) + '">' +
                    '<b class="phase-name">' + ordinal(i) + '</b>' +
                    '<input type="text" maxlength="40" aria-label="' + ordinal(i) + '名称" placeholder="阶段名称（选填）" value="' + safe(p.name) + '">' +
                    '<input type="date" required aria-label="' + ordinal(i) + '起始日" min="' + start + '" max="' + end +
                    '" value="' + p.start + '"' + (i ? '' : ' readonly') + '><output></output>' +
                    (i ? '<button type="button" data-merge-phase="' + i + '">并入上段</button>' : '') + '</div>'
                ).join('') +
                (hidden.length ? '<p class="phase-hint">后续 ' + hidden.length + ' 段暂在周期外，周期恢复后显示。清除划分将一并移除。</p>' : '') +
                '<div class="phase-actions"><button type="button" data-add-phase' +
                (rows.length >= sessions.length ? ' disabled' : '') + '>' +
                (rows.length ? '＋ 添加阶段' : '开始划分') + '</button>' +
                (rows.length ? '<button type="button" data-clear-phases>清除划分</button>' : '') + '</div>';
            update();
        }
        root.oninput = update;
        root.onclick = e => {
            const button = e.target.closest('button');
            if (!button) return;
            update();
            let added = -1;
            if (button.hasAttribute('data-clear-phases')) {
                rows = [];
                hidden = [];
            } else if (button.hasAttribute('data-merge-phase')) {
                rows.splice(Number(button.dataset.mergePhase),1);
            } else if (!rows.length) {
                rows.push({start, name:''});
                added = 0;
            } else {
                // Split the latest interval with at least two trading days.
                for (let i = rows.length - 1; i >= 0; i--) {
                    const first = sessions.findIndex(day => day >= rows[i].start);
                    const split = sessions[first + 1];
                    if (first < 0 || !split || (rows[i+1] && split >= rows[i+1].start)) continue;
                    added = i + 1;
                    rows.splice(added,0,{start:split, name:''});
                    break;
                }
            }
            draw();
            root.dispatchEvent(new Event('input',{bubbles:true}));
            if (added >= 0) controls()[added].querySelector(added ? 'input[type=date]' : 'input[type=text]').focus();
            else root.querySelector('[data-add-phase]').focus();
        };
        draw();
        return () => {
            update();
            return rows.concat(hidden);
        };
    }
    return {legend, paint, edit};
})();
