const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('node:fs').readFileSync(require('node:path').join(__dirname,'review_phases.js'),'utf8');
const phases = vm.runInNewContext(source+'\ncyclePhases', {safe:String});
const archive = {
    phase_nodes:[{day:'2026-11-27'}, {day:'2026-12-01'}, {day:'2026-12-03'}],
    phases:[{start:'2026-11-27'}, {start:'2026-12-01'}, {start:'2026-12-03'}],
    days:['2026-11-27','2026-11-30','2026-12-02'].map(day=>({day})), end:'2026-12-03'
};

test('missing boundary cards never move the node to a later quoted day', () => {
    const html = phases.legend(archive,true);
    assert.deepEqual([...html.matchAll(/data-target-day="([^"]+)"/g)].map(m=>m[1]),
        ['2026-11-27']);
    assert.match(html, /日卡待补/);
    assert.deepEqual([...html.matchAll(/grid-column:(\d+) \/ span (\d+)/g)].map(m=>m.slice(1)),
        [['1','2'],['3','1']]);
    assert.ok(!html.includes('span 0')); // A stage without dated cards has no visual width.
});

test('historical phase legends do not require cards or add interactive controls', () => {
    const html = phases.legend({phases:archive.phases,phase_end:'2026-11-30'});
    assert.match(html, /11\/27 – 11\/30/);
    assert.doesNotMatch(html, /<button|第二阶段/);
    assert.match(phases.legend({},true), /未划分/);
});
