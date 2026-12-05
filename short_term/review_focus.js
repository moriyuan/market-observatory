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
    function badges(f,name,cycle = false) {
        if (!name) return '';
        return (f.mainline===name?'<span class="focus-label is-main">周期主线</span>':'')+
            (f.strongest===name?'<span class="focus-label is-best" title="'+
            (f.source==='rank'?'收盘涨停池榜首':'作者选择')+'">◆ '+(cycle?'日内最强题材':'最强题材')+'</span>':'');
    }
    function identity(s) {
        return s.identity ?? (s.leader ? '龙头' : '');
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
    function archiveAlias(start,mainline,day) {
        return start === '2026-11-27' && mainline === '华为国产算力' &&
            day >= start && day <= '2026-12-04' ? '华为概念' : '';
    }
    function stock(s={}, front=false) {
        const who = identity(s);
        return '<div class="stock-row"'+(s.identity==null?' data-legacy="'+(s.leader?'star':'plain')+'"':'')+'>'+
            '<input data-stock list="journalStockHints" maxlength="165" aria-label="'+(front?'前排股':'代表股')+
            '" placeholder="代码或名称" value="'+safe([s.code,s.name].filter(Boolean).join(' '))+'">'+
            '<input data-identity maxlength="16" aria-label="身份" placeholder="身份" value="'+safe(who)+'">'+
            (front?'':'<button type="button" data-promote title="加入周期主线前排">入前排</button>')+
            '<button type="button" data-remove-stock aria-label="移除个股">×</button></div>';
    }
    function stockReference(input) {
        const value = input.trim();
        if (!value) return null;
        const match = /^(\d{6})(?:\s+(.+))?$/.exec(value);
        return {code:match?.[1] || '',name:match ? (match[2] || '') : value};
    }
    function readStock(row,front=false) {
        const result = stockReference(row.querySelector('[data-stock]').value);
        if (!result) {
            if (row.querySelector('[data-identity]').value.trim()) throw Error('请填写身份对应的个股，或移除这一行。');
            return null;
        }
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
            '<div class="stock-rows">'+f.roster.map(s=>stock(s,true)).join('')+'</div>';
        return panel;
    }
    return {canonical,rank,badges,identity,create,bareDirection,archiveAlias,stock,stockReference,readStock,rosterPanel};
})();
