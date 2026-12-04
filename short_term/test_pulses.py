from datetime import datetime

import pytest

from . import pulse_rules as rules
from .pulse_events import reconcile, publish, sample_minute, focus_boards
from .pulse_sources import parse_stock, members
from .pulse_service import PulseStore, PulseMonitor, reuse

DAY="2026-12-04"
SH="sh000001"
GEM="sz399006"
CLOCK=datetime.fromisoformat(DAY+"T10:01:06+08:00")


def leg(t,step=.14):
    return {i:round(-3+max(0,min(2,i-t+1))*step,5) for i in range(570,631)}


def test_double_index_trigger_revision_no_lookahead():
    events=[]
    p=leg(600)
    reconcile(events,[],SH,{i:v for i,v in p.items() if i<=600},CLOCK)
    assert events==[]
    for _ in range(3):
        reconcile(events,[],SH,{i:v for i,v in p.items() if i<=601},CLOCK)
    assert len(events)==1 and not events[0]["replay"]
    assert events[0]['signals'][SH]['confirmed']==601
    later=CLOCK.replace(minute=5)
    reconcile(events,[],GEM,{i:v for i,v in leg(602,.23).items() if i<=605},later)
    assert len(events)==1 and events[0]['signals'][GEM]['start']==602
    p[601]+=.04
    reconcile(events,[],SH,{i:v for i,v in p.items() if i<=605},later)
    s=events[0]['signals'][SH]
    assert s['revised'] and s['original']['first']==.28 and s['first']==.32
    assert max(dict(s['points']))<=605
    reconcile(events,[],SH,{i:0 for i in range(570,606)},later)
    assert s['state']=='新行情未复现'


def test_quiet_lunch_auction_and_gap():
    p={570:4,571:4,573:8,690:8,780:10,781:10,896:10,897:20,900:25}
    assert rules.waves(p,SH)==[]
    assert not rules.waves({i:(i%2)*.12 for i in range(570,690)},SH)
    assert len(rules.waves({i:i*.21 for i in range(600,620)},SH))==1
    p={600:0,601:.3,602:0,603:0,604:0,605:0,606:0,607:.25}
    assert [s["start"] for s in rules.waves(p,SH)]==[601,607]


@pytest.mark.parametrize('offset,group',[(-3,'early'),(-1,'near'),(0,'near'),(1,'near'),(3,'late')])
def test_board_sequence(offset,group):
    m=rules.movement(leg(600+offset),600,609)
    assert m['time']==600+offset and m['group']==group


def test_fake_front_and_gap():
    p=leg(596)
    p.update({i:-3 for i in range(599,610)})
    assert rules.movement(p,600,609)['group']=='faded'
    p[598]=p[597]=-3
    p[596]=-2.4
    assert rules.movement(p,600,609)['group']=='quiet'
    p.pop(600)
    assert rules.movement(p,600,609)['group']=='pending'
    assert rules.movement(leg(589),600,605)['group']=='prior'


def test_screen_low_rank_and_incomplete_samples():
    frames={t:[dict(code='801003',name='其他',rank=1,change=6),
               dict(code='801005',name='低位',rank=142,change=v)]
            for t,v in leg(596).items()}
    frames[590].append(dict(code='801006',name='缺口',rank=2,change=None))
    scan=rules.screen(frames,600,604)
    assert scan['total']==3 and scan['valid']==2
    assert [b['name'] for b in scan['candidates']]==['低位']
    assert len(rules.screen({600:frames[600]},600,601)['candidates'])==0


def stock(code,t,seal=None):
    return dict(code=code,name=code,points=list(leg(t,.31).items()),seal=seal,
                amount=[(i,300 if t<=i<=t+2 else 100) for i in range(570,631)])


def test_focus_reserves_first_rising_early_and_strongest_late_board():
    rows = [dict(group="near", code=str(i), time=600, common=10-i) for i in range(7)]
    rows += [
        dict(group="early",code="reversing",time=593,common=.2,points=[(599,1),(600,.8)]),
        dict(group="early",code="first",time=595,common=.1,points=[(599,1),(600,1.1)]),
        dict(group="early",code="second",time=596,common=.9,points=[(599,1),(600,2)]),
        dict(group="late",code="slow",time=602,common=.1),
        dict(group="late",code="fast",time=604,common=.2),
    ]
    expected = {"first":"early","fast":"late","0":"rank","1":"rank","2":"rank"}
    assert focus_boards(rows,600) == focus_boards(rows[::-1],600) == expected
    rows[8]["points"][-1] = (600,.7)
    assert focus_boards(rows,600)["second"] == "early"
    assert len(rows)==12 and not any("focus" in r for r in rows)


def test_focus_uses_verified_window_only_and_does_not_force_late():
    rows = [dict(group="near",code="partial",partial=2,time=601),
            dict(group="pending",code="pending",common=8),
            dict(group="faded",code="faded",common=5),
            dict(group="late",code="weak",common=-.1,time=603)]
    assert focus_boards(rows,600) == {"weak":"rank"}
    rows += [dict(group="near",code=str(i),time=600,common=.3) for i in range(6)]
    assert list(focus_boards(rows[::-1],600)) == list("01234")


