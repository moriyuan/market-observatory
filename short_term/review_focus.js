// Recommendations use the same ranked closing pool as 今日主线.
const reviewFocus = (() => {
    function canonical(f,name) {
        return name && f.mainline && f.alias===name ? f.mainline : name;
    }
    function rank(model,f) {
        const rows = model.themes || [], [a,b] = rows;
        const tie = b && ['count','multi','high'].every(k => (a[k] || 0)===(b[k] || 0));
        const reason = !a ? '暂无榜单' : !model.fact.complete ? '涨停池未全' : tie ? '榜首并列' : '';
        return {reason,first:reason?'':canonical(f,a.name),
            other:rows.filter(t=>canonical(f,t.name)!==f.mainline).slice(0,2)};
    }
    function badges(f,name) {
        if (!name) return '';
        return (f.mainline===name?'<span class="focus-label is-main">周期主线</span>':'')+
            (f.strongest===name?'<span class="focus-label is-best" title="'+
            (f.source==='rank'?'收盘涨停池榜首':'作者选择')+'">◆ 最强题材</span>':'');
    }
    function identity(s,manual) {
        return s.identity ?? (s.leader || [s.name,s.code,s.code+' '+s.name].some(k=>k && manual.has(k))?'龙头':'');
    }
    function create(model, saved, context=model.focus_context || {}) {
        const f = {start:context.start || '',mainline:context.mainline || '',alias:context.alias || '',
            roster:context.roster || [],strongest:'',source:'none',...saved};
        const first = rank(model,f).first;
        if (!saved && !model.note?.node?.confirmed && !Object.keys(model.note?.journal || {}).length && first) {
            f.strongest=first;
            f.source='rank';
        }
        return f;
    }
    function bareDirection(f,name,state,alreadyRecorded) {
        return Boolean(name && name!==f.mainline && !alreadyRecorded &&
            (state || (name===f.strongest && f.source==='manual')));
    }
    function controls(f,context,names,model,lock,carriers=[]) {
        if (lock) return '<p class="focus-help">撤销周期起点将保留当日快照。提交后可重新关联周期。</p>';
        const rec = rank(model,f);
        const stale = f.start!==context.start || context.mainline && f.mainline!==context.mainline;
        const options = [...new Set([f.mainline,f.strongest,...names,...model.themes.map(t=>canonical(f,t.name)),
            ...carriers.map(name=>canonical(f,name))])]
            .filter(Boolean).map(name=>'<option value="'+safe(name)+'"'+(f.strongest===name?' selected':'')+'>'+safe(name)+'</option>').join('');
        const alias = f.alias ? '行情关联 · '+safe(f.alias) : '关联行情名称';
        const settings = stale ? '<div class="focus-help">保留原周期快照 <button data-use-cycle>改用当前周期</button></div>' :
            f.mainline ? '<details class="focus-settings"><summary>'+alias+'</summary>'+
            '<div><input data-link-name aria-label="行情题材名" placeholder="输入行情题材名，清空可解除" list="focusMarketNames" maxlength="150" value="'+safe(f.alias)+'">'+
            '<button data-link>应用关联</button></div><small>仅关联你指定的名称。提交前可核对影响日期。</small></details>' :
            f.start===model.day ? '<div class="focus-setup"><input data-init-name list="dailyNames" maxlength="150" aria-label="登记周期主线" placeholder="输入周期主线"><button data-init-main>设为主线</button></div>' :
            '<small>'+(f.start?'在周期总览登记主线后可维护前排。':'标记周期起点后可登记主线。')+'</small>';
        const source = f.source==='rank'?'榜首推荐':f.source==='manual'?'手动选择':'未指定';
        return '<div class="focus-bar"><div><small>周期主线'+(f.start?' · '+safe(f.start):'')+'</small>'+
            (f.mainline?'<strong>'+safe(f.mainline)+'</strong>':'')+settings+'</div>'+
            '<label><small>◆ 最强题材 · '+source+'</small><select data-best aria-label="最强题材"><option value="">不标记</option>'+options+'</select></label></div>'+
            '<div class="focus-picks">'+(rec.reason?'<small>'+rec.reason+'，请手动判断</small>':
            (f.source!=='rank'||rec.first!==f.strongest?'<button data-rank>采用榜首 · '+safe(rec.first)+'</button>':''))+
            (rec.other.length?'<small>强势候选</small>':'')+rec.other.map(t=>'<button data-pick="'+safe(t.name)+'">'+
                (names.includes(t.name)?'编辑 ':'＋ ')+safe(t.name)+' · '+safe(t.count)+' 涨停</button>').join('')+'</div>'+
            '<datalist id="focusMarketNames">'+[...new Set([...model.themes.map(t=>t.name),...(model.fact.strength||[]).map(t=>t.name),...names])]
                .map(n=>'<option value="'+safe(n)+'"></option>').join('')+'</datalist>';
    }
    function stock(s={}, manual=new Set(), front=false) {
        const who = identity(s,manual);
        return '<div class="stock-row"'+(s.identity==null?' data-legacy="'+(s.leader?'star':'plain')+'"':'')+'>'+
            '<input data-stock list="journalStockHints" maxlength="165" aria-label="'+(front?'前排股':'代表股')+
            '" placeholder="代码或名称" value="'+safe([s.code,s.name].filter(Boolean).join(' '))+'">'+
            '<input data-identity maxlength="16" aria-label="身份" placeholder="身份" value="'+safe(who)+'">'+
            (front?'':'<button type="button" data-promote title="加入周期主线前排">入前排</button>')+
            '<button type="button" data-remove-stock aria-label="移除个股">×</button></div>';
    }
    function readStock(row,front=false) {
        const value = row.querySelector('[data-stock]').value.trim();
        if (!value) {
            if (row.querySelector('[data-identity]').value.trim()) throw Error('请填写身份对应的个股，或移除这一行。');
            return null;
        }
        const match = /^(\d{6})(?:\s+(.+))?$/.exec(value);
        const result = {code:match?.[1] || '',name:match?(match[2] || ''):value};
        const role = row.querySelector('[data-identity]').value.trim();
        if (front || !row.dataset.legacy) result.identity=role;
        else if (row.dataset.legacy==='star') result.leader=true;
        return result;
    }
    function rosterPanel(f,ctx,day) {
        const panel=document.createElement('section');
        panel.className='front-panel';
        panel.innerHTML='<header><strong>主线前排</strong><button type="button" data-front-add>＋ 添加前排</button></header>'+
            '<p class="focus-help">名单和身份从 '+safe(day)+' 起沿用'+(ctx.next_roster?'至 '+safe(ctx.next_roster)+' 前':'')+
            '，已提交日卡不变。身份可自填或清空。</p>'+
            (ctx.leaders && !f.roster.length?'<p class="focus-help">周期龙头原文 · '+safe(ctx.leaders)+'　请核对后添加</p>':'')+
            '<div class="stock-rows">'+f.roster.map(s=>stock(s,new Set(),true)).join('')+'</div>';
        return panel;
    }
    return {canonical,rank,badges,identity,create,bareDirection,controls,stock,readStock,rosterPanel};
})();
