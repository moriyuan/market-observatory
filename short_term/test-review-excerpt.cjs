const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');

const scripts = ['review_text.js','review_journal.js'].map(f => readFileSync(__dirname + '/' + f, 'utf8'));
const key = 'cycle-2026-12-02-2026-12-04';
function mount() {
    const events = {};
    const document = {addEventListener(name, callback) {events[name] = callback;}};
    const journal = runInNewContext(scripts.join('\n') + '\nreviewJournal', {
        $: () => ({addEventListener() {}}), document, window:{addEventListener() {}},
        dailyThemes:() => new Map(), safe:s => String(s).replaceAll('<','&lt;'),
        ResizeObserver:class {
            constructor(fn) {events.resize = fn;}
            observe() {}
            disconnect() {}
        }
    });
    return {events, journal, render:(j,scope = key) => journal.summary(j,scope,{})};
}
function first(html) {
    return /class="note-first">([\s\S]+?)<\/span><button/.exec(html)?.[1];
}

test('first sentence retains decimals, repeated punctuation and closing quotes', () => {
    const {render} = mount();
    for (const sentence of ['「涨3.60%，仍有分歧！？」','“Not yet...”','等一等……','跌0.5%.','Watch!','冲高？','横盘。']) {
        const html = render({market:'\n \n' + sentence + '等待确认'});
        assert.equal(first(html),sentence);
        assert.match(html,/ data-more/);
    }
    assert.equal(first(render({market:' \r\n观望，等回流\r\n次日'})),'观望，等回流');
});

test('range clipping uses code point offsets and leaves original text and styles intact', () => {
    const {render} = mount();
    const record = {market:' \n📈<强。余下', formats:{market:[
        {start:0,end:3,bold:true},{start:3,end:7,color:'red'}
    ]}};
    const original = structuredClone(record);
    const html = render(record);
    assert.equal(first(html),'<b>📈</b><span style="color:var(--note-red)">&lt;强。</span>');
    assert.ok(html.includes('<b> \n📈</b><span style="color:var(--note-red)">&lt;强。余</span>下'));
    assert.deepEqual(record,original);
});

test('both cycle sections use excerpts, while single short sentences need no toggle', () => {
    const {render} = mount();
    for (const scope of ['judgment-day','version-day-1']) {
        const html = render({market:'确认。观望。',profit:'回流。继续。'},scope);
        assert.doesNotMatch(html,/note-preview/);
        assert.match(html,/确认。观望。/);
        assert.match(html,/回流。继续。/);
    }
    const html = render({market:'无分歧！ \n',profit:'回流。继续。'});
    assert.equal(first(html),'无分歧！');
    assert.equal((html.match(/ data-more/g) || []).length,1);
    assert.match(html,/note-first">回流。<\/span><button[^>]+赚钱效应体现/);
    assert.match(html,/class="note-full">回流。继续。 <button[^>]+aria-label="收起 2026-12-04 赚钱效应体现">收起/);
    assert.match(render({market:'横盘。继续观望。'}),/class="note-full">横盘。继续观望。 <button[^>]+>收起/);
    for (const market of ['', ' \n', undefined]) assert.doesNotMatch(render({market,profit:market}),/note-preview/);
});

function noteCard(field = 'market') {
    const attrs = new Set();
    const archive = {dataset:{reading:'compare'}};
    const note = {
        dataset:{noteKey:key+'-'+field},
        toggleAttribute(name,on = !attrs.has(name)) {
            on ? attrs.add(name) : attrs.delete(name);
            return on;
        },
        closest:() => archive,
        querySelector:selector => ({focus(options) {note.focused = {selector,...options};}})
    };
    const press = (events, expanded) => events.click({target:{closest:() => ({
        closest:() => note, getAttribute:() => String(expanded)
    })}});
    return {archive, attrs, note, press};
}
test('compare and full mode keep each section independently open or closed', () => {
    const {render,events} = mount(), {note,press,archive} = noteCard();
    const j = {market:'早盘。午后。',profit:'回流。高位震荡。'};
    assert.match(render(j),/button type="button".*aria-controls="cycle-2026-12-02-2026-12-04-market".*aria-expanded="false"/);
    press(events,false);
    assert.match(render(j),/-market" data-more data-open/);
    assert.doesNotMatch(render(j),/-profit" data-more data-open/);
    assert.equal(note.focused.selector,'h4 .note-toggle');
    assert.doesNotMatch(render(j,'cycle-2026-12-02-2026-12-03'),/ data-open/);
    assert.doesNotMatch(render(j,'cycle-2026-12-03-2026-12-04'),/ data-open/);
    archive.dataset.reading='full';
    press(events,true);
    assert.match(render(j),/-market" data-more data-open data-closed/);
    assert.doesNotMatch(render(j),/-profit" data-more data-closed/);
    assert.equal(note.focused.selector,'.note-preview .note-toggle');
    assert.equal(note.focused.preventScroll,false);
    press(events,false);
    assert.doesNotMatch(render(j),/ data-closed/);
    archive.dataset.reading='compare';
    press(events,true);
    assert.doesNotMatch(render(j),/ data-open/);
});

test('a single sentence can be expanded only while its layout exceeds three lines', () => {
    const {events,journal} = mount(), {note,attrs} = noteCard();
    const first = {style:{},scrollHeight:96,clientHeight:72};
    const target = {parentElement:note,firstElementChild:first,clientWidth:300};
    journal.observeCards?.({querySelectorAll:() => [target]});
    events.resize?.([{target}]);
    assert.ok(attrs.has('data-more'));
    first.scrollHeight = first.clientHeight;
    events.resize([{target}]);
    assert.ok(!attrs.has('data-more'));
});
