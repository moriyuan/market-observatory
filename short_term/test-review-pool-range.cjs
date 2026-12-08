const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function controls() {
    const days = ['2026-11-26','2026-11-27','2026-11-30','2026-12-01'];
    const elements = {};
    const $ = id => elements[id] ||= {
        setAttribute(k,v) { this[k] = v; }, focus() {}, querySelector() { return null; }
    };
    const data = {rangeDays:days, day:days[3], members:[{}], nodeDays:[days[1]],
        archives:[{start:days[1], phase_nodes:[{day:days[1]},{day:days[2]},{day:'2026-12-02'}]}]};
    const calls = [];
    const ui = vm.runInNewContext(fs.readFileSync(__dirname+'/review_pool_range.js','utf8')+'; poolRange',
        {data, $, key:'preview', poolClosed:()=>true, readOnly:false, refillActive:false,
            refillPool:()=>calls.push(ui.render())});
    ui.render();
    return {ui, $, days, data, calls};
}

test('a single date selector defaults to the node and resets on observation change', () => {
    const {ui,$,days,data} = controls();
    const html = fs.readFileSync(__dirname+'/review.html','utf8').split('class="range-bar"')[1].split('<form')[0];
    assert.equal(html.match(/<button\b/g).length,1);
    assert.match(html,/自选日期/);
    assert.equal(ui.current.begin,days[1]);
    $('rangeCustom').onclick();
    $('rangeBegin').value=days[2];
    $('rangeEditor').onsubmit({preventDefault(){}});
    assert.equal(ui.current.begin,days[2]);
    assert.equal($('rangeDates').textContent,days[2]+' → '+days[3]);
    data.day=days[1];
    ui.render();
    assert.equal(ui.current.mode,'Node');
    assert.equal(ui.current.end,days[1]);
});

test('only applying a valid range changes the selection and requests prices', () => {
    const {ui,$,days,calls} = controls();
    const submit = () => $('rangeEditor').onsubmit({preventDefault(){}});
    $('rangeCustom').onclick();
    $('rangeBegin').value=days[0];
    $('rangeEnd').value='2026-11-29';
    submit();
    assert.equal(calls.length,0);
    assert.equal(ui.current.mode,'Node');
    assert.match($('rangeError').textContent,/交易日/);
    $('rangeEnd').value=days[2];
    submit();
    assert.equal(calls.length,1);
    assert.equal(ui.current.mode,'Custom');
    assert.equal($('rangePrior').hidden,false);
    assert.match($('rangePrior').textContent,/跨节点回看/);
    assert.equal(ui.render(),calls[0]);
    $('rangeCustom').onclick();
    $('rangeBegin').value=days[1];
    $('rangeEnd').value=days[3];
    submit();
    assert.equal(ui.current.mode,'Node');
    assert.equal(ui.current.begin,days[1]);
    assert.equal(ui.current.end,days[3]);
    assert.equal($('rangePrior').hidden,true);
});

test('both endpoints can predate the node; refreshed limits keep the draft intact', () => {
    const {ui,$,days,data,calls} = controls();
    data.rangeDays = days.slice(1);
    $('rangeCustom').onclick();
    assert.match($('rangePoolDay').textContent,/节点前暂无归档/);
    $('rangeEnd').value=days[0];
    data.rangeDays=['2026-11-23', ...days];
    ui.render();
    for (const id of ['rangeBegin','rangeEnd']) {
        assert.equal($(id).min,'2026-11-23');
        assert.equal($(id).max,data.day);
    }
    assert.match($('rangePoolDay').textContent,/起止日均可早于节点.*2026-11-27/);
    assert.equal($('rangeEnd').value,days[0]);
    $('rangeBegin').value='2026-11-23';
    $('rangeEditor').onsubmit({preventDefault(){}});
    assert.equal(calls.length,1);
    assert.equal(ui.current.end,days[0]);
    assert.equal(data.nodeDays[0],days[1]);
    assert.match($('rangePrior').textContent,/节点前回看.*2026-11-27/);
});

test('historical observation can track its node pool through a later archived close', () => {
    const {ui,$,days,data,calls} = controls();
    data.day = days[2];
    ui.render();
    $('rangeCustom').onclick();
    assert.equal($('rangeEnd').max,days[3]);
    $('rangeEnd').value = days[3];
    $('rangeEditor').onsubmit({preventDefault(){}});
    assert.equal(calls.length,1);
    assert.equal(ui.current.mode,'Custom');
    assert.equal(ui.current.end,days[3]);
    assert.equal(data.day,days[2]);
    assert.match($('rangePrior').textContent,/其余涨幅截至 2026-11-30/);
});
