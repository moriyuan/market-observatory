from datetime import datetime, timedelta

import pytest

from .test_fast_preview import engine, preview
from .test_fast_preview import Fake


def test_restarted_engine_sends_new_generation_even_if_revision_repeats(engine):
    second = preview.RefreshEngine(engine.archive, {}, Fake())
    try:
        old, new = engine.state(), second.state()
        assert old['revision'] == new['revision'] == 1
        assert old['instance'] != new['instance'] == second.data()['instance']
        assert datetime.fromisoformat(new['server_time']).date().isoformat() == new['server_day']
    finally:
        second.close()


def test_partial_new_day_never_inherits_yesterday_and_empty_days_restore_last_valid(engine):
    previous=engine.data()['data']
    today=preview.now().date()
    yesterday=(today-timedelta(days=1)).isoformat()
    previous['date']=yesterday
    previous['market']={'SZJS':998}
    engine.archive.save(yesterday,'test','',{},previous,{})
    feed={'ok':True, 'data':{'values':{'SZJS':12,'XDJS':34}}, 'received_at':today.isoformat()+'T09:31:00+08:00'}
    day=today.isoformat()
    partial=engine._view({'market':feed},previous,day,[],False)
    assert partial['hasMarketData'] and partial['noData'] and partial['date']==day
    assert partial['market']['SZJS']==12 and not partial['riseFall'] and not partial['stocks']
    empty=engine._view({},previous,day,[],False)
    assert empty['noData'] and not empty['hasMarketData']
    engine.archive.save(day,'test','',{},empty,{})
    cold=preview.RefreshEngine(engine.archive,{},Fake())
    try:
        assert cold.data()['data']['date']==yesterday
    finally:
        cold.close()


@pytest.mark.parametrize('result',[{}, {'joined_existing_job':True}, {'reused_recent_result':True}])
def test_each_minute_has_only_one_attempt(engine,monkeypatch,result):
    start=datetime(2026,11,20,10,0,tzinfo=preview.TZ)
    engine.verified_day=start.date().isoformat()
    calls=[]
    monkeypatch.setattr(engine,'request',lambda **kwargs:calls.append(kwargs) or result)
    for seconds in range(0,180):engine.schedule_tick(start+timedelta(seconds=seconds))
    assert len(calls)==3
    assert all(x['trigger']=='scheduled' for x in calls)
    assert engine.state()['automatic']['interval_seconds']==60


def test_only_session_minutes_are_scheduled(engine,monkeypatch):
    day=datetime(2026,11,20,tzinfo=preview.TZ)
    engine.verified_day=day.date().isoformat();calls=[]
    monkeypatch.setattr(engine,'request',lambda **kwargs:calls.append(kwargs) or {})
    for minute in range(24*60):engine.schedule_tick(day+timedelta(minutes=minute))
    assert len(calls)==242
    engine.schedule_tick(datetime(2026,11,21,10,0,tzinfo=preview.TZ))
    assert len(calls)==242


def test_new_day_is_verified_automatically_before_first_round(engine,monkeypatch):
    current=datetime(2026,11,20,10,0,tzinfo=preview.TZ)
    monkeypatch.setattr(preview,'now',lambda:current)
    engine.verified_day='2026-11-19'
    calls=[]
    monkeypatch.setattr(engine,'request',lambda **kwargs:calls.append(kwargs) or {})
    engine.schedule_tick(current)
    engine.day_probe.result(timeout=2)
    assert engine.verified_day=='2026-11-20' and not calls
    engine.schedule_tick(current)
    assert len(calls)==1


def test_unverified_day_backs_off_without_fetching_full_market(engine,monkeypatch):
    current=datetime(2026,11,20,10,0,tzinfo=preview.TZ)
    monkeypatch.setattr(preview,'now',lambda:current)
    engine.verified_day='2026-11-19';probes=[];calls=[]
    def unavailable(day):
        probes.append(day)
        raise preview.SourceError('source still reports previous trading day')
    monkeypatch.setattr(engine.source,'fetch_emotion',unavailable)
    monkeypatch.setattr(engine,'request',lambda **kwargs:calls.append(kwargs) or {})
    engine.schedule_tick(current);engine.day_probe.result(timeout=2)
    for i in range(60):engine.schedule_tick(current+timedelta(seconds=i))
    assert len(probes)==1 and not calls
    assert engine.state()['automatic']['pause_reason']=='待核验交易日'
