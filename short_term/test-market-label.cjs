const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');

const marketLabel = runInNewContext(readFileSync(__dirname + '/market-label.js','utf8') + '\nmarketLabel');
test('display provider labels generically and preserve data coverage and warnings', () => {
    assert.equal(marketLabel('开盘啦公开接口'),'行情快照');
    assert.equal(marketLabel('开盘啦区间榜，复权口径未披露'),'区间榜，复权口径未披露');
    assert.equal(marketLabel('开盘啦历史涨停委买榜内有成交和开幅 12 只'),'历史涨停委买榜内有成交和开幅 12 只');
    assert.equal(marketLabel('腾讯财经、开盘啦竞价榜'),'腾讯财经、竞价榜');
    assert.equal(marketLabel('开盘啦连接暂时失败'),'连接暂时失败');
    assert.equal(marketLabel(null),'');
});
