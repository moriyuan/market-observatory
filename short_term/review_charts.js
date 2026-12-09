const $ = id => document.getElementById(id) || window.documentPictureInPicture?.window?.document.getElementById(id);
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
// Both chart windows and the workspace compare the cheap persistent public version.
// A wake-up never starts an upstream collection or writes to a private workspace.
function watchReviewPublication(state, update, status) {
    const root = new URL('../',$('chartLibrary').src);
    const timeout=12000;
    let active, pending=false, retry, delay=2000;
    const pipVisible=()=> {
        const pip=window.documentPictureInPicture?.window;
        return pip && !pip.closed && pip.document.visibilityState==='visible';
    };
    function invalidate() {
        const old=active;
        active=null;
        pending=false;
        clearTimeout(retry);
        old?.controller.abort();
    }
    function suspend() {
        if (!pipVisible()) invalidate();
    }
    async function check(reason) {
        if (document.hidden && !pipVisible()) return;
        if (navigator.onLine===false) { status('网络已断开，保留上次归档'); return; }
        if (active) {
            const resumed=['resume','pageshow','clockjump'].includes(reason);
            if ((resumed && !pipVisible()) || Date.now()-active.started>=timeout) invalidate();
            else { pending=true; return; }
        }
        const wanted=state();
        if (!wanted) return;
        clearTimeout(retry);
        const controller=new AbortController();
        const job={controller,started:Date.now()};
        active=job;
        const deadline=setTimeout(()=>controller.abort(),timeout);
        try {
            const url=new URL('version',root);
            if(wanted.pin) url.searchParams.set('day',wanted.pin);
            const response=await fetch(url,{cache:'no-store',signal:controller.signal});
            if(!response.ok) throw new Error('version');
            const pub=await response.json();
            const current=state();
            if(active!==job || !current || current.ticket!==wanted.ticket || current.pin!==wanted.pin) return;
            controller.signal.throwIfAborted();
            if(current.incomplete || pub.version!==current.version || pub.day!==current.day || ('latest' in current && pub.latest!==current.latest)) {
                await update(pub,wanted,controller.signal);
            }
            else status('',pub);
            if (active===job) delay=2000;
        } catch {
            if (active!==job) return;
            status('归档暂未连通，保留上次数据，正在重试');
            retry=setTimeout(check,delay);
            delay=Math.min(delay*2,30000);
        } finally {
            clearTimeout(deadline);
            if (active===job) {
                active=null;
                if(pending){pending=false;clearTimeout(retry);retry=setTimeout(check,0);}
            }
        }
    }
    window.observatoryWake?.subscribe(check);
    window.addEventListener('review-pip-wake',e=>check(e.detail));
    document.addEventListener('visibilitychange',()=>{ if (document.hidden) suspend(); });
    document.addEventListener('freeze',suspend);
    window.addEventListener('pagehide',suspend);
    window.addEventListener('offline',()=>{
        invalidate();
        status('网络已断开，保留上次归档');
    });
    setInterval(check,60000);
}
/* Match the legacy canvas charts while keeping the daily journal on its selected date. */
const reviewCharts = (() => {
    const light = {
        ice: '#4a7a9a',
        climax: '#c8842a',
        boards: '#36583e',
        ten: '#b0523c',
        twenty: '#6a6993', background:'#fafbf6', ink:'#485348', muted:'#70786e', grid:'#e6e9df',
        tip:'#ffffff', handle:'#36583e', selection:'rgba(54,88,62,.12)'
    };
    const dark = {ice:'#8bc8ed',climax:'#f0b96e',boards:'#96dcc0',ten:'#f4a695',twenty:'#c9b9fa',
        background:'#182124',ink:'#e8eeeb',muted:'#abbbb4',grid:'#354440',tip:'#222e30',
        handle:'#86b49d',selection:'rgba(126,177,151,.19)'};
    function colors() {
        const base = document.documentElement.dataset.appearance === 'light' ? light : dark;
        if (!document.getElementById('cycleTrail')) return base;
        const theme = getComputedStyle(document.documentElement);
        const color = name => theme.getPropertyValue('--ui-' + name).trim();
        return {...base, background:color('panel'), ink:color('ink'), muted:color('muted'),
            grid:color('line'), tip:color('raised'), handle:color('accent')};
    }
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
    const tipsByPlot = new WeakMap();
    let model, expanded, pageKind, lastRange;
    const base = new URL('../', $('chartLibrary').src);
    const isScore = kind => kind === 'scorechart';

    function observations(item) {
        if (item.reading != null) return item.reading + " · " + item.rule;
        const parts = [];
        if (item.input != null) parts.push(num(item.input) + (item.key === 'leaders' ? '%' : item.key === 'drawdown' ? ' 只' : ''));
        if (item.note?.startsWith?.('开盘啦')) parts.push(item.note);
        if (item.count != null) parts.push(num(item.count) + ' 个样本');
        if (item.base != null) parts.push('基准 ' + num(item.base));
        if (item.lu_amount != null) parts.push(num(item.lu_amount) + ' 亿元');
        if (item.amount_ratio != null) parts.push('近 5 日均值的 ' + num(item.amount_ratio) + ' 倍');
        if (item.abnormal) parts.push('异动高度股 ' + num(item.abnormal) + ' 只');
        if (item.bonus) parts.push('加成 +' + num(item.bonus));
        return parts.join(' · ');
    }

    function resonance(score) {
        if (!score.lamps?.length) return '';
        const count = side => score.lamps.filter(pair => pair[side] === 2).length;
        return ['重冰 ' + count(0) + '/5', '重潮 ' + count(1) + '/5', ...(score.tags || [])].join(' · ');
    }

    function scoreReading(score, key) {
        const partial = Number.isFinite(score[key]) && score.dimensions &&
            (score.subs?.[key]?.length || 0) < score.dimensions.length;
        return (partial ? '≥' : '') + num(score[key]);
    }

    function scoreDetail(day, score) {
        const source = ({
            kline: '日 K 近似回补',
            pool: '涨跌停池'
        })[score.source] || marketLabel(score.source);
        const head = '<strong>' + safe(day) + '</strong><p>冰点 ' + scoreReading(score,'ice') + ' / ' + (score.max_score || 19) + '　高潮 ' + scoreReading(score,'climax') + ' / ' + (score.max_score || 19) + '</p>';
        return '<div class="curve-readout">' + head + '<small>' + safe([source, score.version, resonance(score)].filter(Boolean).join(' · ') || '当日无日分记录') + '</small><div class="dim-pair">' + ['ice', 'climax'].map(k => {
            const subs = new Map((score.subs?.[k] || []).map(s => [s.key, s]));
            return '<div><h4>' + (k === 'ice' ? '冰点维度' : '高潮维度') + '　' + subs.size + '/' + (score.dimensions || dimensions[k]).length + '</h4><dl>' + (score.dimensions || dimensions[k]).map(([id, label]) => {
                const item = subs.get(id);
                return '<div><dt>' + safe(label) + '</dt><dd>' + (item ? num(item.score) + ' 分' : '待补') + '</dd>' +
                    '<small>' + safe(item ? observations(item) : marketLabel(score.missing_reasons?.[id])) + '</small></div>';
            }).join('') + '</dl></div>';
        }).join('') + '</div></div>';
    }

    function heightDetail(r) {
        return '<div class="curve-readout"><strong>' + safe(r.day) + '</strong><dl>' + [
            ['最高连板', num(r.boards, ' 板'), [r.leaders?.join('、') || '名单待补',marketLabel(r.board_source)].filter(Boolean).join(' · ')],
            ['10 日区间榜首', pct(r.ten?.return_10d), rankCaption(r.ten)],
            ['20 日区间榜首', pct(r.twenty?.return_20d), rankCaption(r.twenty)]
        ].map(([title, value, name]) => '<div><dt>' + title + '</dt><dd>' + value + '</dd><small>' + safe(name || '名单待补') + '</small></div>').join('') + '</dl></div>';
    }

    function rankCaption(rank) {
        return rank ? [rank.name,marketLabel(rank.source || '区间榜'),rank.count ? num(rank.count) + ' 只' : ''].filter(Boolean).join(' · ') : '';
    }

    function scoreLine(rows, key, color) {
        const top = key === 'ice';
        return {
            name: top ? '冰点分' : '高潮分',
            type: 'line',
            smooth: true,
            symbol: 'circle',
            symbolSize: 5,
            data: rows.map(row => row[key] ?? null),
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
        };
    }

    function heightLines(rows) {
        const palette = colors();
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

    function placeCurveTip(plot, point, params, tip) {
        tipsByPlot.set(plot,tip);
        const doc = plot.ownerDocument;
        const viewport = doc.defaultView.visualViewport;
        const left = viewport?.offsetLeft || 0, top = viewport?.offsetTop || 0;
        const right = left + (viewport?.width || doc.documentElement.clientWidth);
        const bottom = top + (viewport?.height || doc.documentElement.clientHeight);
        const frame = plot.closest('dialog[open]')?.getBoundingClientRect();
        const xMin = Math.max(left, frame?.left ?? left) + 8;
        const yMin = Math.max(top, frame?.top ?? top) + 8;
        const xEnd = Math.min(right, frame?.right ?? right) - 8;
        const yEnd = Math.min(bottom, frame?.bottom ?? bottom) - 8;
        tip.style.maxWidth = Math.max(1,Math.min(420,xEnd-xMin)) + 'px';
        tip.style.maxHeight = Math.max(1,Math.min(400,(yEnd-yMin)*0.60)) + 'px';
        const date = params[0]?.axisValue;
        if (date != null && date !== tip.dataset.day) {
            tip.dataset.day = date;
            tip.scrollTop = 0;
        }
        const box = plot.getBoundingClientRect();
        const x = box.left + point[0], y = box.top + point[1];
        const w = tip.offsetWidth, h = tip.offsetHeight;
        const nextX = x + 8 + w <= xEnd ? x + 8 : x - 8 - w;
        return [Math.max(xMin,Math.min(nextX,xEnd-w))-box.left,
                Math.max(yMin,Math.min(y-18,yEnd-h))-box.top];
    }

    function option(kind, rows, range, large, plot, tooltipParent) {
        const palette = colors();
        const scores = isScore(kind);
        // Rescale market height to the dates in view. Scores keep their historical scale.
        const filterMode = scores ? 'none' : 'filter';
        const bounds = range || {
            startValue: Math.max(0, rows.length - Number($('chartRange').value)),
            endValue: Math.max(0, rows.length - 1)
        };
        const axis = {
            type: 'value',
            minInterval: 1,
            axisLabel: {
                color: palette.muted,
                fontSize: 10
            },
            splitLine: {
                lineStyle: {
                    color: palette.grid
                }
            }
        };
        const series = scores ? [scoreLine(rows, 'ice', palette.ice), scoreLine(rows, 'climax', palette.climax)] : heightLines(rows);
        if (!large && !$('chartLabels')?.checked) {
            for (const line of series) {
                line.label.show = false;
                line.symbolSize = 4;
            }
        }
        return {
            animation: false,
            backgroundColor: palette.background,
            textStyle: {color: palette.ink},
            grid: {
                left: scores ? 86 : 37,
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
                    color: palette.ink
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
                    color: palette.muted,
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
                scale: true,
                name: '板',
                nameGap: 8
            }, {
                ...axis,
                name: '%',
                nameGap: 8,
                splitNumber: 8,
                boundaryGap: ['2%', '2%'],
                splitLine: {
                    show: false
                },
                scale: true
            }],
            dataZoom: [{
                type: 'inside',
                filterMode,
                ...bounds
            }, {
                type: 'slider',
                height: 16,
                bottom: 6,
                filterMode,
                ...bounds,
                borderColor: 'transparent',
                backgroundColor: 'rgba(54,88,62,.05)',
                fillerColor: palette.selection,
                handleStyle: {
                    color: palette.handle
                },
                moveHandleStyle: {
                    color: palette.handle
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
                    color: palette.muted
                }
            }],
            tooltip: scores ? {trigger:'axis', showContent:false} : {
                trigger: 'axis',
                triggerOn: 'mousemove|click',
                confine: false,
                appendTo: tooltipParent || 'body',
                position: (point, params, tip) => placeCurveTip(plot,point,params,tip),
                backgroundColor: palette.tip,
                borderColor: palette.grid,
                textStyle: {color:palette.ink},
                transitionDuration: 0,
                enterable: true,
                hideDelay: 150,
                className: 'curve-tip',
                formatter: ps => {
                    const row = rows[ps[0]?.dataIndex];
                    return row ? heightDetail(row) : '';
                }
            },
            series
        };
    }

    const bandViews = new WeakMap();
    const bandPointers = new WeakMap();
    function updateBandHover(chart) {
        const band = bandViews.get(chart);
        if (!band || band.inspected) return;
        const point = bandPointers.get(chart);
        const row = point && rowAt(chart,band.series,point.x,point.y);
        highlightStyleDay(band.table,row?.day);
        band.showReading(row);
    }
    function syncBand(chart, kind) {
        const plot = chart.getDom(), view = plot.closest('[data-score-view]');
        if (!view) return;
        const wrapper = view.querySelector('.viewer-band');
        if (wrapper) wrapper.hidden = !isScore(kind);
        if (!isScore(kind)) return;
        const band = view.querySelector('.axis-band'), table = band.querySelector('table');
        const period = view.querySelector('[data-band-period]'), series = model.series;
        if (!series.length) {
            markBandScores(plot);
            table.replaceChildren();
            const reading = band.querySelector('.band-reading');
            if (reading) reading.textContent = '';
            period.textContent = '暂无收盘记录';
            bandViews.delete(chart);
            return;
        }
        // ECharts snaps percentage zoom bounds to actual trading-day categories.
        const axis = chart.getModel().getComponent('xAxis').axis;
        const [first,last] = axis.scale.getExtent(), width = axis.getBandWidth();
        if (!Number.isFinite(width) || width <= 0 || !series[first] || !series[last]) return;
        const offset = plot.getBoundingClientRect().left - band.getBoundingClientRect().left;
        const center = index => chart.convertToPixel({xAxisIndex:0},index) + offset;
        band.style.setProperty('--label-width', (center(first) - width / 2) + 'px');
        band.style.setProperty('--end-space', Math.max(0,band.clientWidth - center(last) - width / 2) + 'px');
        band.dataset.density = width < 12 ? 'strip' : width < 26 ? 'narrow' : width < 52 ? 'compact' : 'full';
        const previous = bandViews.get(chart);
        if (previous?.series === series && previous.first === first && previous.last === last) {
            if (previous.inspected) previous.inspect(previous.inspected);
            updateBandHover(chart);
            return;
        }
        const rows = series.slice(first,last + 1);
        const rangeText = rows[0].day + ' 至 ' + rows.at(-1).day + ' · ' + rows.length + ' 个交易日';
        function showReading(row) {
            const text = row ? row.day + '　冰点 ' + scoreReading(row,'ice') + ' · 高潮 ' + scoreReading(row,'climax') : rangeText;
            if (period.textContent !== text) period.textContent = text;
        }
        const state = {series,first,last,table,inspect,showReading};
        function inspect(row) {
            state.inspected = row;
            showReading(row);
            if (!row) { markBandScores(plot); return; }
            const y = value => chart.convertToPixel({yAxisIndex:0},value);
            const rect = chart.getModel().getComponent('grid').coordinateSystem.getRect(), palette = colors();
            const legend = chart.getModel().getComponent('legend');
            const scores = ['ice','climax'].map((key,i) => {
                const label = i ? '高潮' : '冰点';
                const visible = legend.isSelected(label+'分') && Number.isFinite(row[key]);
                return {label,value:scoreReading(row,key),y:visible ? y(row[key]) : null,color:palette[key]};
            });
            const index = first + rows.indexOf(row);
            markBandScores(plot,row.day,chart.convertToPixel({xAxisIndex:0},index),rect.y,rect.y+rect.height,scores);
        }
        showReading(null);
        renderStyleBand(table, officialBandStyles, rows, index => {
            const row = rows[index];
            if (plot.id === 'scorechart') run(() => load(row.day))();
            else if (plot.id === 'largeCurve') selectPoint(kind,row);
            else if (expanded?.chart === chart) {
                expanded.followPoint = false;
                updatePoint(expanded,row);
            }
        }, model.day, inspect);
        bandViews.set(chart,state);
        updateBandHover(chart);
    }

    function selectPoint(kind, row, remember=true) {
        const review = new URL('../review', base);
        review.searchParams.set('day', row.day);
        $('visitPoint').href = review;
        const address = new URL(location.href);
        if (remember) {
            address.searchParams.set('point', row.day);
            history.replaceState(null, '', address);
        }
        if (!isScore(kind)) {
            $('pointDetails').innerHTML = heightDetail(row);
            return;
        }
        $('pointDetails').innerHTML = scoreDetail(row.day, row);
    }

    function observeCurve(chart, getKind) {
        const plot = chart.getDom(), doc = plot.ownerDocument;
        const move = event => {
            if (!isScore(getKind()) || event.pointerType === 'touch') return;
            const box = plot.getBoundingClientRect();
            bandPointers.set(chart,{x:event.clientX-box.left,y:event.clientY-box.top});
            updateBandHover(chart);
        };
        const leave = () => {
            if (bandPointers.delete(chart)) updateBandHover(chart);
        };
        plot.addEventListener('pointermove',move);
        plot.addEventListener('wheel',move,{passive:true});
        plot.addEventListener('pointerleave',leave);
        plot.addEventListener('pointercancel',leave);
        const resize = new doc.defaultView.ResizeObserver(() => {
            if (!chart.isDisposed() && plot.clientWidth) {
                chart.resize();
                syncBand(chart,getKind());
            }
        });
        resize.observe(plot);
        const onScroll = event => {
            if (event.target.contains?.(plot)) leave();
            const tip = tipsByPlot.get(plot);
            if (tip && event.target.contains?.(plot)) {
                // ECharts keeps an enterable tip open while the pointer is inside it.
                tip.style.visibility = 'hidden';
                chart.dispatchAction({type:'hideTip'});
            }
        };
        doc.addEventListener('scroll',onScroll,{capture:true,passive:true});
        return () => {
            plot.removeEventListener('pointermove',move);
            plot.removeEventListener('wheel',move);
            plot.removeEventListener('pointerleave',leave);
            plot.removeEventListener('pointercancel',leave);
            resize.disconnect();
            doc.removeEventListener('scroll',onScroll,true);
        };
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
            observeCurve(chart, () => kind);
            chart.on('datazoom', () => {
                if (host !== 'largeCurve') {
                    const other = instances.get(host === 'scorechart' ? 'heightchart' : 'scorechart');
                    const zoom = chart.getOption().dataZoom[0];
                    other?.dispatchAction({type:'dataZoom',start:zoom.start,end:zoom.end}, {silent:true});
                    if (host === 'heightchart' && other) syncBand(other,'scorechart');
                }
                syncBand(chart,kind);
            });
        }
        renderOption(chart,option(kind, rows, range, host === 'largeCurve',element));
        syncBand(chart,kind);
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

    function visibleDays(chart) {
        const settings = chart?.getOption(), zoom = settings?.dataZoom?.[0];
        const axis = settings?.xAxis?.[0]?.data;
        return axis && zoom ? [axis[zoom.startValue],axis[zoom.endValue]] : [];
    }

    function dateRange(days, rows) {
        if (!days?.[0] || !days[1] || !rows.length) return undefined;
        const start = rows.findIndex(r => r.day >= days[0]), end = rows.findLastIndex(r => r.day <= days[1]);
        return start >= 0 && end >= start ? {startValue:start, endValue:end} : undefined;
    }

    function renderOption(chart, settings) {
        const selected = chart.getOption()?.legend?.[0]?.selected;
        if (selected) settings.legend.selected = selected;
        chart.setOption(settings,{notMerge:true});
    }

    function updatePoint(view, row) {
        view.point = row?.day;
        view.root.querySelector('[data-curve-date]').textContent = row ? '交易日 ' + row.day : '尚无归档';
        view.root.querySelector('[data-curve-details]').innerHTML = !row ? '' :
            isScore(view.kind) ? scoreDetail(row.day,row) : heightDetail(row);
    }

    function paintExpanded(view, range, point) {
        const rows = model.series;
        view.root.querySelector('[data-curve-title]').textContent = isScore(view.kind) ? '冰点分 × 高潮分' : '市场高度';
        renderOption(view.chart,option(view.kind,rows,dateRange(range,rows),true,view.chart.getDom(),view.root));
        syncBand(view.chart,view.kind);
        updatePoint(view, rows.find(r=>r.day===point) || rows.at(-1));
    }

    function mountViewer(view, container, lib, days, point) {
        const doc = container.ownerDocument;
        view.root = doc.importNode($('curveViewer').content.firstElementChild,true);
        container.replaceChildren(view.root);
        const find = selector => view.root.querySelector(selector);
        const plot = find('[data-expanded-plot]');
        view.chart = lib.init(plot);
        view.stopObserving = observeCurve(view.chart, () => view.kind);
        view.chart.getZr().on('click',e => {
            const row = rowAt(view.chart,model.series,e.offsetX,e.offsetY);
            if (row) {
                view.followPoint=false;
                updatePoint(view,row);
            }
        });
        const range = find('[data-curve-range]');
        let selectingRange=false;
        range.onchange = () => {
            if (!range.value) return;
            selectingRange=true;
            try {
                view.chart.dispatchAction({type:'dataZoom',startValue:Math.max(0,model.series.length - Number(range.value)),endValue:model.series.length-1});
            } finally { selectingRange=false; }
        };
        view.chart.on('datazoom',()=>{
            if(!selectingRange) range.value='';
            syncBand(view.chart,view.kind);
        });
        const close = find('[data-close]');
        close.onclick = () => view.pip ? view.pip.close() : $('curveDialog').close();
        const pin = find('[data-pin]');
        pin.hidden = !!view.pip || !window.documentPictureInPicture || !window.isSecureContext || window.top!==window;
        pin.onclick = () => pinViewer(view,pin);
        paintExpanded(view,days,point);
        close.focus({preventScroll:true});
    }

    function release(view) {
        view.stopObserving?.();
        view.chart?.dispose();
        view.root?.remove();
    }

    function endViewer(view) {
        release(view);
        if (expanded === view) {
            expanded = null;
            view.opener.focus({preventScroll:true});
        }
    }

    async function pinViewer(view, button) {
        const status = view.root.querySelector('[data-curve-status]');
        let pip;
        button.disabled=true;
        try {
            pip=await window.documentPictureInPicture.requestWindow({width:720,height:560});
            const doc=pip.document;
            doc.documentElement.lang='zh-CN';
            doc.title=isScore(view.kind)?'冰点分 × 高潮分':'市场高度';
            doc.body.className='curve-pip';
            for (const style of document.querySelectorAll('head style, head link[rel="stylesheet"]')) {
                doc.head.appendChild(doc.importNode(style,true));
            }
            // The child chart owns its document's events and tooltips. Its only
            // script is the already-cached ECharts library; no workspace is loaded.
            await new Promise((resolve,reject) => {
                const script=doc.createElement('script');
                script.src=$('chartLibrary').src;
                const closed = () => reject(new Error('closed'));
                pip.addEventListener('pagehide',closed,{once:true});
                script.onload=()=>{pip.removeEventListener('pagehide',closed);resolve();};
                script.onerror=()=>{pip.removeEventListener('pagehide',closed);reject(new Error('load'));};
                doc.head.appendChild(script);
            });
            if (expanded!==view || !$('curveDialog').open || pip.closed) {
                pip.close(); return;
            }
            const next={kind:view.kind,opener:view.opener,followPoint:view.followPoint,pip};
            doc.documentElement.dataset.appearance=document.documentElement.dataset.appearance || 'dark';
            mountViewer(next,doc.body,pip.echarts,visibleDays(view.chart),view.point);
            expanded=next;
            const wake=()=>window.dispatchEvent(new Event('review-pip-wake'));
            pip.addEventListener('focus',wake);
            pip.addEventListener('online',wake);
            const tick=pip.setInterval(wake,60000);
            pip.addEventListener('pagehide',()=>pip.clearInterval(tick),{once:true});
            pip.addEventListener('pagehide',()=>endViewer(next),{once:true});
            doc.addEventListener('keydown',e=>{if(e.key==='Escape')pip.close();});
            release(view);
            $('curveDialog').close();
        } catch {
            if (pip && !pip.closed) pip.close();
            if (expanded===view) status.textContent='置顶小窗未打开，可继续在这里查看。';
        } finally {
            button.disabled=false;
        }
    }

    function expand(kind, row, opener) {
        const days=visibleDays(instances.get(kind));
        if (expanded?.pip && !expanded.pip.closed) {
            expanded.kind=kind;
            expanded.opener=opener;
            expanded.followPoint=!row;
            paintExpanded(expanded,days,row?.day || model.day);
            expanded.pip.document.title=isScore(kind)?'冰点分 × 高潮分':'市场高度';
            expanded.pip.focus();
            return;
        }
        const dialog=$('curveDialog');
        const view={kind,opener,followPoint:!row};
        dialog.showModal();
        mountViewer(view,dialog,echarts,days,row?.day || days[1] || model.day);
        expanded=view;
        dialog.onclose=()=>{ if(!dialog.open && expanded===view) endViewer(view); };
        dialog.onclick=e=>{
            if(e.target!==dialog) return;
            const r=dialog.getBoundingClientRect();
            if(e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom) dialog.close();
        };
    }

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
        plot.addEventListener('pointercancel', () => { pointerStart = [Infinity,Infinity]; });
        plot.addEventListener('click', e => {
            if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
            e.preventDefault();
            if (!e.detail) { expand(kind,null,plot); return; }
            const rect = $(kind).getBoundingClientRect();
            const x = e.clientX - rect.left, y = e.clientY - rect.top;
            const dragged = pointerStart && Math.hypot(e.clientX - pointerStart[0], e.clientY - pointerStart[1]) > 6;
            pointerStart = null;
            if (dragged) return;
            const row = rowAt(chart,model.series,x,y);
            if (row) expand(kind,row,plot);
        }, true);
    }

    let turnoverChart;
    function drawTurnover(data, count) {
        const host = $('turnoverChart');
        if (!host) return;
        const rows = data.series.slice(-count), latest = rows.at(-1);
        const p = colors(), darkMode = document.documentElement.dataset.appearance==='dark';
        const metrics = [
            {key:'limit_yuan', name:'涨停股成交额', unit:'亿元', scale:1e8, color:p.ten},
            {key:'top10_yuan', name:'成交额前十合计', unit:'亿元', scale:1e8, color:p.boards},
            {key:'market_yuan', name:'全市场成交额', unit:'万亿元', scale:1e12, color:darkMode?'#85a7c0':'#6b8ea8'}
        ];
        const format = (value, m) => Number.isFinite(value) ?
            (value/m.scale).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2}) : '待补';
        $('turnoverDate').textContent = latest?.day || '';
        $('turnoverFigures').innerHTML = metrics.map((m,i)=>{
            const v = latest?.[m.key];
            return '<div style="--series-color:'+m.color+'"><dt><i data-shape="'+i+'"></i>'+m.name+
                '</dt><dd>'+format(v,m)+(Number.isFinite(v)?' <small>'+m.unit+'</small>':'')+'</dd></div>';
        }).join('');
        if (typeof echarts==='undefined') { host.textContent='图表组件加载失败，请刷新页面'; return; }
        if (!turnoverChart) {
            turnoverChart = echarts.init(host);
            new ResizeObserver(()=>{ if (host.clientWidth) turnoverChart.resize(); }).observe(host);
        }
        const dates = rows.map(row=>row.day);
        const values = m=>rows.map(row=>Number.isFinite(row[m.key]) ? row[m.key]/m.scale : null);
        const textColor = p.muted;
        const x = index=>({type:'category', gridIndex:index, data:dates, boundaryGap:true,
            axisTick:{show:false},axisLine:{lineStyle:{color:p.grid}},
            axisLabel:{show:index===1,color:textColor,hideOverlap:true,formatter:s=>s.slice(5)}});
        const amountAxis = (gridIndex, name, color, position='left')=>({
            type:'value', gridIndex, name, position, min:0, splitNumber:gridIndex===0?4:2,
            nameTextStyle:{color,align:position==='right'?'right':'left'},
            axisLabel:{color,hideOverlap:true},
            splitLine:{show:position==='left',lineStyle:{color:p.grid}}
        });
        turnoverChart.setOption({
            animation:false, color:metrics.map(m=>m.color),
            grid:[{left:52,right:52,top:29,height:'47%'},{left:52,right:52,top:'68%',bottom:28}],
            xAxis:[x(0),x(1)],
            yAxis:[
                amountAxis(0,'涨停股 · 亿元',metrics[0].color),
                amountAxis(0,'前十合计 · 亿元',metrics[1].color,'right'),
                amountAxis(1,'万亿元',textColor)
            ],
            axisPointer:{link:[{xAxisIndex:'all'}],label:{show:false}},
            tooltip:{trigger:'axis',confine:true,backgroundColor:p.tip,borderColor:p.grid,textStyle:{color:p.ink},
                formatter(items) {
                    const row=rows[items[0]?.dataIndex];
                    return row ? '<b>'+row.day+'</b>'+metrics.map(m=>'<br>'+m.name+'　'+
                        format(row[m.key],m)+(Number.isFinite(row[m.key])?' '+m.unit:'')).join('') : '';
                }},
            series:metrics.map((m,i)=>i===2 ? {name:m.name,type:'bar',xAxisIndex:1,yAxisIndex:2,
                barMaxWidth:20,itemStyle:{opacity:0.7},data:values(m)} :
                {name:m.name,type:'line',xAxisIndex:0,yAxisIndex:i,connectNulls:false,showSymbol:true,symbol:i===0?'circle':'diamond',
                 symbolSize:rows.length<=20?5:2.5,lineStyle:{width:2,type:i===0?'solid':'dashed'},data:values(m)})
        },{notMerge:true});
    }

    function draw(data) {
        const previous=model;
        const largeDays=expanded && visibleDays(expanded.chart);
        const rangeSetting=$('chartRange').value;
        drawTurnover(data, Number(rangeSetting));
        const retainZoom=previous?.day===data.day && rangeSetting===lastRange;
        lastRange=rangeSetting;
        model = {day:data.day,series:data.series};
        for (const kind of ['scorechart', 'heightchart']) {
            if (typeof echarts === 'undefined') {
                $(kind).textContent = '图表组件加载失败，请刷新页面';
                continue;
            }
            makeChart(kind, kind, retainZoom ? dateRange(visibleDays(instances.get(kind)),data.series) : undefined);
            bindLinks(kind);
        }
        if(expanded) {
            const last=previous?.series.at(-1)?.day;
            const follow=expanded.followPoint && expanded.point===last;
            if (largeDays[1]===last && model.series.at(-1)?.day!==last) {
                const span=previous.series.length-previous.series.findIndex(r=>r.day===largeDays[0]);
                largeDays[0]=model.series[Math.max(0,model.series.length-span)]?.day;
                largeDays[1]=model.series.at(-1)?.day;
            }
            paintExpanded(expanded,largeDays,follow ? model.series.at(-1)?.day : expanded.point);
        }
    }

    function drawPage(data, kind) {
        pageKind=kind;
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
        selectPoint(kind, point, false);
        if (chart._reviewZoom) chart.off('datazoom',chart._reviewZoom);
        chart._reviewZoom=() => {
            const zoom = chart.getOption().dataZoom[0];
            const url = new URL(location.href);
            url.searchParams.set('from', days[zoom.startValue]);
            url.searchParams.set('to', days[zoom.endValue]);
            history.replaceState(null, '', url);
        };
        chart.on('datazoom',chart._reviewZoom);
        $('chartRange').onchange = () => chart.dispatchAction({
            type:'dataZoom',startValue:Math.max(0, days.length - Number($('chartRange').value)), endValue:days.length-1
        });
    }

    function watchPage() {
        let version=document.querySelector('meta[name="review-public-version"]').content;
        const pin=new URL(location.href).searchParams.get('day');
        const status=(text)=>{$('chartSync').textContent=text;};
        watchReviewPublication(()=>({ticket:0,pin,version,day:model?.day}),async (pub,wanted,signal)=>{
            const url=new URL('chart-data',base);
            if (pin) url.searchParams.set('day',pin);
            const response=await fetch(url,{cache:'no-store',signal});
            if (!response.ok) throw new Error('chart-data');
            const packet=await response.json();
            if (signal.aborted) return;
            drawPage(packet,pageKind);
            version=packet.publication.version;
            status('');
        },status);
    }

    window.addEventListener('observatory-themechange',()=>{
        if(!model) return;
        if (turnoverChart) drawTurnover(model,Number($('chartRange').value));
        for (const [host,chart] of instances) {
            const kind=host==='largeCurve'?pageKind:host;
            makeChart(host,kind,dateRange(visibleDays(chart),model.series));
        }
        if(expanded){
            if(expanded.pip) expanded.pip.document.documentElement.dataset.appearance=document.documentElement.dataset.appearance;
            paintExpanded(expanded,visibleDays(expanded.chart),expanded.point);
        }
    });
    return {draw, drawPage, scoreDetail, scoreReading, resonance, watchPage};
})();
