from datetime import datetime

import pytest

from .review_store import ReviewStore
from .review_sync import close_facts, ingest
from .sources.kaipanla import KaipanlaSource, SourceError
from .terminal import LIMIT_GROUPS, ladder_snapshot


DAY = '2026-12-01'
AT = DAY + 'T15:00:01+08:00'


def upstream(code, boards, at=AT):
    row = [None]*23
    row[0], row[1], row[4], row[5], row[12], row[15] = code, code, int(datetime.fromisoformat(at).timestamp()), '题材', '', boards
    row[11], row[21], row[22] = 10000, 10, 9.99
    return row


def member(code, boards):
    return dict(code=code,name=code,boards=boards,limit_timestamp=1,limit_time='09:25:00',
                theme='题材',tags='',raw=upstream(code,boards))


def inputs():
    feeds = {f'pool_{g}':dict(ok=True, received_at=AT, data=[]) for g in LIMIT_GROUPS}
    feeds.update(emotion=dict(ok=True,data=dict(limit_up=2,highest=6)),riseFall=dict(ok=True,data=dict(limit_up=2)))
    feeds['pool_3']['data'] = [member('600003',3)]
    feeds['pool_5']['data'] = [member('000158',6)]
    return feeds


def test_statistics_mismatch_keeps_fresh_third_and_highest_rows():
    feeds = inputs()
    feeds['riseFall']['data']['limit_up'] = 3
    feeds['pool_3']['data'][0]['raw'][21] = None
    result = ladder_snapshot(feeds,[member('600001',1)])
    assert result['ladderState'] == 'partial' and not result['ladderComplete']
    assert {s['code'] for s in result['stocks']} == {'600003','000158'}
    assert next(s for s in result['stocks'] if s['boards']==3)['quote']['price'] is None
    assert '涨跌统计 3 只' in ' '.join(result['ladderIssues'])


def test_failed_group_never_mixes_cached_rows_with_current_groups():
    feeds = inputs()
    feeds['pool_5'].update(ok=False, cached=True)
    result = ladder_snapshot(feeds,[])
    assert not result['ladderComplete'] and [s['code'] for s in result['stocks']] == ['600003']
    for g in LIMIT_GROUPS: feeds[f'pool_{g}']['ok'] = False
    result = ladder_snapshot(feeds,[])
    assert result['ladderState'] == 'retained' and 'stocks' not in result
    with pytest.raises(ValueError,match='本轮未获得'):
        close_facts({'date':DAY,'capturedAt':AT,'stocks':[member('600001',1)],**result})


def test_cross_group_duplicates_do_not_pick_arbitrary_board_and_verified_zero_is_valid():
    feeds = inputs()
    feeds['pool_2']['data'] = [member('600003',2)]
    result = ladder_snapshot(feeds,[])
    assert not result['ladderComplete'] and [s['code'] for s in result['stocks']] == ['000158']
    assert '跨组重复' in ' '.join(result['ladderIssues'])
    for g in LIMIT_GROUPS: feeds[f'pool_{g}']['data'] = []
    feeds['emotion']['data'].update(highest=0,limit_up=0)
    feeds['riseFall']['data']['limit_up'] = 0
    assert ladder_snapshot(feeds,[])['ladderComplete']
    feeds['riseFall']['ok'] = False
    assert not ladder_snapshot(feeds,[])['ladderComplete']


def test_archive_can_improve_partial_close_without_union_or_overwriting_verified_pool(tmp_path):
    store = ReviewStore(tmp_path)
    def fact(codes, complete=False):
        return close_facts(dict(date=DAY, capturedAt=AT, stocks=[member(c, 1) for c in codes], ladderComplete=complete))
    def codes():
        with store.connect() as db:
            return [r['code'] for r in store.get(db, 'facts', DAY)['stocks']]
    ingest(store, fact(['600001']), partial_frame=True)
    ingest(store, fact(['600001','600002']), partial_frame=True)
    assert codes() == ['600001','600002']
    ingest(store, fact(['600002','600003','600004']), partial_frame=True)
    assert codes() == ['600001','600002']
    ingest(store, fact(['600003'], complete=True))
    ingest(store, fact(['600003','600004']), partial_frame=True)
    assert codes() == ['600003']
    with pytest.raises(ValueError,match='早于当日收盘'):
        close_facts(dict(date=DAY,capturedAt=AT,stocks=[],ladderAsOf=DAY+'T09:32:00+08:00'))


def test_short_pages_continue_and_bad_second_pages_do_not_pass(monkeypatch):
    source = KaipanlaSource()
    pages = [[upstream('000555',5)], [upstream('000158',6)], []]
    def post(url, payload):
        return {'info':[pages[payload['Index']],DAY]}
    monkeypatch.setattr(source,'_post',post)
    try:
        assert [s['boards'] for s in source.fetch_limit_group(DAY,5)] == [6,5]
        for bad in (upstream('000555',5),upstream('000158',3),upstream('000158',5.5),
                    upstream('000158',6,'2026-11-30T15:00:01+08:00')):
            pages[1] = [bad]
            with pytest.raises(SourceError): source.fetch_limit_group(DAY,5)
    finally:
        source.close()
