const test = require('node:test');
const assert = require('node:assert/strict');
const source = require('node:fs').readFileSync(__dirname + '/review_daily.js','utf8');
const group = require('node:vm').runInNewContext(source.split('const dailyReview =')[0]+'\ndailyThemes');
const focus = require('node:vm').runInNewContext(
    require('node:fs').readFileSync(__dirname+'/review_focus.js','utf8')+'\nreviewFocus',{safe:String});

test('keep cycle first, recommend two others, withhold strongest on ties or partial days',()=>{
    const rows=['甲','乙','丙'].map((name,i)=>({name,count:10-i,multi:0,high:1}));
    const model={themes:rows,fact:{complete:true}};
    for (const [alias,other] of [['甲','乙丙'],['乙','甲丙'],['丙','甲乙'],['丁','甲乙']]) {
        const rec=focus.rank(model,{mainline:'周期',alias});
        assert.equal(rec.other.map(t=>t.name).join(''),other);
        assert.equal(rec.first,alias==='甲'?'周期':'甲');
    }
    rows[1].count=10;
    assert.equal(focus.rank(model,{}).first,'');
    rows[1].count=9;
    model.fact.complete=false;
    assert.equal(focus.rank(model,{}).first,'');
});
test('a new entry recommends rank one, an existing decision never changes on reopen',()=>{
    const m={themes:[{name:'甲'}],fact:{complete:true},note:{journal:{}}};
    assert.equal(focus.create(m).strongest,'甲');
    assert.equal(focus.create(m,{strongest:'',source:'none'}).strongest,'');
    m.note.journal={market:'原有日评'};
    assert.equal(focus.create(m).strongest,'');
    assert.equal(focus.create(m,{strongest:'乙',source:'manual'}).strongest,'乙');
});
test('keep a newly chosen status or custom strongest without creating empty extra forms',()=>{
    const f={mainline:'甲',strongest:'乙',source:'manual'};
    assert.equal(focus.bareDirection(f,'乙','',false),true);
    assert.equal(focus.bareDirection(f,'丙','主升',false),true);
    assert.equal(focus.bareDirection(f,'丙','',false),false);
    assert.equal(focus.bareDirection(f,'乙','主升',true),false);
    assert.equal(focus.bareDirection(f,'甲','主升',false),false);
});
test('one theme, two forms, explicit historical conflicts and distinct aliases', () => {
    const n = {carriers:['芯片','算力'],theme_states:{芯片:'回流'}};
    const groups = [{theme:'芯片',form:'趋势',state:'分歧'},{theme:'芯片',form:'连板',state:'回流'},{theme:'半导体'}];
    const themes = group(n,groups);
    assert.equal(themes.size,3);
    assert.equal(themes.get('芯片').groups.length,2);
    assert.match(themes.get('芯片').conflict,/判断.*回流.*趋势.*分歧/);
    assert.equal(themes.get('算力').groups.length,0);
    assert.equal(groups[0].state,'分歧');
    groups[0].state='回流';
    assert.equal(group(n,groups).get('芯片').conflict,'');
});

test('stock editor only prepopulates individually saved identities or checked legacy stars', () => {
    const stock = {code:'000158',name:'常山北明'};
    assert.equal(focus.identity(stock),'');
    assert.equal(focus.identity({...stock,leader:true}),'龙头');
    assert.equal(focus.identity({...stock,leader:true,identity:''}),'');
    assert.equal(focus.identity({...stock,leader:true,identity:'容量'}),'容量');
});

function mountSummary() {
    const script = require('node:fs').readFileSync(__dirname + '/review_journal.js','utf8');
    const {summary} = require('node:vm').runInNewContext(script+'\nreviewJournal',{
        $: () => ({}), document:{addEventListener() {}}, window:{addEventListener() {}},
        dailyThemes:group, reviewFocus:focus, safe: String, num:x=>x==null?'—':String(x), pct:x=>x+'%', cycleDirectionClass:()=>'',
        reviewText:{render:(obj,key) => obj[key] || ''},
        StockPoolSort:{pool:() => ({rows:rows => rows,button:()=>'',reset:()=>''})}
    });
    return summary;
}

