import json
from contextlib import closing
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from short_term.app import create_app
from short_term.auction import RULES, TZ, read_runs, scan
from short_term.auction_page import board_ranking, classify_final, default_view, example, payload


DAY = '2026-11-25'
START = datetime.fromisoformat(DAY + 'T09:15:00').replace(tzinfo=TZ)
M = 1_000_000
CODE = '000001'


def auction_client(data_dir):
    # File-based replay tests do not need the live market collection threads.
    return closing(TestClient(create_app(data_dir), base_url='http://localhost'))


def frame(sec, seq, amounts, run='r'):
    rows = {c: dict(code=c, name=c, amount=a*M, boards=[]) for c, a in amounts.items()}
    return START + timedelta(seconds=sec), run, seq, rows


def one(sec, seq, amount, run='r'):
    return frame(sec, seq, {} if amount is None else {CODE: amount}, run)


def test_example_all_universe_independent_of_top_five():
    result, final = example(DAY)
    assert result['frames'] == 204 and len(result['top']) == 5
    assert {(e['code'],e['kind'],e['level']) for e in result['events']} == {
        ('900101','单次加单','显著'),('900101','峰值回落','回落'),
        ('900106','单次加单','普通'),('900107','窗口加单','普通'),
        ('900108','首次入池','首次'),('900108','单次加单','显著')}
    assert set(result['top']).isdisjoint({'900106','900107','900108'})
    assert result['stocks']['900105']['amount'] is None
    assert [r['code'] for r in final['rows'] if r['shapes']] == ['900101','900103','900104']


def test_default_switch_by_shanghai_time_and_day():
    assert default_view(DAY,START+timedelta(minutes=10,microseconds=-1)) == 'process'
    assert default_view(DAY,datetime.fromisoformat(DAY+'T01:25:00+00:00')) == 'result'
    assert default_view('2026-11-24',START) == 'result'


def test_ranked_details_include_final_only_members(tmp_path):
    data=payload(DAY,True,tmp_path)
    assert data['opening_bid_time']=='09:25:00'
    assert len(data['boards'])==10
    assert [b['amount'] for b in data['boards']]==sorted([b['amount'] for b in data['boards']],reverse=True)
    board=data['boards'][0]
    assert board['name']=='数字经济' and len(board['leaders'])==5
    assert board['limits']==['900105'] and '900105' in board['net']
    assert '900105' not in dict(board['leaders'])
    assert len(board['net'])==5 and '900103' not in board['net'] and '900107' not in board['net']
    assert board['amount']==243_000_000


def test_bid_rank_uses_only_latest_frame_through_match():
    before=one(597,1,3)
    result=scan([before,one(600,2,5),one(603,3,90)])
    assert result['opening_bids'][CODE]['amount']==5*M
    assert result['stocks'][CODE]['amount']==90*M
    book={CODE:dict(amount=2*M,boards=['板块','板块'])}
    board=board_ranking(book,None)[0]
    assert board['amount']==2*M and board['member_count']==1
    assert board['net_known']==board['limit_known']==0


def test_unknown_and_nonpositive_are_distinct_from_verified_opening_limits():
    raw=dict(date=DAY,kind='opening_match',unit='CNY yuan',rows=[
        dict(code='000001',amount=1,change=10,industry='机械',auction_net_yuan=-100),
        dict(code='000002',amount=1,change=5,industry='机械',open_price=9.45,limit_up_price=9.45),
        dict(code='000003',amount=1,change=0,industry='机械',auction_net_yuan=0,opened_limit_up=False)])
    bid={'000001':dict(boards=['机械'],amount=500)}
    board=board_ranking(bid,classify_final(raw,DAY))[0]
    assert board['limits']==['000002'] and board['limit_known']==2
    assert board['net']==[] and board['net_known']==2 and board['member_count']==3


def test_cooldown_exact_threshold_and_upgrade():
    frames=[one(3*i,i+1,a) for i,a in enumerate([50,60,72,108,180])]
    hits=scan(frames)['events'][::-1]
    assert [(e['cycle'],e['level']) for e in hits]==[(2,'普通'),(4,'显著')]
    assert hits[0]['pct']==20 and hits[1]['pct']==50


