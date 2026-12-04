const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function setup(){
 const a={name:'煤炭',code:'801080'}, b={name:'芯片',code:'801001'};
 const D={date:'2026-12-04',capturedAt:'2026-12-04T09:33',boards:[a,b],trends:{}};
 const elements=new Map(),pending=[];
 let update;
 function $(key){
  if(!elements.has(key))elements.set(key,{close(){this.open=false},showModal(){this.open=true}});
  return elements.get(key);
 }
 const context=vm.createContext({
  D,$,state:{theme:'全市场'},document:{addEventListener(){}},window:{}, AbortSignal,
  clearTimeout(){update=null}, setTimeout(fn){update=fn},renderTrend(){picker.series()},
  esc:String,pct:String,color:()=>'',fetch:()=>new Promise(resolve=>pending.push(resolve))
 });
 const picker=vm.runInContext(['intraday-chart','sector-picker'].map(file=>
   fs.readFileSync(__dirname+'/'+file+'.js','utf8')).join('\n')+'\nsectorPicker',context);
 const select=board=>{
  $('[data-open-sectors]').onclick();
  $('[data-sector-list]').onchange({target:{checked:true,dataset:{sectorCode:board.code}}});
  $('[data-sector-apply]').onclick();
  return update();
 };
 const reply=(i,board,price,day=D.date)=>pending[i]({ok:true,json:async()=>({
  day,expected:'09:33',items:{[board.code]:{status:'ready',raw:{preclose_px:10,trend:[['09:33',price]]}}}
 })});
 return {a,b,D,$,picker,select,reply};
}

test('late result after changing selection does not replace the new comparison',async()=>{
 const {a,b,$,picker,select,reply}=setup();
 const first=select(a);
 $('[data-sector-auto]').onclick();
 assert.equal(picker.series(),null);
 const second=select(b);
 reply(1,b,20);
 await second;
 reply(0,a,8);
 await first;
 assert.equal(picker.series()[0].id,b.code);
 assert.equal(picker.series()[0].points.get(3),100);
});

test('new trading day keeps selection but rejects the old pending quote',async()=>{
 const {a,D,picker,select,reply}=setup();
 const first=select(a), previous=D.date;
 D.date='2026-12-07';
 picker.series();
 reply(0,a,20,previous);
 await first;
 assert.equal(picker.series()[0].points.size,0);
 assert.equal(picker.series()[0].hint,'补取中');
 D.boards=[{name:'芯片',code:'801001'}];
 assert.equal(picker.series()[0].hint,'未上榜');
});
