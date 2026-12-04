const test = require('node:test');
const assert = require('node:assert/strict');
const source = require('node:fs').readFileSync(__dirname + '/review_daily.js','utf8');
const group = require('node:vm').runInNewContext(source.split('const dailyReview =')[0]+'\ndailyThemes');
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
        dailyThemes:group, safe: String, reviewText:{render:(obj,key) => obj[key] || ''},
        StockPoolSort:{pool:() => ({rows:rows => rows})}
    });
    const n = {carriers:['华为概念'],theme_states:{华为概念:'回流',芯片:'延续'}};
    const j = {groups:['趋势','连板'].map(form => ({theme:'华为国产算力',state:'回流',form}))};
    const html = summary(j,'day',n);
    assert.match(html,/华为国产算力.*回流.*趋势.*连板/);
    assert.doesNotMatch(html,/跟踪题材|华为概念|芯片/);
    assert.doesNotMatch(summary({},'cycle',n),/daily-watch|华为概念|芯片/);
    assert.match(summary(j,'history',n,{showTracked:true}),/跟踪题材.*华为概念.*回流.*芯片.*延续/);
});
