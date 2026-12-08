const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = ['market-label.js','review_choices.js','review_boundaries.js','review_reading.js'].map(file =>
    require('node:fs').readFileSync(require('node:path').join(__dirname,file),'utf8')).join('\n');

function workspace(submitted=true) {
    const items = new Map();
    function $(id) {
        if (!items.has(id)) items.set(id,{
            value:'', addEventListener() {}, append() {}, setAttribute(name,value) { this[name]=value; },
            showModal() { this.open=true; }, close() { this.open=false; }
        });
        return items.get(id);
    }
    const env = {
        $, window:{}, document:{body:$('body')}, readOnly:false, loading:false, structuredClone,
        safe:v=>String(v ?? ''), resumeFollowing() {}, drawJudgmentEditor() {},
        load(day) {
            env.note={node:{assessment:'旧草稿'}};
            env.data={day, fact:{}, note:{...env.note, rev:9, plan:{confirmed:true},
                published_node:submitted ? {confirmed:true,assessment:'已提交'} : {}}};
        },
        dailyReview:{begin(draft){draft.ui ||= {tab:'dailyNode'};},leave(){},promotionCodes(){return [];},collect(){return {};}},
        reviewJournal:{summary:(j,scope,n)=>[n.assessment,j.market,j.profit].filter(Boolean).join(' ')},
        submitDaily() { throw Error('网络中断'); }
    };
    env.load('2026-11-27');
    const view=vm.runInNewContext(source+'\njudgmentView',env);
    return {env,view,$};
}

test('date action opens the selected review without loading a different day or losing drafts',async () => {
    const {env,view,$}=workspace(false);
    env.load=()=>{throw Error('unexpected reload');};
    view.render();
    assert.equal($('openDaily').textContent,'写复盘');
    await $('openDaily').onclick();
    assert.equal($('judgmentEditor').hidden,false);
    view.changed();
    $('closeJudgment').onclick();
    assert.match($('openDaily')['aria-label'],/草稿/);
    await $('openDaily').onclick();
    $('cancelJudgment').onclick();
    $('closeJudgment').onclick();
    assert.doesNotMatch($('openDaily')['aria-label'],/草稿/);
    env.data.note.journal={market:'旧日评'};
    view.render();
    assert.equal($('openDaily').textContent,'查看复盘');
    await $('openDaily').onclick();
    assert.ok($('judgmentEditor').hidden);
    assert.match($('judgmentDetail').innerHTML,/旧日评/);
});

test('one primary, two secondaries across months, independent of daily judgments', () => {
    const {env}=workspace();
    const boundary=vm.runInContext('cycleBoundary',env);
    const sessions=['2026-11-27','2026-11-30','2026-12-01','2026-12-02'];
    const phases=[0,2,3].map(i => ({start:sessions[i],day:sessions[i],name:'回流'}));
    const lookup=env.calendarCycleLookup([{start:sessions[0],end:sessions[3],phase_nodes:phases}],sessions,sessions[3]);
    const nodes=sessions.map(d=>boundary.info(lookup(d),d));
    assert.deepEqual(nodes.map(n=>n.level),[1,0,2,2]);
    assert.match(nodes[0].title,/兼第一阶段/);
    assert.match(nodes[3].title,/小节点.*第三阶段.*回流/);
    assert.match(boundary.badge(nodes[0],true),/>节点<\/b>/);
    assert.match(boundary.badge(nodes[3],true),/>小节点<\/b>/);
    assert.equal(boundary.badge(nodes[1]),'');
    assert.equal(boundary.info({start:sessions[0],phase_nodes:[]},sessions[0]).title,'节点 · 周期起点');
});