test('daily and cycle summaries show only directions, history keeps tracked themes', () => {
    const summary = mountSummary();
    const n = {carriers:['华为概念'],theme_states:{华为概念:'回流',芯片:'延续'}};
    const j = {groups:['趋势','连板'].map(form => ({theme:'华为国产算力',state:'回流',form}))};
    const html = summary(j,'day',n);
    assert.match(html,/华为国产算力.*回流.*趋势.*连板/);
    assert.match(html,/趋势 · 连板/);
    assert.doesNotMatch(html,/跟踪题材|华为概念|芯片/);
    assert.doesNotMatch(summary({},'cycle',n),/daily-watch|华为概念|芯片/);
    assert.match(summary(j,'history',n,{showTracked:true}),/跟踪题材.*华为概念.*回流.*芯片.*延续/);
    const lead={code:'600410',name:'华胜天成',identity:'中军',change:2};
    const old={groups:[{theme:'芯片'},{theme:'华为国产算力',stocks:[{...lead,identity:undefined,leader:true}]}]};
    const before=JSON.stringify(old), context={cycleName:'华为国产算力'};
    const adapted=summary(old,'cycle-old',n,context);
    assert.ok(adapted.indexOf('华为国产算力')<adapted.indexOf('芯片'));
    assert.match(adapted,/周期主线.*data-front-list.*华胜天成.*龙头/);
    assert.doesNotMatch(adapted,/最强题材/);
    assert.equal(before,JSON.stringify(old));
    assert.doesNotMatch(summary(old,'day',n,{cycleName:'华为概念'}),/周期主线/);
    assert.doesNotMatch(summary({...old,focus:{}},'day',n,context),/周期主线/);
    assert.doesNotMatch(summary(old,'version',n,{...context,showTracked:true}),/周期主线/);
    const history = {groups:[
        {theme:'芯片',form:'弹性'},
        {theme:'华为国产算力',form:'大容量趋势',state:'回流'},
        {theme:'华为概念',form:'300 弹性',state:'回流',evidence:'旧依据',stocks:[{...lead,change:4}]}
    ]};
    const repair = {...context,cycleStart:'2026-11-27',day:'2026-12-01'};
    const original = JSON.stringify(history);
    for (const snapshot of [undefined,{start:repair.cycleStart, mainline:context.cycleName, alias:''},
                            {start:repair.cycleStart, mainline:'', alias:''}]) {
        const html = summary({...history,focus:snapshot},'cycle-old',n,repair);
        assert.match(html, /华为国产算力.*周期主线.*回流.*大容量趋势.*300 弹性.*旧依据.*front-title.*华胜天成.*\+4%.*芯片/);
        assert.doesNotMatch(html, /<b>华为概念|最强题材/);
    }
    assert.equal(JSON.stringify(history),original);
    assert.match(summary(history,'cycle-old',n,{...repair,cycleStart:'2026-11-23'}), /<b>华为概念/);
    assert.match(summary(history,'cycle-old',n,{...repair,day:'2026-12-07'}), /<b>华为概念/);
    assert.match(summary(history,'version',n,{...repair,showTracked:true}), /<b>华为概念/);
    const alternative={...history,focus:{start:repair.cycleStart,mainline:context.cycleName,alias:'另一个题材'}};
    assert.match(summary(alternative,'day',n,repair), /<b>华为概念/);
    j.focus={mainline:'华为国产算力',alias:'华为概念',strongest:'华为国产算力',roster:[lead]};
    j.groups[0].theme='华为概念';
    j.groups[0].stocks=[{...lead,leader:true}];
    j.groups[1].stocks=[lead,{code:'000158',name:'常山北明',leader:true,identity:''}];
    j.groups.unshift({theme:'芯片',form:'接力'});
    let result=summary(j,'cycle-test',n);
    assert.equal(result.split('data-front-list').length,2);
    assert.match(result,/data-front-list[^>]*><span class="carrier-stock"[^>]+data-code="600410"[^>]+><span class="front-title">华胜天成.*中军.*class="front-quote".*600410/);
    assert.ok(result.indexOf('华为国产算力')<result.indexOf('芯片'));
    for(const key of ['周期主线','最强题材','华胜天成','中军']) assert.equal(result.split(key).length,2);
    assert.doesNotMatch(result,/龙头|★/);
    delete j.groups[2].stocks[1].identity;
    assert.match(summary(j,'day',n),/龙头/);

    const multi = {focus:{...j.focus,strongest:'量子科技'},groups:[
        {theme:'量子科技',form:'连板接力',evidence:'日内强势依据',stocks:[
            {code:'603232',name:'格尔软件',change:0},{code:'688027',name:'国盾量子',change:null}]},
        {theme:'华为概念',form:'大容量趋势',evidence:'主线原依据',stocks:[lead,
            {code:'000158',name:'常山北明',identity:'弹性',change:-4.5}]},
        {theme:'华为国产算力',form:'300 弹性',evidence:'第二种形式的依据',stocks:[lead]},
        {theme:'芯片',state:'回流'},{theme:'',form:'可转债'}
    ]};
    const originalMulti = JSON.stringify(multi);
    const modules = summary(multi,'cycle-new',{},{
        strengths:{华为概念:18356,华为国产算力:99,量子科技:0,芯片:-235}
    }).split('data-topic-card');
    assert.equal(modules.length,5);
    assert.match(modules[1],/华为国产算力.*周期主线.*大容量趋势 · 300 弹性.*主线原依据.*第二种形式的依据/);
    assert.match(modules[1],/当日代表股.*常山北明/);
    assert.match(summary(multi,'day',{}),/当日代表股.*常山北明.*-4.5%/);
    assert.match(modules[2],/日内最强题材/);
    assert.doesNotMatch(modules.join(''),/data-topic-strength|>强度 <b>/);
    assert.doesNotMatch(modules.join(''),/开盘啦/);
    assert.doesNotMatch(summary(multi,'cycle-new',{}),/data-topic-strength|>强度 <b>/);
    assert.equal((modules[1].match(/data-journal-order/g)||[]).length,1);
    assert.equal((modules[1].match(/data-front-list/g)||[]).length,1);
    assert.match(modules[1],/当日代表股.*华胜天成.*中军/);
    assert.equal((modules[1].match(/data-code="600410"/g)||[]).length,1);
    assert.match(modules[2],/量子科技.*最强题材.*连板接力.*日内强势依据.*front-title.*格尔软件.*0%.*国盾量子.*—/);
    assert.match(modules[3],/芯片.*回流.*暂无补充记录/);
    assert.match(modules[4],/独立形式.*可转债/);
    assert.doesNotMatch(modules.join(''),/>赚钱形式<|>日内题材解读<|>核心个股<|解读未记录|个股未记录/);
    assert.equal(JSON.stringify(multi),originalMulti);
    assert.doesNotMatch(summary(multi,'version-new',{}, {showTracked:true}),/data-topic-card/);
    const disagreement = structuredClone(multi);
    disagreement.groups[2].stocks[0] = {...lead,change:-5};
    disagreement.groups[2].form = '大容量趋势';
    const merged = summary(disagreement,'cycle-new',{}).split('data-topic-card')[1];
    assert.match(merged,/data-code="600410" data-change="" title="[^"]*历史报价不一致/);
    assert.match(merged,/华胜天成.*中军.*600410.*—/);
    assert.equal(merged.split('大容量趋势').length,2);

    const legacyJournal = {groups:[{theme:'华为概念',form:'大容量趋势',stocks:[
        {code:'000158',name:'常山北明',change:1},
        {code:'600410',name:'华胜天成',leader:true,change:3},
        {code:'688629',name:'华丰科技',identity:'容量',change:2},
        {code:'002261',name:'拓维信息'}
    ]}]};
    const legacyNode = {leaders:'常山北明、华胜天成、华丰科技、002261'};
    const badges = html => [...html.matchAll(/class="stock-identity">([^<]+)</g)].map(m=>m[1]);
    const view = {cycleName:'华为国产算力',cycleStart:'2026-11-27',day:'2026-12-02'};
    assert.deepEqual(badges(summary(legacyJournal,'cycle-2026-11-27-2026-12-02',legacyNode,view)),['龙头','容量']);
    assert.deepEqual(badges(summary(legacyJournal,'day',legacyNode,view)),['龙头','容量']);
    const explicitBlank = {...legacyJournal,focus:{mainline:'华为国产算力',alias:'华为概念',
        roster:[{code:'600410',name:'华胜天成',identity:''}]}};
    assert.deepEqual(badges(summary(explicitBlank,'cycle-2026-11-27-2026-12-03',legacyNode,
        {...view,day:'2026-12-03'})),['龙头','容量']);
});

