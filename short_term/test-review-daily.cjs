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

test('daily and cycle summaries show only directions, history keeps tracked themes', () => {
    const script = require('node:fs').readFileSync(__dirname + '/review_journal.js','utf8');
    const {summary} = require('node:vm').runInNewContext(script+'\nreviewJournal',{
        $: () => ({}), document:{addEventListener() {}}, window:{addEventListener() {}},
        dailyThemes:group, reviewFocus:focus, safe: String, pct:x=>x+'%', cycleDirectionClass:()=>'',
        reviewText:{render:(obj,key) => obj[key] || ''},
        StockPoolSort:{pool:() => ({rows:rows => rows,button:()=>'',reset:()=>''})}
    });
    const n = {carriers:['华为概念'],theme_states:{华为概念:'回流',芯片:'延续'}};
    const j = {groups:['趋势','连板'].map(form => ({theme:'华为国产算力',state:'回流',form}))};
    const html = summary(j,'day',n);
    assert.match(html,/华为国产算力.*回流.*趋势.*连板/);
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
    j.focus={mainline:'华为国产算力',alias:'华为概念',strongest:'华为国产算力',roster:[lead]};
    j.groups[0].theme='华为概念';
    j.groups[0].stocks=[{...lead,leader:true}];
    j.groups[1].stocks=[lead,{code:'000158',name:'常山北明',leader:true,identity:''}];
    j.groups.unshift({theme:'芯片',form:'接力'});
    let result=summary(j,'cycle',n);
    assert.equal(result.split('data-front-list').length,2);
    assert.match(result,/data-front-list><span class="carrier-stock"[^>]+data-code="600410"[^>]+><span class="front-title">华胜天成.*中军.*class="front-quote".*600410/);
    assert.ok(result.indexOf('华为国产算力')<result.indexOf('芯片'));
    for(const key of ['周期主线','最强题材','华胜天成','中军']) assert.equal(result.split(key).length,2);
    assert.doesNotMatch(result,/龙头|★/);
    delete j.groups[2].stocks[1].identity;
    assert.match(summary(j,'day',n),/龙头/);
});
