'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname,'review_charts.js'),'utf8');

function fixture() {
    const document = new EventTarget(), window = new EventTarget();
    document.hidden = false;
    document.getElementById = () => ({src:'https://example.org/review/assets/chart.js'});
    const calls = [], applied = [], messages = [];
    let wake;
    window.observatoryWake = {subscribe(fn) {wake=fn;}};
    window.documentPictureInPicture = {};
    const context = vm.createContext({
        document,window,navigator:{onLine:true},URL,AbortController,clearTimeout,
        setTimeout:(fn,delay) => setTimeout(fn,delay).unref(), setInterval() {},
        fetch(url,{signal}) {
            // Even when a frozen request completes after cancellation, its
            // promise must not publish data or release a newer request.
            return new Promise((resolve,reject) => calls.push({
                signal, reject, finish(version) {resolve({ok:true,json:async()=>({day:'2026-12-01',version})});}
            }));
        }
    });
    vm.runInContext(source,context);
    context.watchReviewPublication(()=>({ticket:1,day:'2026-12-01',pin:null,version:'initial'}),
        async pub=>{applied.push(pub.version);},text=>messages.push(text));
    return {document,window,calls,applied,messages,wake};
}

test('superseded freeze and offline requests cannot release or overwrite current work', async () => {
    const f=fixture();
    const before=f.wake('focus');
    f.document.hidden=true;
    f.document.dispatchEvent(new Event('visibilitychange'));
    assert.equal(f.calls[0].signal.aborted,true);
    f.document.hidden=false;
    const resumed=f.wake('resume');
    assert.equal(f.calls.length,2);
    f.calls[0].finish('obsolete');
    await before;
    await f.wake('focus');
    assert.equal(f.calls.length,2);
    f.window.dispatchEvent(new Event('offline'));
    assert.equal(f.calls[1].signal.aborted,true);
    const online=f.wake('online');
    f.calls[1].reject(Error('late failure'));
    await resumed;
    assert.equal(f.calls.length,3);
    f.calls[2].finish('fresh');
    await online;
    assert.deepEqual(f.applied,['fresh']);
    assert.equal(f.messages.some(text=>text.includes('重试')),false);
});

test('pagehide cancels a request, a visible PiP keeps its active read',async () => {
    const f=fixture();
    const first=f.wake('focus');
    f.window.dispatchEvent(new Event('pagehide'));
    assert.equal(f.calls[0].signal.aborted,true);
    f.calls[0].finish('old');
    await first;
    f.window.documentPictureInPicture.window={closed:false,document:{visibilityState:'visible'}};
    const visible=f.wake('pageshow');
    f.document.hidden=true;
    for (const type of ['visibilitychange','freeze']) f.document.dispatchEvent(new Event(type));
    await f.wake('resume');
    assert.equal(f.calls[1].signal.aborted,false);
    assert.equal(f.calls.length,2);
    f.calls[1].finish('pip');
    await visible;
    assert.deepEqual(f.applied,['pip']);
});