test('confirmed lines display their own core stocks every day alongside only that day’s representatives', () => {
    const summary = mountSummary();
    const core = {code:'600410',name:'华胜天成',identity:'龙头',change:-2};
    const cycleLines = [{name:'华为概念',stocks:[core]}, {name:'机器人',stocks:[]}];
    const ctx = {cycleLines, cycleStart:'2026-11-27'};
    const blank = summary({},'cycle-blank',{},ctx);
    assert.match(blank,/华为概念.*主线核心股.*华胜天成.*-2%.*机器人/);
    assert.doesNotMatch(blank,/当日代表股/);
    const journal = {focus:{mainline:'国产算力',alias:'华为概念',start:ctx.cycleStart},groups:[
        {theme:'国产算力',stocks:[core,{code:'000158',name:'常山北明'}]},
        {theme:'传媒',stocks:[{code:'300413',name:'芒果超媒'}]}
    ]};
    const cards = summary(journal,'cycle-with-note',{},ctx).split('data-topic-card').slice(1);
    assert.equal(cards.length,3);
    assert.match(cards[0],/华为概念.*主线核心股.*华胜天成.*当日代表股.*华胜天成.*常山北明/);
    assert.doesNotMatch(cards[0],/芒果超媒/);
    assert.doesNotMatch(cards[1]+cards[2],/主线核心股|华胜天成/);
});