def test_window_requires_current_tick_increase_and_continuity():
    frames=[one(3*i,i+1,40+2*i) for i in range(11)]
    hit=scan(frames)['events'][0]
    assert (hit['kind'],hit['delta'],hit['pct'])==('窗口加单',20*M,50)
    assert not scan(frames[:-2]+[one(27,10,60),one(30,11,60)])['events']
    assert not scan(frames[:5]+frames[6:])['events']
    assert not scan(frames[:-1]+[one(30,11,60,'new')])['events']


def test_first_entry_boundaries_and_repeat_frames():
    f=[one(297,1,None),one(300,2,20),one(300,2,20),one(303,3,None),one(306,4,20)]
    e=scan(f)['events']
    assert len(e)==1 and e[0]['kind']=='首次入池' and e[0]['phase']=='09:20后'
    assert not scan([one(0,1,None),one(3,2,25)])['events']
    assert not scan([one(294,1,None),one(300,3,20)])['events']
    last=scan([one(597,1,15),one(600,2,25),one(603,3,65),one(610,4,90)])
    assert [(e['time'],e['level']) for e in last['events']]==[('09:25:00','普通')]
    assert last['frames']==3 and last['partial_opening']


def test_drawdown_rounds_and_missing():
    frames=[one(i*3,i+1,a) for i,a in enumerate([50,50,50,40,None,39,38,50,39])]
    result=scan(frames)
    assert [e['cycle'] for e in result['events'] if e['kind']=='峰值回落']==[9,6]
    assert [(s['cycle'],s['kind']) for s in result['states']]==[
        (5,'当帧缺席'),(6,'重新观测'),(8,'恢复至跟踪峰值')]


def test_recording_reuse_and_lost_frames(tmp_path):
    root=tmp_path/'r'
    (root/'snapshots').mkdir(parents=True)
    record=dict(complete_for_response=True,trade_date=DAY,amount_unit='CNY yuan',
                records=[dict(code=CODE,limit_up_bid_amount_yuan=50*M)])
    for seq in (1,5):
        (root/'snapshots'/f'{seq:06d}.json').write_text(json.dumps(dict(snapshot=record)))
    def cycle(seq):
        t=(START+timedelta(seconds=seq*3)).isoformat()
        return dict(cycle=seq,requested_at=t,received_at=t,source_date=DAY,
                    state='current_date_response',changed=seq in (1,5))
    (root/'cycles.ndjson').write_text('\n'.join(json.dumps(cycle(i)) for i in [1,2,4,5,6]))
    frames,rejected=read_runs(tmp_path,DAY)
    assert rejected==1 and [f[2] for f in frames]==[1,2,5,6]
    assert scan(frames)['gaps']==1


def test_final_strict_ratios_and_missing_path(tmp_path,monkeypatch):
    monkeypatch.setenv('SECTOR_AUCTION_RUNS',str(tmp_path/'none'))
    folder=tmp_path/'auction'/'final'
    folder.mkdir(parents=True)
    _, final=example(DAY)
    rows=final['rows']
    rows[0]['amount']=rows[0]['previous_amount']*.05
    rows[2]['amount']=rows[2]['previous_amount']*.02
    rows[3]['path_verified']=False
    raw=dict(kind='opening_match',date=DAY,unit='CNY yuan',rows=rows)
    path=folder/(DAY+'.json')
    path.write_text(json.dumps(raw))
    data=payload(DAY,False,tmp_path)
    assert data['frames']==0 and all(not r['shapes'] for r in data['final']['rows'])
    raw['unit']='万'
    path.write_text(json.dumps(raw))
    assert payload(DAY,False,tmp_path)['final_error']


def test_project_entry_route_and_empty_live(tmp_path, monkeypatch):
    monkeypatch.setenv('SECTOR_AUCTION_RUNS',str(tmp_path/'none'))
    with auction_client(tmp_path) as client:
        page=client.get('/api/short-term/auction',params=dict(day=DAY,demo='true'))
        assert page.status_code==200 and '竞价加单与回落' in page.text
        assert '"demo":true' in page.text and '"frames":204' in page.text
        live=client.get('/api/short-term/auction',params=dict(day=DAY))
        assert '"frames":0' in live.text and '"demo":false' in live.text
        assert client.get('/api/short-term/auction?day=invalid').status_code==422


