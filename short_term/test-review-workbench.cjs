const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('node:fs').readFileSync(require('node:path').join(__dirname,'review_workbench.js'),'utf8');
const desk = vm.runInNewContext(source+'\nreviewDesk',{
    safe:String,
    num:(v,unit='')=>v==null?'—':v+unit,
    pct:v=>v==null?'—':v+'%',
    cycleDirectionClass:v=>v>0?'cycle-gain':v<0?'cycle-loss':''
});

test('breadth ignores flat stocks and missing counts; real zero is meaningful',()=>{
    const html=desk.breadth({up:60,down:40,flat:300,limit_up:9,broken:1});
    assert.match(html,/--rise:60%/);
    assert.match(html,/90%/);
    assert.match(desk.breadth({up:0,down:10}),/--rise:0%/);
    for (const row of [{up:null,down:10},{up:0,down:0},{}]) {
        assert.doesNotMatch(desk.breadth(row),/--rise:|NaN|Infinity/);
    }
});

test('tier proportions require a verified denominator and signed returns retain direction',()=>{
    assert.match(desk.tier({promoted:1,eligible:4,total:4,median:3}),/--portion:25%.*cycle-gain">\+3%/);
    const partial = desk.tier({promoted:4,eligible:4,total:20});
    assert.doesNotMatch(partial,/--portion:/);
    assert.match(partial,/待核验 16 只/);
    assert.doesNotMatch(desk.tier({promoted:0,eligible:0}),/--portion:|NaN/);
    assert.equal(desk.move(-3),'-3%');
    assert.equal(desk.move(null),'—');
});

test('rankings retain input order and do not infer shares or feedback for incomplete pools',()=>{
    const html=desk.ranking([{name:'甲',count:10,leaders:[]},{name:'乙',count:8,leaders:[]}]);
    assert.ok(html.indexOf('甲')<html.indexOf('乙'));
    assert.match(html,/--portion:80%/);
    assert.doesNotMatch(html,/个百分点|NaN|undefined/);
    assert.match(desk.ranking([]),/待补/);
});
