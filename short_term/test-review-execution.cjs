const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname,name),'utf8');
function workspace() {
    return vm.runInNewContext(read('review_outlook.js')+'\n({planOutlook})',
        {safe:String,hasPlanText:()=>true});
}
test('only the selected day plan and its submission history are displayed', () => {
    const page=read('review.html');
    const next=page.split('<section id="nextPlan"')[1].split('</section>')[0];
    assert.match(next,/id="publishedPlan"/);
    assert.match(next,/id="planEditor"/);
    assert.match(next,/id="history"/);
    assert.doesNotMatch(page,/id="(priorPlan|originalPlan|editComparison|comparisonRead|executionReview)"/);
    for (const file of ['review.js','review_reading.js','review_outlook.js']) {
        assert.doesNotMatch(read(file),/prevPlan|editComparison|drawPriorPlan|drawExecutionReview/);
    }
});
test('historical headings avoid relative days without rewriting original words', () => {
    const {planOutlook}=workspace();
    const html=planOutlook({market:'明天观察承接',node_expectation:'分歧',
        mainlines:[{name:'芯片',outlook:'看量能'}]},false,true);
    assert.match(html,/明天观察承接/);
    assert.doesNotMatch(html,/明天主线演绎|明日演绎预期|明天节点预期|<textarea/);
});
