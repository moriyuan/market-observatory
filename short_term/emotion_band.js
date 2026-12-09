const officialBandStyles = __STYLE_NAMES__;
const bandColumns = new WeakMap();

function highlightStyleDay(table, day) {
    const columns = bandColumns.get(table);
    if (!columns) return;
    const index = columns.byDay.get(day);
    if (index === columns.active) return;
    for (const row of table.rows) {
        row.cells[columns.active]?.classList.remove('band-hover');
        row.cells[index]?.classList.add('band-hover');
    }
    columns.active = index;
    if (columns.reading) {
        columns.reading.textContent = index === undefined ? columns.defaultText : table.rows[table.rows.length - 1].cells[index].title;
    }
}

function lampState([ice, hot] = [null, null]) {
    if (ice === 2) return '重冰';
    if (hot === 2) return '重潮';
    if (ice === 1) return '偏冰';
    if (hot === 1) return '偏潮';
    return ice === null || hot === null ? '缺' : '平';
}

// Coordinates are supplied by the active chart, so the markers follow its axes and zoom.
function markBandScores(plot, day, x, top, bottom, scores = []) {
    let marker = plot.querySelector('.band-score-marker');
    if (!day) { marker?.remove(); return; }
    const doc = plot.ownerDocument;
    if (!marker) {
        marker = doc.createElement('div');
        marker.className = 'band-score-marker';
        marker.append(doc.createElement('span'),doc.createElement('i'),doc.createElement('i'));
        plot.append(marker);
    }
    marker.dataset.day = day;
    marker.style.left = x + 'px';
    marker.style.top = top + 'px';
    marker.style.height = (bottom - top) + 'px';
    const label = marker.firstChild;
    label.textContent = day + '　' + scores.map(s => s.label + ' ' + s.value).join(' · ');
    const labelWidth = label.offsetWidth;
    const left = x + 5 + labelWidth <= plot.clientWidth ? x + 5 : x - 5 - labelWidth;
    label.style.left = (Math.max(0,Math.min(left,plot.clientWidth-labelWidth)) - x) + 'px';
    scores.forEach((s,i) => {
        const dot = marker.children[i+1];
        dot.hidden = !Number.isFinite(s.y);
        dot.style.top = (s.y - top) + 'px';
        dot.style.color = s.color;
    });
}

function renderStyleBand(table, styles, rows, onSelect, selectedDay = rows.at(-1)?.day, onInspect) {
    const doc = table.ownerDocument;
    const scroller = table.parentElement;
    const lastDay = rows.at(-1)?.day || '';
    const focus = table.contains(doc.activeElement) ? doc.activeElement.dataset : null;
    bandColumns.get(table)?.endInspection?.();
    table.replaceChildren();
    bandColumns.delete(table);
    table.style.setProperty('--band-days', rows.length);
    if (!rows.length) {
        delete table.dataset.lastDay;
        return;
    }
    function header(row, text, scope) {
        const cell = doc.createElement('th');
        cell.scope = scope;
        cell.textContent = text;
        row.append(cell);
        return cell;
    }
    const heading = table.createTHead().insertRow();
    header(heading, '交易日', 'col');
    rows.forEach(row => {
        const th = header(heading, row.day.slice(5), 'col');
        if (row.day === selectedDay) th.setAttribute('aria-current', 'date');
    });
    const body = table.createTBody();
    styles.forEach((name, index) => {
        const line = body.insertRow();
        header(line, name, 'row');
        rows.forEach((row, dayIndex) => {
            const button = doc.createElement('button');
            const state = lampState(row.lamps?.[index] ?? undefined);
            button.type = 'button';
            button.dataset.day = row.day;
            button.dataset.style = name;
            button.dataset.state = state;
            button.dataset.short = state.slice(-1);
            button.textContent = state;
            button.title = [row.day, name + ' · ' + state, ...(row.tags || [])].join('　');
            button.setAttribute('aria-label', button.title);
            button.onclick = () => onSelect(dayIndex);
            line.insertCell().append(button);
        });
    });
    const labels = body.insertRow();
    labels.className = 'band-tags';
    header(labels, '当日情绪标签', 'row');
    rows.forEach(row => {
        const cell = labels.insertCell();
        cell.dataset.day = row.day;
        cell.title = row.day + '　' + (row.tags?.join(' · ') || (row.lamps ? '当日无已触发标签' : '当日尚无风格评分'));
        if (row.tags?.length) {
            for (const tag of row.tags) {
                const label = doc.createElement('span');
                label.textContent = tag;
                cell.append(label);
            }
        } else {
            cell.textContent = row.lamps ? '—' : '缺';
        }
    });
    if (!scroller.classList.contains('axis-band') && table.dataset.lastDay !== lastDay) scroller.scrollLeft = scroller.scrollWidth;
    table.dataset.lastDay = lastDay;
    const columns = {byDay: new Map(rows.map((row, i) => [row.day, i + 1]))};
    bandColumns.set(table, columns);
    if (onInspect) {
        let inspected;
        const inspect = target => {
            const cell = target?.closest?.('td,th');
            const row = cell && table.contains(cell) ? rows[cell.cellIndex-1] : undefined;
            if (inspected === row) return;
            inspected = row;
            highlightStyleDay(table,row?.day);
            onInspect(row);
        };
        columns.endInspection = () => inspect(null);
        table.onpointerover = event => inspect(event.target);
        table.onpointerleave = table.onpointercancel = columns.endInspection;
        table.onfocusin = event => inspect(event.target);
        table.onfocusout = event => inspect(event.relatedTarget);
    }
    if (scroller.classList.contains('axis-band')) {
        let reading = scroller.querySelector('.band-reading');
        if (!reading) {
            reading = doc.createElement('p');
            reading.className = 'band-reading';
            scroller.append(reading);
            const inspect = event => {
                const target = event.target.closest('[title]');
                if (target && table.contains(target)) reading.textContent = target.title;
            };
            scroller.addEventListener('pointerover', inspect);
            scroller.addEventListener('focusin', inspect);
        }
        const selected = rows.find(row => row.day === selectedDay) || rows.at(-1);
        reading.textContent = selected.day + '　' + (selected.tags?.join(' · ') ||
            (selected.lamps ? '当日无已触发标签' : '当日尚无风格评分'));
        columns.reading = reading;
        columns.defaultText = reading.textContent;
    }
    if (focus) {
        const cell = [...table.querySelectorAll('button')].find(b =>
            b.dataset.day === focus.day && b.dataset.style === focus.style);
        cell?.focus({preventScroll:true});
    }
}
