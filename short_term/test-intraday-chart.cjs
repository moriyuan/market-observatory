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
