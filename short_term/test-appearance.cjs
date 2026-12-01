const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function page(initial, denied = false) {
    const document = new EventTarget();
    const window = new EventTarget();
    document.documentElement = {dataset:{}};
    const buttons = ['dark','light'].map(name => ({
        dataset:{setAppearance:name},
        setAttribute(key,value) { this[key] = value; }
    }));
    document.querySelectorAll = () => buttons;
    let preference = initial;
    const localStorage = {
        getItem() { if (denied === true) throw Error('storage denied'); return preference; },
        setItem(key, value) { if (denied) throw Error('storage denied'); preference = value; }
    };
    class CustomEvent extends Event {
        constructor(name, options) { super(name); this.detail=options.detail; }
    }
    const changes = [];
    window.addEventListener('observatory-themechange', e => changes.push(e.detail.appearance));
    const script = fs.readFileSync(path.join(__dirname,'appearance.js'),'utf8');
    vm.runInNewContext(script,{document,window,localStorage,CustomEvent});
    return {window,doc:document,buttons,changes,read:()=>preference,
        setOutside(value){preference=value;window.dispatchEvent(Object.assign(new Event('storage'),{key:'observatory-appearance'}));}};
}

test('reads the stored theme before painting and reflects cross-tab changes', () => {
    const p=page('light');
    assert.equal(p.doc.documentElement.dataset.appearance,'light');
    assert.equal(p.buttons[1]['aria-pressed'],'true');
    p.window.observatoryAppearance.apply('dark');
    assert.equal(p.read(),'dark');
    p.setOutside('light');
    p.setOutside('light');
    assert.deepEqual(p.changes,['light','dark','light']);
    p.setOutside(null);
    assert.equal(p.buttons[0]['aria-pressed'],'true');
});

test('storage denial leaves the current page and its navigation controls usable', () => {
    const p=page(null,true);
    p.window.observatoryAppearance.apply('light');
    p.window.dispatchEvent(new Event('pageshow'));
    assert.equal(p.doc.documentElement.dataset.appearance,'light');
    assert.equal(p.buttons[1]['aria-pressed'],'true');
    assert.equal(p.read(),null);
});

test('a full storage quota preserves the in-memory choice on page restoration', () => {
    const p=page('dark','writes-only');
    p.window.observatoryAppearance.apply('light');
    p.window.dispatchEvent(new Event('pageshow'));
    assert.equal(p.doc.documentElement.dataset.appearance,'light');
    assert.equal(p.read(),'dark');
});
