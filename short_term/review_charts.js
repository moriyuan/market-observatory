const $ = id => document.getElementById(id);
const safe = v => String(v ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
} [c]));
const num = (v, end = '') => v == null ? '—' : Number(v).toLocaleString('zh-CN', {
    maximumFractionDigits: 2
}) + end;
const pct = v => num(v, '%');
/* Match the legacy canvas charts while keeping the daily journal on its selected date. */
const reviewCharts = (() => {
    const palette = {
        ice: '#4a7a9a',
        climax: '#c8842a',
        boards: '#36583e',
        ten: '#b0523c',
        twenty: '#6a6993'
    };
    const dimensions = {
        ice: [
            ['breadth', '下跌广度'],
            ['limit_down', '跌停个数'],
            ['seal_rate', '封板率'],
            ['leaders', '龙头表现'],
            ['drawdown', '大面个数'],
            ['ld_surge', '跌停放大'],
            ['lu_yday', '昨涨停今表现'],
            ['st_yday', '昨连板今表现']
        ],
        climax: [
            ['breadth', '上涨广度'],
            ['limit_up', '涨停个数'],
            ['seal_rate', '封板率'],
            ['leaders', '龙头表现'],
            ['max_boards', '最高板'],
            ['hi3', '高位股群'],
            ['promote', '连板晋级率'],
            ['lu_surge', '涨停放大'],
            ['lu_yday', '昨涨停今表现'],
            ['st_yday', '昨连板今表现']
        ]
    };
    const instances = new Map();
    const cache = new Map();
    let model, selectionId = 0;
    const base = new URL('../', $('chartLibrary').src);
    const isScore = kind => kind === 'scorechart';

    function observations(item) {
        const parts = [];
        if (item.input != null) parts.push(num(item.input));
        if (item.count != null) parts.push(num(item.count) + ' 个样本');
        if (item.base != null) parts.push('基准 ' + num(item.base));
        if (item.lu_amount != null) parts.push(num(item.lu_amount) + ' 亿元');
        if (item.amount_ratio != null) parts.push('近 5 日均值的 ' + num(item.amount_ratio) + ' 倍');
        if (item.abnormal) parts.push('异动高度股 ' + num(item.abnormal) + ' 只');
        if (item.bonus) parts.push('加成 +' + num(item.bonus));
        return parts.join(' · ');
    }

    function scoreDetail(day, score) {
        const source = ({
            kline: '日 K 近似回补',
            pool: '涨跌停池'
        })[score.source] || score.source;
        const head = '<strong>' + safe(day) + '</strong><p>冰点 ' + num(score.ice) + ' / 24　高潮 ' + num(score.climax) + ' / 29</p>';
        return '<div class="curve-readout">' + head + '<small>' + safe([source, score.version].filter(Boolean).join(' · ') || '当日无日分记录') + '</small><div class="dim-pair">' + ['ice', 'climax'].map(k => {
            const subs = new Map((score.subs?.[k] || []).map(s => [s.key, s]));
            return '<div><h4>' + (k === 'ice' ? '冰点维度' : '高潮维度') + '　' + subs.size + '/' + dimensions[k].length + '</h4><dl>' + dimensions[k].map(([id, label]) => {
                const item = subs.get(id);
                return '<div><dt>' + label + '</dt><dd>' + (item ? num(item.score) + ' 分' : '待补') + '</dd>' +
                    (item ? '<small>' + safe(observations(item)) + '</small>' : '') + '</div>';
            }).join('') + '</dl></div>';
        }).join('') + '</div></div>';
    }

    function heightDetail(r) {
        return '<div class="curve-readout"><strong>' + safe(r.day) + '</strong><dl>' + [
            ['最高连板', num(r.boards, ' 板'), [r.leaders?.join('、') || '名单待补',r.board_source].filter(Boolean).join(' · ')],
            ['10 日区间榜首', pct(r.ten?.return_10d), r.ten?.name],
            ['20 日区间榜首', pct(r.twenty?.return_20d), r.twenty?.name]
        ].map(([title, value, name]) => '<div><dt>' + title + '</dt><dd>' + value + '</dd><small>' + safe(name || '名单待补') + '</small></div>').join('') + '</dl></div>';
    }

    function getScore(day) {
        if (day === model.day) return Promise.resolve(model.score);
        if (!cache.has(day)) {
            if (cache.size >= 80) cache.delete(cache.keys().next().value);
            cache.set(day, fetch(new URL('score?day=' + encodeURIComponent(day), base)).then(response => {
                if (!response.ok) throw new Error('分项读取失败');
                return response.json();
            }).catch(err => {
                cache.delete(day);
                throw err;
            }));
        }
        return cache.get(day);
    }

    function scoreLines(rows, key, color) {
        // Alternate paths when the formula or observed dimension count changes.
        let group = 0,
            previous;
        const first = [],
            second = [];
        for (const r of rows) {
            const signature = r.version + '/' + r[key + '_n'];
            if (r[key] != null && previous && signature !== previous) group = 1 - group;
            first.push(group === 0 ? r[key] : null);
            second.push(group === 1 ? r[key] : null);
            previous = r[key] == null ? null : signature;
        }
        const top = key === 'ice';
        return [first, second].filter((values, i) => !i || values.some(v => v != null)).map(values => ({
            name: top ? '冰点分' : '高潮分',
            type: 'line',
            smooth: true,
            symbol: 'circle',
            symbolSize: 5,
            data: values,
            connectNulls: false,
            lineStyle: {
                width: 2,
                color
            },
            itemStyle: {
                color
            },
            label: {
                show: true,
                position: top ? 'top' : 'bottom',
                fontSize: 9,
                color,
                formatter: p => p.value ?? ''
            },
            labelLayout: {
                hideOverlap: true
            },
            areaStyle: {
                color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{
                    offset: 0,
                    color: top ? 'rgba(74,122,154,.18)' : 'rgba(200,132,42,.18)'
                }, {
                    offset: 1,
                    color: 'rgba(255,255,255,0)'
                }])
            }
        }));
    }

    function heightLines(rows) {
        return [
            ['boards', '最高连板', 'top'],
            ['ten', '10 日榜首', 'top'],
            ['twenty', '20 日榜首', 'bottom']
        ].map(([k, name, position]) => ({
            name,
            type: 'line',
            smooth: true,
            symbol: 'circle',
            symbolSize: 6,
            connectNulls: false,
            yAxisIndex: k === 'boards' ? 0 : 1,
            itemStyle: {
                color: palette[k]
            },
            lineStyle: {
                color: palette[k],
                width: 2
            },
            label: {
                show: true,
                position,
                color: palette[k],
                fontSize: 10,
                lineHeight: 13,
                formatter: p => p.data?.labelText || ''
            },
            labelLayout: {
                hideOverlap: true
            },
            data: rows.map(r => {
                if (k === 'boards') return r.boards == null ? null : {
                    value: r.boards,
                    labelText: (r.leaders || []).map(n => n + ' ' + r.boards + '板').join('\n')
                };
                const row = r[k],
                    value = row?.[k === 'ten' ? 'return_10d' : 'return_20d'];
                return value == null ? null : {
                    value,
                    labelText: [row.name, pct(value)].filter(Boolean).join(' ')
                };
            })
        }));
    }

    function option(kind, rows, range, large) {
        const scores = isScore(kind);
        const bounds = range || {
            startValue: Math.max(0, rows.length - Number($('chartRange').value)),
            endValue: Math.max(0, rows.length - 1)
        };
        const axis = {
            type: 'value',
            minInterval: 1,
            axisLabel: {
                color: '#74796e',
                fontSize: 10
            },
            splitLine: {
                lineStyle: {
                    color: '#e6e9df'
                }
            }
        };
        const series = scores ? [...scoreLines(rows, 'ice', palette.ice), ...scoreLines(rows, 'climax', palette.climax)] : heightLines(rows);
        return {
            animation: false,
            backgroundColor: '#fafbf6',
            grid: {
                left: 37,
                right: scores ? 28 : 55,
                top: 47,
                bottom: 49,
                containLabel: false
            },
            legend: {
                top: 4,
                data: scores ? ['冰点分', '高潮分'] : ['最高连板', '10 日榜首', '20 日榜首'],
                textStyle: {
                    fontSize: 11,
                    color: '#485348'
                }
            },
            xAxis: {
                type: 'category',
                data: rows.map(r => r.day),
                boundaryGap: true,
                axisLine: {
                    show: false
                },
                axisTick: {
                    show: false
                },
                axisLabel: {
                    color: '#777e72',
                    fontSize: 10,
                    formatter: s => s.slice(5),
                    hideOverlap: true
                }
            },
            yAxis: scores ? {
                ...axis,
                min: 0
            } : [{
                ...axis,
                min: 0,
                name: '板',
                nameGap: 8
            }, {
                ...axis,
                name: '%',
                nameGap: 8,
                splitLine: {
                    show: false
                },
                scale: true
            }],
            dataZoom: [{
                type: 'inside',
                filterMode: 'none',
                ...bounds
            }, {
                type: 'slider',
                height: 16,
                bottom: 6,
                filterMode: 'none',
                ...bounds,
                borderColor: 'transparent',
                backgroundColor: 'rgba(54,88,62,.05)',
                fillerColor: 'rgba(54,88,62,.12)',
                handleStyle: {
                    color: '#36583e'
                },
                moveHandleStyle: {
                    color: '#36583e'
                },
                dataBackground: {
                    lineStyle: {
                        color: '#c9cdc2'
                    },
                    areaStyle: {
                        color: 'rgba(54,88,62,.08)'
                    }
                },
                textStyle: {
                    fontSize: 9,
                    color: '#757b70'
                }
            }],
            tooltip: {
                trigger: 'axis',
                triggerOn: 'mousemove|click',
                confine: true,
                appendToBody: false,
                enterable: large,
                hideDelay: 150,
                className: 'curve-tip',
                formatter: (ps, ticket, callback) => {
                    const row = rows[ps[0]?.dataIndex];
                    if (!row) return '';
                    if (!scores) return heightDetail(row);
                    if (row.day === model.day) return scoreDetail(row.day, model.score);
                    getScore(row.day).then(s => callback(ticket, scoreDetail(row.day, s))).catch(() => callback(ticket, safe(row.day) + ' · 暂时无法读取分项'));
                    return safe(row.day) + ' · 正在读取分项';
                }
            },
            series
        };
    }

    function selectPoint(kind, row) {
        const ticket = ++selectionId;
        const review = new URL('../review', base);
        review.searchParams.set('day', row.day);
        $('visitPoint').href = review;
        const address = new URL(location.href);
        address.searchParams.set('point', row.day);
        history.replaceState(null, '', address);
        if (!isScore(kind)) {
            $('pointDetails').innerHTML = heightDetail(row);
            return;
        }
        $('pointDetails').textContent = row.day + ' · 正在读取分项';
        getScore(row.day).then(score => {
            if (ticket === selectionId) $('pointDetails').innerHTML = scoreDetail(row.day, score);
        }).catch(() => {
            if (ticket === selectionId) $('pointDetails').textContent = '分项暂不可用';
        });
    }

    function makeChart(host, kind, range) {
        const rows = model.series;
        const element = $(host);
        let chart = instances.get(host);
        if (!chart) {
            chart = echarts.init(element, undefined, {
                renderer: 'canvas'
            });
            instances.set(host, chart);
            const observer = new ResizeObserver(() => {
                if (!chart.isDisposed() && element.clientWidth) chart.resize();
            });
            observer.observe(element);
            if (host !== 'largeCurve') chart.group = 'review-curves';
        }
        chart.setOption(option(kind, rows, range, host === 'largeCurve'), {
            notMerge: true
        });
        if (host === 'largeCurve') {
            const zr = chart.getZr();
            if (chart._reviewClick) zr.off('click', chart._reviewClick);
            chart._reviewClick = e => {
                const row = rowAt(chart, rows, e.offsetX, e.offsetY);
                if (row) selectPoint(kind, row);
            };
            zr.on('click', chart._reviewClick);
        }
        return chart;
    }

    function rowAt(chart, rows, x, y) {
        if (!chart.containPixel({gridIndex: 0}, [x, y])) return null;
        const index = Math.round(chart.convertFromPixel({xAxisIndex: 0}, x));
        return rows[index];
    }

    function pageAddress(kind, row) {
        const url = new URL('chart', base);
        url.searchParams.set('kind', isScore(kind) ? 'emotion' : 'height');
        if (model?.day) url.searchParams.set('day', model.day);
        if (row) url.searchParams.set('point', row.day);
        const zoom = instances.get(kind)?.getOption().dataZoom[0];
        if (zoom && model?.series.length) {
            const from = model.series[zoom.startValue], to = model.series[zoom.endValue];
            if (from && to) {
                url.searchParams.set('from', from.day);
                url.searchParams.set('to', to.day);
            }
        }
        return url;
    }

    // Leave the browser in charge of activating the links, including on touch and
    // keyboard. The canvas event system is only used to resolve the trading date.
    function bindLinks(kind) {
        const chart = instances.get(kind);
        const plot = $(kind).closest('a');
        const separate = document.querySelector('[data-enlarge="' + kind + '"]');
        let pointerStart;
        function updateLinks() {
            const url = pageAddress(kind);
            plot.href = url;
            separate.href = url;
        }
        updateLinks();
        if (plot.dataset.bound) return;
        plot.dataset.bound = 'true';
        chart.on('datazoom', updateLinks);
        plot.addEventListener('dragstart', e => e.preventDefault());
        plot.addEventListener('pointerdown', e => { pointerStart = [e.clientX, e.clientY]; });
        plot.addEventListener('pointercancel', () => { pointerStart = null; });
        plot.addEventListener('click', e => {
            if (!e.detail) { updateLinks(); return; }
            const rect = $(kind).getBoundingClientRect();
            const x = e.clientX - rect.left, y = e.clientY - rect.top;
            const dragged = pointerStart && Math.hypot(e.clientX - pointerStart[0], e.clientY - pointerStart[1]) > 6;
            pointerStart = null;
            if (dragged || y < 35 || y >= rect.height - 28) {
                e.preventDefault(); // Legend, slider and drag remain chart controls.
                return;
            }
            plot.href = pageAddress(kind, rowAt(chart, model.series, x, y));
        }, true);
    }

    function draw(data) {
        if (model?.day !== data.day) cache.clear();
        model = data;
        for (const kind of ['scorechart', 'heightchart']) {
            if (typeof echarts === 'undefined') {
                $(kind).textContent = '图表组件加载失败，请刷新页面';
                continue;
            }
            makeChart(kind, kind);
            bindLinks(kind);
        }
        if (typeof echarts !== 'undefined') echarts.connect('review-curves');
    }

    function drawPage(data, kind) {
        model = data;
        if (typeof echarts === 'undefined' || !data.series.length) {
            $('largeCurve').textContent = data.series.length ? '图表组件加载失败，请刷新页面' : '暂无该区间的收盘归档';
            return;
        }
        const q = new URLSearchParams(location.search);
        const days = data.series.map(r => r.day);
        const start = days.indexOf(q.get('from')), end = days.indexOf(q.get('to'));
        const range = start >= 0 && end >= start ? {startValue:start, endValue:end} : null;
        const chart = makeChart('largeCurve', kind, range);
        const point = data.series.find(r => r.day === q.get('point')) || data.series.at(-1);
        selectPoint(kind, point);
        chart.on('datazoom', () => {
            const zoom = chart.getOption().dataZoom[0];
            const url = new URL(location.href);
            url.searchParams.set('from', days[zoom.startValue]);
            url.searchParams.set('to', days[zoom.endValue]);
            history.replaceState(null, '', url);
        });
        $('chartRange').onchange = () => chart.dispatchAction({
            type:'dataZoom',startValue:Math.max(0, days.length - Number($('chartRange').value)), endValue:days.length-1
        });
    }

    return {draw, drawPage, scoreDetail};
})();
