// Keep the selected interval separate from the dashboard's node-to-observation values.
const poolRange = (() => {
    let selection;
    const button = $('rangeCustom');
    function updateLimits() {
        const earliest = data.rangeDays[0], latest = data.rangeDays.at(-1), node = data.nodeDays[0];
        for (const id of ['rangeBegin','rangeEnd']) {
            $(id).min = earliest || '';
            $(id).max = latest || data.day;
        }
        $('rangeBounds').textContent = earliest ? '已归档交易日 ' + earliest + ' 至 ' + latest : '暂无已归档交易日';
        $('rangePoolDay').textContent = (earliest < node ? '起止日均可早于节点' : '节点前暂无归档') +
            '，名单固定为 ' + node + ' 的涨停股。';
    }
    function close(restoreFocus = false) {
        $('rangeEditor').hidden = true;
        $('rangeError').textContent = '';
        button.setAttribute('aria-expanded','false');
        if (restoreFocus) button.focus();
    }
    function render() {
        const node = data.nodeDays[0];
        const context = [key, node, data.day].join('/');
        if (selection?.context !== context) {
            close();
            selection = {context, mode:'Node', begin:node, end:data.day};
        }
        $('rangeControls').hidden = !node || !data.members.length || !poolClosed() || readOnly;
        $('rangeDates').textContent = selection.begin + ' → ' + selection.end;
        const hints = [];
        if (selection.begin < node) {
            hints.push((selection.end < node ? '节点前回看' : '跨节点回看') + ' · 名单取自 ' + node);
        }
        if (selection.end > data.day) hints.push('仅区间涨幅延伸至 ' + selection.end + '，其余涨幅截至 ' + data.day);
        $('rangePrior').hidden = !hints.length;
        $('rangePrior').textContent = hints.join('；');
        if (!$('rangeEditor').hidden) updateLimits();
        return selection;
    }
    function select(begin, end) {
        close(true);
        const mode = begin === data.nodeDays[0] && end === data.day ? 'Node' : 'Custom';
        selection = {context:selection.context, mode, begin, end, queued:true};
        if (refillActive) drawPool();
        else refillPool(true);
        const box = $('nodePool').querySelector('.tablebox');
        const header = box?.querySelector('[data-sort-field="return_node"]')?.closest('th');
        if (header && box.scrollWidth > box.clientWidth) {
            const rect = header.getBoundingClientRect(), left = box.getBoundingClientRect().left;
            const pinned = box.querySelector('th').offsetWidth;
            if (rect.left < left + pinned || rect.right > left + box.clientWidth) {
                box.scrollLeft += rect.left - left - (box.clientWidth + pinned - rect.width)/2;
            }
        }
    }
    button.onclick = () => {
        if (!$('rangeEditor').hidden) return close();
        button.setAttribute('aria-expanded','true');
        updateLimits();
        $('rangeBegin').value = selection.begin;
        $('rangeEnd').value = selection.end;
        $('rangeEditor').hidden = false;
        $('rangeBegin').focus();
    };
    $('rangeCancel').onclick = () => close(true);
    $('rangeEditor').onkeydown = event => {
        if (event.key === 'Escape') { event.preventDefault(); close(true); }
    };
    $('rangeEditor').oninput = () => { $('rangeError').textContent = ''; };
    $('rangeEditor').onsubmit = event => {
        event.preventDefault();
        const begin = $('rangeBegin').value, end = $('rangeEnd').value;
        const missing = [begin,end].find(d => !data.rangeDays.includes(d));
        const error = !begin || !end ? '请填写开始日和结束日' :
            begin > end ? '开始日不能晚于结束日' :
            missing ? missing + ' 无收盘归档，请选择已归档的交易日' : '';
        if (error) { $('rangeError').textContent = error; return; }
        select(begin,end);
    };
    return {render, get current() { return selection; }};
})();
