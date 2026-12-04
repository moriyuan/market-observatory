const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source=fs.readFileSync(__dirname+'/intraday-chart.js','utf8');
const ctx=vm.createContext({D:{},state:{theme:'全市场'},$:()=>({})});
vm.runInContext(source,ctx);
const {sessionIndex,sectorClock,sectorPoints,sectorLine,poolEvents}=ctx;

test('intraday scale separates both sides of lunch and never plots auction quotes',()=>{
  for(let i=0;i<=241;i++) assert.equal(sessionIndex(sectorClock(i)),i);
  assert.equal(sessionIndex('11:30'),120);
  assert.equal(sessionIndex('13:00'),121);
  for(const invalid of [null,'09:25','12:30','14:61','15:01']) assert.equal(sessionIndex(invalid),null);
});

test('missing prices, lunch and missing minutes never form a continuous line',()=>{
  const trend=[['11:29',108],['11:30',100],['13:00',95],['13:01',0],['13:02',90],null];
  const points=sectorPoints({trend,preclose_px:100});
  assert.equal(points.size,4);
  assert.equal(points.get(120),0);
  assert.ok(Math.abs(points.get(121)+5)<1e-8);
  assert.equal(sectorLine(points,n=>n,n=>n).match(/M/g).length,3);
  assert.equal(sectorPoints({trend,preclose_px:0}).size,0);
});

test('limit times group by minute and never exceed the plotted window',()=>{
  const stocks=['09:25:00','09:31:10','09:31:50','13:01:00',null].map(limit_time=>({limit_time}));
  const events=poolEvents(stocks,120);
  assert.equal(events.size,1);
  assert.equal(events.get(1).length,2);
  assert.equal(events.get(1)[0],stocks[1]);
});

test('a next-minute provisional label cannot outrun either clock',()=>{
  const {completedPoints,D}=ctx;
  D.date='2026-12-04';
  D.capturedAt='2026-12-04T13:29:08+08:00';
  const raw={preclose_px:100,day:'20261204',trend:[['13:28',101],['13:29',102],['13:30',103]],
    time:Date.parse('2026-12-04T13:29:03+08:00')/1000};
  assert.equal(completedPoints(raw).size,2);
  D.capturedAt='2026-12-04T13:35:01+08:00';
  assert.equal(completedPoints(raw).size,2);
  assert.equal(completedPoints({...raw,source_time:'2026-12-04T13:28:58+08:00'}).size,1);
  assert.equal(completedPoints({...raw,day:'20261203'}).size,0);
});

test('change is in percentage points and cannot bridge missing minutes or lunch',()=>{
  const p=new Map([[0,1],[1,1.23],[3,2],[120,1],[121,2],[122,1.9]]);
  const {minuteDelta,commonMinute}=ctx;
  assert.equal(minuteDelta(p,1),0.23);
  assert.equal(minuteDelta(p,122),-0.1);
  for(const i of [0,2,3,121])assert.equal(minuteDelta(p,i),null);
  assert.equal(commonMinute([{points:p},{points:new Map([[120,1],[123,2]])}]),120);
  assert.equal(commonMinute([{points:p},{points:new Map()}]),null);
});
