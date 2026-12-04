const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const source = require('node:fs').readFileSync(require('node:path').join(__dirname,'review_choices.js'),'utf8');

function workspace() {
    const elements = new Map();
    const $ = id => {
        if (!elements.has(id)) elements.set(id,{
            value:'', removeAttribute(){},setAttribute(){},focus(){},
            querySelector:selector => $(selector.slice(1)),
            showModal(){this.open=true;}, close(){this.open=false;}
        });
        return elements.get(id);
    };
    const data = {day:'2026-12-01',emotion_choices:{'主升':'red','主升中分化弱分歧':'light-green'},
        emotion_aliases:{'回流':'pink'}};
    const draft = {node:{tags:['主升']},emotionAdditions:Object.create(null)};
    const choices = vm.runInNewContext(source+'\njudgmentChoices',{
        $, data, judgmentView:draft, safe:value=>value.replaceAll('<','&lt;'),
        readOnly:false, CSS:{escape:v=>v},buttons(){}, drawTagLinks(){}, refreshNode(){}
    });
    const enter = name => {
        choices.open('emotions');
        $('choiceName').value = name;
        $('choiceName').oninput();
    };
    const submit = () => $('choiceEditor').onsubmit({preventDefault(){}});
    return {choices, data, draft, $, enter, submit};
}

test('colors use the entire name, escape names and keep draft colors out of published cards', () => {
    const {choices,draft} = workspace();
    draft.emotionAdditions['主升<'] = 'red';
    assert.match(choices.emotions(['主升中分化弱分歧']),/data-emotion-color="light-green"/);
    assert.match(choices.emotions(['主升<']),/data-emotion-color="neutral">主升&lt;/);
    assert.match(choices.emotions(['回流']),/data-emotion-color="pink"/);
    assert.equal(choices.emotions([]),'情绪待标注');
});

test('card header uses the first saved color and handles uncolored moods', () => {
    const {choices,draft} = workspace();
    draft.emotionAdditions['新状态'] = 'red';
    assert.equal(choices.emotionHeaderTone(['新状态','回流','主升']),'pink');
    assert.equal(choices.emotionHeaderTone(['主升','回流']),'red');
    assert.equal(choices.emotionHeaderTone(['新状态']),'neutral');
    assert.equal(choices.emotionHeaderTone(['', '   ']),'');
});

test('dialog cancel, validation and duplicate selection leave saved choices intact', () => {
    const {enter, submit, $, draft, data} = workspace();
    enter('取消项');
    $('choiceCancel').onclick();
    assert.deepEqual(Object.keys(draft.emotionAdditions),[]);
    enter('   ');
    submit();
    assert.ok($('choiceError').textContent);
    assert.equal($('choiceDialog').open,true);
    enter(' 反抽 ');
    $('choiceColor').value = 'deep-green';
    submit();
    enter('反抽');
    assert.equal($('choiceColor').disabled,true);
    submit();
    enter('回流');
    assert.equal($('choiceColor').value,'pink');
    submit();
    assert.deepEqual(draft.node.tags,['主升','反抽','回流']);
    assert.deepEqual({...draft.emotionAdditions},{反抽:'deep-green',回流:'pink'});
    assert.equal(data.emotion_choices['反抽'],undefined);
});