test('cycle and daily cards show every dated representative independently of the core list', () => {
    const summary = mountSummary();
    const roster = ['001000','001001','001002','001003'].map(code=>({code,name:'前排'+code,identity:'',change:-1}));
    const representatives = [
        {...roster[0],identity:'龙头'}, {code:'002001',name:'平盘',change:0}, {code:'002002',name:'缺报价'},
        {code:'002003',name:'第一',change:10}, {code:'002004',name:'并列甲',change:7},
        {code:'002005',name:'低涨幅',change:3}, {code:'002006',name:'报价冲突',change:20}
    ];
    const journal = {focus:{mainline:'主线甲',alias:'行情甲',roster},groups:[
        {theme:'行情甲',form:'容量',evidence:'容量依据',stocks:representatives},
        {theme:'主线甲',form:'接力',evidence:'接力依据',stocks:[
            {code:'002006',name:'报价冲突',change:9},{code:'002007',name:'并列乙',change:7}
        ]}
    ]};
    const cycleHtml = summary(journal,'cycle-2026-12-02',{}, {day:'2026-12-02'});
    const codes = html => [...html.matchAll(/data-code="(\d+)"/g)].map(m=>m[1]);
    assert.doesNotMatch(cycleHtml,/主线前排|当日强势/);
    assert.match(cycleHtml,/当日代表股/);
    assert.deepEqual(codes(cycleHtml),[...representatives.map(s=>s.code),'002007']);
    const daily = summary(journal,'judgment-2026-12-02',{});
    assert.match(daily,/容量 · 接力.*容量依据.*接力依据/);
    assert.deepEqual(codes(daily),codes(cycleHtml));
    assert.match(daily,/报价冲突.*—/);
});

test('legacy day cards show dated representatives independently of the cycle roster', () => {
    const summary = mountSummary();
    const journal = {market:'旧记录。',groups:[{theme:'华为概念',form:'容量趋势',stocks:[
        {code:'000158',name:'常山北明',change:2.5}
    ]}]};
    const roster = Array.from({length:7},(_,i)=>({code:'60010'+i,name:'前排'+i,identity:'容量'}));
    const inheritedFocus = {start:'2026-11-27', mainline:'华为国产算力', alias:'华为概念', roster};
    const context = {cycleStart:inheritedFocus.start,cycleName:inheritedFocus.mainline,day:'2026-12-04',inheritedFocus};
    for (const scope of ['cycle-2026-11-27-2026-12-04','judgment-2026-12-04']) {
        const card = summary(journal,scope,{},context);
        assert.doesNotMatch(card,/前排0|前排6/);
        assert.match(card,/当日代表股.*常山北明/);
        const cleared = summary({...journal,focus:{...inheritedFocus,roster:[]}},scope,{},context);
        assert.doesNotMatch(cleared,/前排0/);
    }
    assert.doesNotMatch(summary(journal,'cycle-other',{},{
        ...context,inheritedFocus:{...inheritedFocus,start:'2026-11-23'}
    }),/前排0/);
    assert.doesNotMatch(summary(journal,'version-day',{},{
        ...context,showTracked:true
    }),/前排0/);
});
