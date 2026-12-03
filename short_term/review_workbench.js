// Read-only visual summaries. Never feed displayed percentages back into a note.
const reviewDesk = (() => {
    const count = n => Number.isInteger(n) && n >= 0;
    const rate = (a,b) => count(a) && count(b) && a+b > 0 ? 100*a/(a+b) : null;
    const move = n => Number.isFinite(n) ? (n>0?'+':'')+pct(n) : '—';
    const change = n => '<b class="'+cycleDirectionClass(n)+'">'+move(n)+'</b>';
    function breadth(f) {
        const rising=rate(f.up,f.down), sealed=rate(f.limit_up,f.broken);
        const item=(label,value,cls='')=>'<div class="tape-item"><small>'+label+
            '</small><b class="'+cls+'">'+value+'</b></div>';
        const ratio=rising===null ? '' : '<div class="breadth-scale" role="img" aria-label="上涨占涨跌家数的 '+
            pct(rising)+'" title="上涨占比 '+pct(rising)+'，不含平盘" style="--rise:'+rising+'%"></div>';
        return '<div class="breadth-pair"><div><span>上涨 <b class="cycle-gain">'+num(f.up)+
            '</b></span><small>'+(rising===null?'占比待补':'上涨占比 '+pct(rising))+
            '</small><span>下跌 <b class="cycle-loss">'+num(f.down)+'</b></span></div>'+ratio+'</div>'+
            item('涨停',num(f.limit_up),'cycle-gain')+item('跌停',num(f.limit_down),'cycle-loss')+
            item('炸板',num(f.broken))+item('封板率',pct(sealed));
    }
    const columns=['题材 / 来源节点','涨停 / 昨日','份额 / 昨日','首板 / 连板','高度股','昨池今日中位','操作'];
    function ranking(themes) {
        if (!themes.length) return '<p class="empty">当日题材归档待补。</p>';
        const largest = Math.max(0, ...themes.map(t=>t.count || 0));
        const rows=themes.map((t,i)=>{
            const p=t.feedback, src=t.origin, name=safe(t.name);
            const delta = t.share!=null && t.previousShare!=null ? t.share-t.previousShare : null;
            const leaders=t.leaders.slice(0,3).join('、')+(t.leaders.length>3?' 等 '+t.leaders.length+' 只':'');
            const bar=largest && count(t.count) ? '<i class="rank-bar" aria-hidden="true" style="--portion:'+100*t.count/largest+'%"></i>' : '';
            const cells=[
                '<div class="rank-name"><i>'+String(i+1).padStart(2,'0')+'</i><div><b>'+name+
                    '</b><small>'+safe(src?.day || '来源待选')+' '+safe(src?.kind || '')+'</small></div></div>',
                '<b>'+num(t.count)+'</b><small> / '+num(t.previous)+' 只</small>'+bar,
                '<b>'+pct(t.share)+'</b><small> / '+pct(t.previousShare)+'</small>'+
                    (delta===null?'':'<small class="rank-sub">'+(delta>0?'+':'')+num(delta)+' 个百分点</small>'),
                '<b>'+num(t.first)+' / '+num(t.multi)+'</b><small class="rank-sub">最高 '+num(t.high,' 板')+'</small>',
                safe(leaders || '—'),
                change(p?.median)+'<small class="rank-sub">有效 '+num(p?.quoted)+' / '+num(p?.total)+'</small>',
                '<div class="rank-actions"><button data-detail="'+name+'">明细</button><button data-source="'+name+
                    '">选来源</button><button data-to-plan="'+name+'">带入计划</button></div>'
            ];
            return '<li class="rank-row">'+cells.map((cell,j)=>'<div><span class="rank-label">'+columns[j]+'</span>'+cell+'</div>').join('')+'</li>';
        });
        return '<div class="rank-row rank-head" aria-hidden="true">'+columns.map(c=>'<span>'+c+'</span>').join('')+
            '</div><ol class="rank-list">'+rows.join('')+'</ol>';
    }
    function tier(t) {
        const pending = count(t.total) && count(t.eligible) ? t.total-t.eligible : null;
        const complete=pending===0 && count(t.promoted) && t.eligible>0 && t.promoted<=t.eligible;
        const meter=complete ? '<i class="rank-bar" aria-hidden="true" style="--portion:'+100*t.promoted/t.eligible+'%"></i>'
            : pending>0 ? '<small class="rank-sub">待核验 '+num(pending)+' 只</small>' : '';
        return '<summary><b>'+safe(t.level)+' 板</b><span>晋级 '+num(t.promoted)+' / '+num(t.eligible)+
            meter+'</span><span>中位 '+change(t.median)+'<small class="rank-sub">报价 '+
            num(t.quoted)+' / '+num(t.total)+'</small></span></summary>';
    }
    // Keep scroll updates independent of data fetching and draft/URL state.
    function navigation() {
        const bar=$('reviewBar'), nav=bar.querySelector('nav'), links=[...nav.querySelectorAll('a')];
        let active, pending=false;
        function update() {
            pending=false;
            const edge=bar.getBoundingClientRect().bottom+24;
            const current=links.findLast(a=>$(a.hash.slice(1)).getBoundingClientRect().top<=edge) || links[0];
            const end=window.scrollY>0 && innerHeight+window.scrollY>=document.documentElement.scrollHeight-2;
            // Short plan and statistics sections can share the bottom of the viewport.
            const target=links.find(a=>a.hash===location.hash);
            const last=target && $(target.hash.slice(1)).getBoundingClientRect().top>=edge-24 ? target : links.at(-1);
            const next=$('content').hidden ? links[0] : end ? last : current;
            if (active===next) return;
            active?.removeAttribute('aria-current');
            active=next;
            active.setAttribute('aria-current','location');
            if (nav.scrollWidth>nav.clientWidth) nav.scrollLeft=active.offsetLeft-(nav.clientWidth-active.offsetWidth)/2;
        }
        function schedule() {
            if (!pending) requestAnimationFrame(update);
            pending=true;
        }
        function measure() {
            document.documentElement.style.setProperty('--desk-nav',bar.offsetHeight+'px');
            schedule();
        }
        new ResizeObserver(measure).observe(bar);
        new ResizeObserver(schedule).observe($('content'));
        window.addEventListener('scroll',schedule,{passive:true});
        window.addEventListener('hashchange',schedule);
        measure();
    }
    return {breadth,ranking,tier,move,navigation};
})();