def test_focus_tie_breaks_and_independent_benchmark_minutes():
    rows = [dict(group="early",time=595,code="b",common=.4,points=[(599,1),(600,2),(601,1)]),
            dict(group="early",time=595,code="a",common=.2,points=[(599,1),(600,2),(601,3)])]
    assert focus_boards(rows,600) == {"b":"early","a":"rank"}
    assert focus_boards(rows,601) == {"b":"rank","a":"early"}


def test_leaders_and_sector_overlap():
    samples=[stock("600001",598),stock("600002",600,"10:03:44"),stock("600003",598,"09:25:00")]
    result=rules.leaders(samples,leg(600),600,605)
    assert len(result['rows'])==2
    assert result["rows"][0]['code']=="600001" and result["rows"][0]['followers']>=1
    assert "率先封板" in result["rows"][1]["roles"]
    assert "最早启动" not in rules.leaders(samples[:1],leg(600),600,605)['rows'][0]['roles']
    events=[]
    reconcile(events,[],SH,leg(600),CLOCK.replace(minute=5))
    e=events[0]
    e["stocks"]={r['code']:r for r in samples}
    for code in ("801001","801002"):
        e["catalog"][code]=dict(name=code,rank=2)
        e["boards"][code]=dict(points=list(leg(600).items()),samples=list(e["stocks"]))
    signal=publish(e)['signals'][SH]
    assert signal['unique']==3 and signal['checked']==2
    assert all(r['focus']=='rank' for r in signal['boards'])
    assert signal['boards'][0]['rows'][0]['shared']==['801002']


def test_stock_quote_time_identity_volume_and_labels():
    row=dict(code="600001",name="甲",theme="芯片、数字经济",return_1d=1)
    q=["1","甲","600001","12","10"]+[""]*25+["20261204100106"]
    packet=dict(code=0,data={'sh600001':dict(qt={'sh600001':q},data=dict(date="20261204",
        data=["0959 10 2 100","1000 11 3 220","1001 12 4 300","1002 13 5 380"]))})
    result=parse_stock(packet,row,DAY,605,CLOCK)
    assert dict(result["points"])=={599:0,600:10,601:20}
    assert dict(result['amount'])=={600:120,601:80}
    with pytest.raises(ValueError):
        parse_stock(packet,dict(row,name='乙'),DAY,605,CLOCK)
    pool=members([(596,{'600001':row}),(602,{'600001':dict(row,return_1d=4)})],[],600,601)
    assert pool['芯片'][0]['speed']==0 and '数字经济' in pool
    assert rules.prices({"day":"20261203"},DAY,600)=={}


def test_replay_store_restart_retention_and_conditional_read(tmp_path):
    events=[]
    reconcile(events,[],SH,leg(600),CLOCK.replace(minute=35))
    assert events[0]['replay']
    store=PulseStore(tmp_path/'pulse-events.sqlite3')
    indices={SH:list(leg(600).items())}
    store.save('2026-11-01',indices,[])
    store.save(DAY,indices,events)
    store.prune("2026-11-05")
    saved,quotes,hist=store.load(DAY)
    assert hist==[] and dict(quotes[SH])==leg(600)
    monitor=object.__new__(PulseMonitor)
    monitor.day,monitor.events,monitor.status=DAY,saved,'监测中'
    monitor.emit(save=False)
    s=monitor.public(DAY)
    assert len(s['events'])==1 and 'boards' not in s['events'][0]['signals'][SH]
    assert "events" not in monitor.public(DAY,revision=s['revision'])
    assert monitor.public("2026-12-07")['events']==[]


def test_backfill_is_clipped_to_each_event_and_does_not_change_initial_signal():
    events=[]
    reconcile(events,[],SH,leg(600),CLOCK.replace(minute=15))
    reconcile(events,[],GEM,leg(616,.24),CLOCK.replace(minute=29))
    earlier,later=events
    code="801001"
    for event in events:
        event["catalog"][code]=dict(name="板块",rank=37)
    reuse(events,later['id'],code,"board",leg(601))
    assert max(dict(earlier['boards'][code]['points']))==610
    assert max(dict(later['boards'][code]['points']))==626
    assert earlier['signals'][SH]['original']['confirmed']==601
    assert earlier['evidence_at']


def test_reference_percentile_requires_history():
    hist=[list(leg(600).items())]*5
    assert rules.abnormality(hist,601,2,.30)==100
    assert rules.abnormality(hist[:1],601,2,.30) is None


def test_one_new_quote_does_not_erase_the_comparable_group():
    samples=[dict(points=[(i,1) for i in range(599,m+1)]) for m in (601,602,603,607)]
    assert sample_minute(samples,600,607)==602
    assert sample_minute([dict(points=[(604,1)])],600,607)==-1