def test_live_route_computes_from_disk(tmp_path,monkeypatch):
    monkeypatch.delenv('SECTOR_AUCTION_RUNS',raising=False)
    run=tmp_path/'auction'/'runs'/'local'
    files=run/'snapshots'
    files.mkdir(parents=True)
    cycles=[]
    for seq, amount in enumerate([40,40,40,75],1):
        t=(START+timedelta(seconds=3*(seq-1))).isoformat()
        cycles.append(dict(requested_at=t,received_at=t,cycle=seq,state='current_date_response',
                           source_date=DAY,source_date_matches=True,changed=True))
        row=dict(code=CODE,name='样本',limit_up_bid_amount_yuan=amount*M)
        snap=dict(complete_for_response=True,trade_date=DAY,amount_unit='CNY yuan',records=[row])
        (files/f'{seq:06d}.json').write_text(json.dumps(dict(snapshot=snap)))
    (run/'cycles.ndjson').write_text('\n'.join(map(json.dumps,cycles)))
    with auction_client(tmp_path) as client:
        page=client.get('/api/short-term/auction',params=dict(day=DAY))
        assert page.status_code==200 and '"demo":false' in page.text
        assert '"delta":35000000' in page.text and '"frames":4' in page.text


def test_optional_bid_floor_precedes_cooldown_and_ignores_first_entry():
    other = '000002'
    frames = [frame(0,1,{CODE:40,other:25}), frame(3,2,{CODE:50,other:35}),
              frame(6,3,{CODE:60,other:50}), frame(9,4,{CODE:60,other:50,'000003':20})]
    result = scan(frames, {'min_bid_yuan':50*M})
    assert [(e['code'],e['cycle'],e['level']) for e in reversed(result['events'])] == [
        (CODE,2,'普通'), (other,3,'普通'), ('000003',4,'首次')]
    assert not scan([one(3,1,None),one(6,2,None),one(9,3,0)],{'entry_yuan':0})['events']


def test_rule_replay_uses_same_frames_and_preserves_result(tmp_path, monkeypatch):
    from short_term import auction_page
    load = auction_page.recording
    reads = []
    def counted(*args):
        reads.append(args[:2])
        return load(*args)
    monkeypatch.setattr(auction_page,'recording',counted)
    url = '/api/short-term/auction/rules/replay?day='+DAY+'&demo=true'
    with auction_client(tmp_path) as client:
        def compare(key,value):
            draft = {**RULES,key:value}
            response = client.post(url,json={'rules':draft,'compare_to':RULES})
            assert response.status_code == 200
            data = response.json()
            assert data['process']['frames']==204
            return data['comparison']
        c = compare('single_yuan',15*M)
        assert (c['before_events'], c['after_events'], c['before_stocks'], c['after_stocks'])==(6,5,4,3)
        assert c['removed']==['900106'] and c['changes'][0]['after'] is None
        c = compare('entry_yuan',30*M)
        assert c['after_events']==5 and c['after_stocks']==4 and c['changes'][0]['before']['kind']=='首次入池'
        c = compare('strong_yuan',40*M)
        assert c['after_events']==6 and len(c['changes'])==2
        assert all(x['before']['level']=='显著' and x['after']['level']=='普通' for x in c['changes'])
        assert len(reads)==3
        restored = client.post(url,json={'rules':RULES,'compare_to':{**RULES,'single_yuan':15*M}}).json()
        assert restored['comparison']['added']==['900106']
        html = client.get('/api/short-term/auction',params={'day':DAY,'demo':'true','view':'result'}).text
        assert '"amount":243000000' in html and '/* AUCTION_RULE_EDITOR */' not in html


def test_rule_endpoint_validates_and_handles_missing_recording(tmp_path, monkeypatch):
    monkeypatch.setenv('SECTOR_AUCTION_RUNS',str(tmp_path/'empty'))
    url = '/api/short-term/auction/rules/replay?day='+DAY
    with auction_client(tmp_path) as client:
        for invalid in [{}, {**RULES,'extra':1}, {**RULES,'drop_pct':100},
                        {**RULES,'single_yuan':-1}, {**RULES,'entry_yuan':True},
                        {**RULES,'cooldown_seconds':0.5}, {**RULES,'window_pct':None}]:
            assert client.post(url,json={'rules':invalid}).status_code==422
        assert client.post(url,json={'rules':RULES,'compare_to':{}}).status_code==422
        valid = {**RULES,'single_pct':150}
        response = client.post(url,json={'rules':valid,'compare_to':RULES})
        assert response.status_code==200
        data=response.json()
        assert data['process']['frames']==0 and data['process']['last_frame_at'] is None
        assert data['comparison']['changes']==[] and data['process']['rules']==valid
