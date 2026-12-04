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
