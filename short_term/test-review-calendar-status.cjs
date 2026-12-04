const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = name => fs.readFileSync(path.join(__dirname, name), 'utf8');
const reading = read('review_reading.js');
const calendar = read('review.js');
const source = reading.slice(reading.indexOf('function calendarStatus'), reading.indexOf('const judgmentView')) +
    calendar.slice(calendar.indexOf('function drawCalendar()'), calendar.indexOf('function moveMonth('));

test('calendar shows submitted states and preserves node badges and full accessible labels', () => {
    const elements = {};
    const $ = id => elements[id] ||= {innerHTML:'', textContent:''};
    class FixedDate extends Date {
        constructor(...args) { super(...(args.length ? args : ['2026-12-04T12:00:00+08:00'])); }
    }
    const env = {
        $, Date:FixedDate, month:'2026-12', readOnly:false,
        safe: value => String(value ?? '').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),
        data:{day:'2026-12-02', archives:[], sessions:['2026-12-01','2026-12-02','2026-12-03'],
            days:['2026-12-01','2026-12-02','2026-12-03'], calendar:{
                '2026-12-01':{confirmed:true,tags:['主升','高潮'],carriers:['芯片']},
                '2026-12-02':{confirmed:true,tags:['高位震荡'],carriers:['化工']},
                '2026-12-03':{confirmed:false,tags:['退潮']}
            }},
        calendarCycleLookup: () => day => day === '2026-12-01' ? {start:day,end:'2026-12-03',tone:'#ddeeff'} : null,
        cycleBoundary:{info:(cycle,day) => cycle ? {level:1,title:'节点 · 周期起点'} : {level:0,title:'普通日'},
            badge: node => node.level ? '<b>节点</b>' : ''}
    };
    vm.runInNewContext(source + '\ndrawCalendar()', env);
    const cell = day => elements.calendar.innerHTML.match(new RegExp('<button data-day="'+day+'"[^]*?</button>'))[0];
    assert.match(cell('2026-12-01'), /主升.*calendar-status-more">\+1/);
    assert.match(cell('2026-12-01'), /aria-label="[^"]*主升 · 高潮/);
    assert.match(cell('2026-12-01'), /<b>节点<\/b>/);
    assert.match(cell('2026-12-02'), /calendar-status"><span>高位震荡<\/span>/);
    assert.doesNotMatch(cell('2026-12-02'), /calendar-status"><span>化工/);
    assert.doesNotMatch(cell('2026-12-03'), /退潮/);
});
