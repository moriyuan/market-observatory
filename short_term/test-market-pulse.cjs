const test=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
function setup() {
 const dom={}, timers={}, listeners={};
 const $=s=>dom[s]||=( {querySelector:$,addEventListener(){},hidden:true} );
 const D={date:'2026-12-04'},document={hidden:false,addEventListener:(n,fn)=>listeners[n]=fn};
 let tick;
 const queue=[];
 const ctx=vm.createContext({D,document,$,URLSearchParams,AbortSignal,chart:$('chart'),
   renderTrend(){},esc:String,sessionIndex:()=>4,clearTimeout(){},
   setTimeout(fn,ms){if(fn.name==='poll')tick=fn;else timers[ms]=fn},
   fetch:()=>new Promise(resolve=>queue.push(resolve))});
 const monitor=vm.runInContext(fs.readFileSync(__dirname+'/market-pulse.js','utf8')+'\nmarketPulse',ctx);
 monitor.checkDay();
 function reply(events,revision,day=D.date) {
   queue.shift()({ok:true,json:async()=>({events,revision,day,status:'ok'})});
 }
 return {D,$,monitor,timers,document,listeners,reply,run:()=>tick()};
}
const wave=id=>({id,scan:{total:12},start:601,signals:{sh000001:{name:'上证指数',start:601,first:.3,confirmed:602}}});

test('new realtime event announces once, backfill and updates stay silent',async()=>{
 const s=setup();
 async function send(events,rev){const run=s.run();s.reply(events,rev);await run}
 const alert=s.$('[data-pulse-alert]');
 await send([wave('a')],1);
 assert.equal(alert.hidden,true);
 await send([wave('b'),wave('a')],2);
 assert.equal(alert.hidden,false);
 s.timers[8000]();
 await send([wave('b'),wave('a')],3);
 assert.equal(alert.hidden,true);
 await send([{...wave('c'),replay:true}],4);
 assert.equal(alert.hidden,true);
 assert.match(s.monitor.markers(()=>50,10,0,120),/data-event="c"/);
});

test('old day responses never redraw an alert or place an old marker',async()=>{
 const s=setup(), day=s.D.date;
 const pending=s.run();
 s.D.date='2026-12-07';
 s.monitor.checkDay();
 s.reply([wave('yesterday')],9,day);
 await pending;
 assert.equal(s.monitor.markers(()=>30,8,0,120),'');
 assert.equal(s.$('[data-pulse-bar]').hidden,true);
});