test('calendar pastels remain distinct in long histories and support dark text', () => {
    const {env}=workspace();
    const colors=Array.from({length:6000},(_,i)=>env.calendarPastel(i));
    assert.equal(new Set(colors).size,colors.length);
    for (const hex of colors) {
        assert.match(hex,/^#[0-9a-f]{6}$/);
        const rgb=hex.slice(1).match(/../g).map(c=>parseInt(c,16));
        assert.ok(Math.min(...rgb)>=180 && Math.max(...rgb)>=248);
    }
});

test('calendar colors follow archive bounds across years and ignore non-trading and future dates', () => {
    const {env}=workspace();
    const days=['2026-12-29','2026-12-30','2026-12-31','2027-01-04','2027-01-05','2027-01-06'];
    const cycles=[{start:days[4],end:days[5]}, {start:days[1],end:days[3]}];
    const lookup=env.calendarCycleLookup(cycles,days,days[4]);
    assert.equal(lookup(days[0]),null);
    assert.equal(lookup(days[2]),lookup(days[3]));
    assert.equal(lookup(days[3]).start,days[1]);
    assert.notEqual(lookup(days[4]).tone,lookup(days[3]).tone);
    assert.equal(lookup('2027-01-02'),null);
    assert.equal(lookup(days[5]),null);
    assert.equal(env.calendarCycleLookup([],days,days[4])(days[2]),null);
});

test('new cycles preserve historical tones, and revoked starts rejoin their parent cycle', () => {
    const {env}=workspace();
    const days=['2026-11-27','2026-11-30','2026-12-01','2026-12-02'];
    const lookup=rows=>env.calendarCycleLookup(rows,days,days[3]);
    const first={start:days[0],end:days[1]};
    const second={start:days[2],end:days[3]};
    assert.equal(lookup([first])(days[2]),null);
    assert.equal(lookup([first])(days[1]).tone,lookup([second,first])(days[1]).tone);
    assert.equal(lookup([{...first,end:days[3]}, {...second,status:'起点已撤销'}])(days[2]).start,days[0]);
});

test('a submitted judgment opens for reading even if a draft exists; cancellation leaves it intact',async () => {
    const {env,view,$}=workspace();
    await view.open(env.data.day);
    assert.ok($('judgmentEditor').hidden);
    assert.equal($('beginJudgment').hidden,false);
    assert.match($('judgmentDetail').innerHTML,/已提交/);
    assert.doesNotMatch($('judgmentDetail').innerHTML,/旧草稿/);
    assert.match($('judgmentNotice').textContent,/未提交/);
    $('beginJudgment').onclick();
    assert.equal($('judgmentEditor').hidden,false);
    assert.equal(view.node.assessment,'旧草稿');
    view.node.assessment='手填';
    view.changed();
    $('cancelJudgment').onclick();
    assert.equal(env.note.node.assessment,'旧草稿');
    assert.equal(view.hasDraft(),false);
    assert.ok($('judgmentEditor').hidden);
    assert.match($('judgmentDetail').innerHTML,/已提交/);
    assert.doesNotMatch($('judgmentDetail').innerHTML,/旧草稿/);
});

test('judgment combines submitted moods with node identity without changing saved tags',async () => {
    const {env,view,$}=workspace();
    await view.open(env.data.day);
    env.data.note.published_node = {confirmed:true,tags:['主升','高潮'],assessment:'记录'};
    env.data.emotion_choices = {'主升':'deep-red','高潮':'bright-red'};
    const text = () => $('judgmentDetail').innerHTML.replace(/<[^>]*>/g,'');
    env.data.archives = [];
    view.render();
    assert.match($('judgmentDetail').innerHTML,/周期节点/);
    assert.match(text(),/主升 · 高潮/);
    assert.match($('judgmentDetail').innerHTML,/data-emotion-color="deep-red">主升<\/span> · <span[^>]*data-emotion-color="bright-red">高潮/);
    assert.doesNotMatch($('judgmentDetail').innerHTML,/当日情绪与事件|>普通日</);
    env.data.archives = [{start:env.data.day,end:env.data.day,phase_nodes:[]}];
    view.render();
    assert.match(text(),/主升 · 高潮 · 节点日/);
    assert.deepEqual(env.data.note.published_node.tags,['主升','高潮']);
    env.data.archives = [{start:'2026-11-25',end:env.data.day,phase_nodes:[
        {start:'2026-11-25',day:'2026-11-25'}, {start:env.data.day,day:env.data.day,name:'回流'}
    ]}];
    view.render();
    assert.match(text(),/主升 · 高潮 · 小节点/);
    assert.match($('judgmentDetail').innerHTML,/阶段起点.*回流/);
    env.data.note.published_node.tags=[];
    view.render();
    assert.match($('judgmentDetail').innerHTML,/未填写 · 小节点/);
    env.data.archives = [{start:env.data.day,end:env.data.day,phase_nodes:[]}];
    view.render();
    assert.match($('judgmentDetail').innerHTML,/未填写 · 节点日/);
    env.data.archives=[];
    view.render();
    assert.match($('judgmentDetail').innerHTML,/未填写/);
});

test('a confirmed plan alone still opens for writing, including in embedded hosts with unusable PiP', async () => {
    const {env,view,$}=workspace(false);
    let calls=0;
    env.window.top=env.window;
    env.window.isSecureContext=true;
    env.window.documentPictureInPicture={requestWindow(){calls++;throw Error('blocked');}};
    env.loading=true;
    const ready=view.open('2026-12-01');
    assert.equal($('judgmentDialog').open,true);
    assert.equal(calls,0);
    await ready;
    assert.equal($('judgmentEditor').hidden,false);
    assert.equal(view.node.assessment,'旧草稿');
    view.node.assessment='保留';
    await $('popoutJudgment').onclick();
    assert.equal(calls,1);
    assert.equal($('judgmentDialog').open,true);
    assert.equal(view.node.assessment,'保留');
});

test('legacy confirmed judgments without separate snapshots also open for reading',async () => {
    const {env,view,$}=workspace(false);
    env.load=()=>{env.note.node={confirmed:true,assessment:'历史判断'};};
    await view.open(env.data.day);
    assert.ok($('judgmentEditor').hidden);
    assert.match($('judgmentDetail').innerHTML,/历史判断/);
    assert.equal($('beginJudgment').hidden,false);
});

test('a slow or failed day read cannot reopen a closed editor or expose the previous record',async () => {
    const {env,view,$}=workspace();
    let finish;
    env.load=()=>new Promise(resolve=>{ finish=resolve; });
    const slow=view.open(env.data.day);
    $('closeJudgment').onclick();
    env.load=()=>{throw Error('网络中断');};
    await view.open('2026-12-02');
    finish();
    await slow;
    assert.ok($('judgmentDialog').open);
    assert.ok($('judgmentEditor').hidden);
    assert.ok($('beginJudgment').hidden);
    assert.match($('judgmentDetail').textContent,/网络中断/);
});

test('read-only users cannot open the editor by choosing a date',async () => {
    const {env,view,$}=workspace();
    env.readOnly=true;
    await view.open(env.data.day);
    assert.ok($('judgmentEditor').hidden);
    assert.ok($('beginJudgment').hidden);
    assert.match($('judgmentDetail').innerHTML,/已提交/);
});

test('failed submissions remain scoped to their original date across close and switch',async () => {
    const {env,view,$}=workspace(), first=env.data.day;
    await view.open(first,true);
    view.node.assessment='恢复输入';
    view.changed();
    await $('confirmNode').onclick();
    assert.equal($('choiceStatus').textContent,'网络中断');
    $('closeJudgment').onclick();
    await view.open('2026-11-30');
    assert.equal(view.node.assessment,'旧草稿');
    await view.open(first);
    assert.ok($('judgmentEditor').hidden);
    assert.doesNotMatch($('judgmentDetail').innerHTML,/恢复输入/);
    assert.match($('judgmentNotice').textContent,/未提交/);
    $('beginJudgment').onclick();
    assert.equal($('judgmentEditor').hidden,false);
    assert.equal(view.node.assessment,'恢复输入');
    env.note.node.assessment='更新草稿';
    await $('confirmNode').onclick();
    assert.ok($('judgmentEditor').hidden);
    assert.match($('judgmentNotice').textContent,/核对/);
    assert.ok(view.hasDraft());
});
