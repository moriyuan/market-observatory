const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');

const read = file => readFileSync(__dirname + '/' + file,'utf8');
const {choices, formMatch, carrierChange, topicStocks} = runInNewContext(
    read('review_focus.js') + '\n' + read('review_daily.js').split('const dailyReview =')[0] +
    '\n({choices:reviewThemeChoices,formMatch:reviewFormMatch,carrierChange:reviewCarrierChange,topicStocks:reviewTopicStocks})'
);
const model = {themes:[{name:'量子科技',count:10,previous:1},{name:'华为概念',count:6,previous:null}],
    fact:{complete:false,strength:[{name:'芯片',strength:4205}]}};

test('the picker opens an existing canonical theme when searching by its explicit alias', () => {
    const result = choices(model,new Map([['华为国产算力',{}]]),
        {mainline:'华为国产算力',alias:'华为概念'},'华为概念');
    assert.equal(result.length,1);
    assert.equal(result[0].name,'华为国产算力');
    assert.equal(result[0].existing,true);
    assert.equal(result[0].market.previous,null);
    const unrelated = choices(model,new Map([['华为国产算力',{}]]),{},'华为概念');
    assert.equal(unrelated[0].existing,false);
});

test('ranked closing candidates precede strength and lookup does not invent unknown values', () => {
    const result = choices(model,new Map(),{},'');
    assert.equal(result.map(row=>row.name).join('、'),'量子科技、华为概念、芯片');
    assert.equal(result[2].strength,4205);
    assert.equal(result[2].market,undefined);
    assert.equal(choices({themes:[],fact:{}},new Map(),{},'自定义题材').length,0);
});

test('adding an existing earning form selects its original editor', () => {
    const rows = [{form:'大容量趋势'},{form:'连板接力'}];
    assert.equal(formMatch(rows,' 大容量趋势 '),rows[0]);
    assert.equal(formMatch(rows,'300 弹性'),undefined);
});

test('selecting a linked mainline carrier retains the exact market theme for future source lookup', () => {
    const focus = {mainline:'华为国产算力',alias:'华为概念'};
    assert.equal(carrierChange(['算力'],focus,focus.mainline,true).join('、'),'算力、华为概念');
    assert.equal(carrierChange(['华为概念','算力'],focus,focus.mainline,false).join('、'),'算力');
    assert.equal(carrierChange(['华为国产算力','算力'],focus,focus.mainline,true).join('、'),'算力、华为国产算力');
    assert.equal(carrierChange(['算力'],focus,'芯片',true).join('、'),'算力、芯片');
});

test('representatives are deduplicated across daily forms only', () => {
    const trend = {code:'600410',name:'旧称',identity:'龙头'};
    const rally = {code:'600410',name:'',identity:'中军'};
    const other = {code:'000158',name:'常山北明'};
    const topic = {groups:[{row:{stocks:[trend,other]}},{row:{stocks:[rally]}}]};
    const stocks = topicStocks(topic);
    assert.equal(stocks.size,2);
    assert.equal(stocks.get('600410').stock.name,'旧称');
    assert.deepEqual(Array.from(stocks.get('600410').members,m=>m.stock),[trend,rally]);
    assert.deepEqual(Array.from(stocks.get('000158').members,m=>m.stock),[other]);
});

test('blank inline rows stay distinct and a stock cannot be saved with only an identity', async () => {
    const rows = runInNewContext(read('review_focus.js')+'\nreviewStockRow');
    const first = {code:'',name:''}, second = {code:'',name:''};
    assert.equal(topicStocks({groups:[{row:{stocks:[first,second]}}]}).size,2);
    assert.equal(await rows.resolve(first,'2026-12-01'),null);
    second.identity = '容量核心';
    await assert.rejects(rows.resolve(second,'2026-12-01'),/请填写股票/);
});

test('editing an inline row resolves exact codes and rejects ambiguous names before save', async () => {
    const hits = [{code:'600410',name:'测试名'},{code:'000158',name:'测试名'}];
    const rows = runInNewContext(read('review_focus.js')+'\nreviewStockRow',{api:async()=>hits});
    const stock = {code:'688629',name:'XD旧称'};
    assert.equal((await rows.resolve(stock,'2026-12-01')).name,'XD旧称');
    rows.setValue(stock,'600410');
    assert.equal((await rows.resolve(stock,'2026-12-01')).name,'测试名');
    rows.setValue(stock,'测试名');
    await assert.rejects(rows.resolve(stock,'2026-12-01'),/无法唯一匹配/);
    rows.setValue(stock,'');
    await assert.rejects(rows.resolve(stock,'2026-12-01'),/移除这一行/);
});
