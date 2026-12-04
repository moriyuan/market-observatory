const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');

function setup(directions=[]){
    const dom={}, $=id=>dom[id]??={addEventListener(){},querySelectorAll:()=>[]};
    const ctx={$,ResizeObserver:class{observe(){}},readOnly:false,safe:s=>String(s??''),num:n=>n??'—',
        dailyReview:{names:()=>directions,mount(){}}, judgmentChoices:{values:()=>[],stateOptions:(_,s)=>s||''}};
    const editor=vm.runInNewContext(fs.readFileSync(__dirname+'/review_cycle.js','utf8')+'\ncycleTimeline.editor',ctx);
    const node={carriers:['数字经济','芯片','算力'],theme_states:{芯片:'回流',数字经济:'延续',手填:'分歧'}};
    const model={fact:{complete:true,strength:[{name:'数字经济',rank:1,strength:5520},{name:'芯片',rank:2,strength:4205}]},
        themes:[{name:'量子科技',count:10,previous:1},{name:'华为概念',count:6,previous:10},{name:'芯片',count:4,previous:7}],
        calendar:{prior:{carriers:['算力','机器人概念']}},nodeDays:['prior']};
    return {model,node,$,render:()=>{editor(model,node);return $('themeStates').innerHTML}};
}

test('saved names lead once in journal order, similar candidates stay separate with original rank',()=>{
    const {render}=setup(['华为国产算力','芯片','芯片','网安量子科技']);
    const html=render();
    assert.deepEqual([...html.matchAll(/data-state-for="([^"]+)"/g)].map(m=>m[1]),
        ['华为国产算力','芯片','网安量子科技','量子科技','华为概念','数字经济','算力','机器人概念','手填']);
    assert.match(html,/03<\/span>芯片/);
    assert.match(html,/<b>4<\/b> \/ 7 只/);
});

test('judgment uses mainline order, keeps strength and saved choices once',()=>{
    const {model,node,render}=setup();
    const saved=JSON.stringify([model,node]),html=render();
    assert.deepEqual([...html.matchAll(/data-state-for="([^"]+)"/g)].map(m=>m[1]),
        ['量子科技','华为概念','芯片','数字经济','算力','机器人概念','手填']);
    assert.match(html,/<b>10<\/b> \/ 1 只/);
    assert.match(html,/强度 4205 · #2/);
    assert.match(html,/芯片节点载体" checked/);
    assert.match(html,/data-state-for="芯片" title="回流"/);
    assert.doesNotMatch(html,/量子科技节点载体" checked/);
    assert.equal(JSON.stringify([model,node]),saved);
});

test('switching to incomplete or empty mainlines does not reuse prior ranks or replace unknowns with zero',()=>{
    const {model,render,$}=setup();
    render();
    model.fact={complete:false};
    model.themes=[{name:'乙',count:2,previous:null},{name:'甲',count:1,previous:0}];
    const html=render();
    assert.match($('carrierBasis').textContent,/暂列/);
    assert.match(html,/<b>2<\/b> \/ — 只/);
    assert.match(html,/<b>1<\/b> \/ 0 只/);
    model.themes=[];
    assert.doesNotMatch(render(),/今日主线|量子科技|carrier-rank/);
    assert.match($('carrierBasis').textContent,/待补/);
    assert.match(render(),/数字经济节点载体" checked/);
});
