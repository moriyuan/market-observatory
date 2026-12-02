'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, 'stock-pool-sort.js'), 'utf8');
function fixture() {
    return vm.runInNewContext(source + '\nStockPoolSort', {document: new EventTarget()});
}
const codes = rows => Array.from(rows, row => row.code);

test('both directions use raw returns and keep zero, ties and missing quotes distinct', () => {
    const pool = fixture().pool('members', 'change');
    const rows = [null, 2.003, 0, NaN, -6, 2.004, Infinity, 2.003].map((change,i) => ({
        code: String(8-i), change
    }));
    assert.deepEqual(codes(pool.rows(rows)), ['3','1','7','6','4','2','5','8']);
    pool.set('change','ascending');
    assert.deepEqual(codes(pool.rows(rows)), ['4','6','1','7','3','2','5','8']);
    assert.deepEqual(codes(rows), ['8','7','6','5','4','3','2','1']);
});

test('board selections and different return periods have independent view state', () => {
    const sort = fixture(), a = sort.pool('net-first'), b = sort.pool('net-second');
    const rows = [{code:'B',today:1,ten:8},{code:'A',today:3,ten:-1}];
    a.set('today');
    assert.deepEqual(codes(a.rows(rows)), ['A','B']);
    assert.equal(b.rows(rows), rows);
    a.set('ten');
    assert.deepEqual(codes(a.rows(rows)), ['B','A']);
    assert.match(a.header('ten','10日涨幅'), /aria-sort="descending"/);
    assert.match(a.header('today','今日涨幅'), /aria-sort="none"/);
    assert.equal(sort.pool('net-first'), a);
    a.set(a.initialField);
    assert.equal(a.rows(rows), rows);
});
