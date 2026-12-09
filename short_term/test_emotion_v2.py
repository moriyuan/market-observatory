from types import SimpleNamespace

import pytest

from .emotion_inputs import archive_elastic, capacity_turnover, closing_pool, elastic_members, elastic_metrics, high_pool, ladder_pool
from .micro_close import basket, micro_close, verified_micro
from .emotion_v2 import VERSION, WEIGHTS, points, summarize


def test_missing_is_distinct_from_quiet():
    items = points({}, [])
    assert sum(WEIGHTS) == 19
    assert len(items) == 11 and all(row[1:] == [None, None] for row in items)
    row = summarize(items, {}, [], [None, None])
    assert row['totals'] == [None, None]
    assert row['lamps'] == [[None, None]] * 5
    assert not row['tags']


def test_updated_rules_and_boundaries():
    data = dict(down=3801, up=4200, ld=0, lu=29, seal_lu=59, dd=0,
                wind_members=dict(a=-2.5,b=-2.5,c=-2.5,d=-2.5,e=-2.5),
                cap=dict(n=20,avg=3.5,pos=17,neg=3), promotion=20, y1=-2.5,y2=-3)
    rows = points(data, [])
    assert rows[0][1:] == [0,1] and rows[1][1:] == [1,0]
    assert rows[3][1:] == [None,None] and rows[4][2] == 0
    assert rows[7][1:] == [2,0] and rows[8][1:] == [0,1]
    rows = points(dict(data, down=3800, seal_lu=60, y1=0, y2=0, promotion=55,
                       cap=dict(n=20,avg=3.51,pos=17,neg=3)), [])
    assert rows[1][1] == 0 and rows[4][2] == 1
    assert rows[7][1:] == [0,0] and rows[8][2] == 2


@pytest.mark.parametrize('up,height,down,strong,avg,n,expected',[
    (5,1,50,0,0,5,[2,0]), (6,1,50,0,0,5,[0,0]),
    (6,1,30,0,-3.5,5,[2,0]), (6,2,30,0,-3.5,5,[1,0]),
    (5,2,25,0,0,5,[1,0]), (2,1,0,0,-2,5,[1,0]),
    (4,2,15,0,-2.5,5,[1,0]), (4,2,14,0,-2.5,5,[0,0]),
    (20,1,5,0,0,5,[0,2]), (20,1,6,0,0,5,[0,1]),
    (12,2,11,0,3,5,[0,2]), (12,2,11,5,0,5,[0,2]), (12,2,11,4,0,5,[0,1]),
    (10,3,5,0,0,5,[0,2]), (10,3,6,0,0,5,[0,1]),
    (12,1,10,0,0,5,[0,1]), (10,1,11,0,2,5,[0,1]), (10,1,11,5,0,5,[0,1]),
    (12,2,16,5,3,5,[0,0]), (10,2,16,5,3,5,[0,0]),
    (9,3,0,5,5,5,[0,0]), (20,2,0,5,4,4,[None,None]), (20,2,0,5,None,5,[None,None]),
])
def test_elastic_thresholds(up, height, down, strong, avg, n, expected):
    data = dict(elastic=dict(strength_v2=dict(limit_up=up,height=height,down10=down,
                up50_5d=strong,n=n,yesterday=avg,consecutive=0,max_5d=60)))
    assert points(data, [])[-1][1:] == expected


def test_high_pool_freezes_yesterday_and_deduplicates():
    prev = {f'{i:06d}':('股票',i,100) for i in range(27)}
    prev['000026'] = ('*ST测试',26,100)
    prev['000025'] = ('N新股',25,100)
    today = {c:(name,5,100) for c,(name,_,_) in prev.items()}
    today['000000'] = ('当日才上涨',90,100)
    prev['920001'] = ('北交所', 25, 100)
    prev['300001'] = ('立方退', 30, 100)
    group = high_pool(list(range(20)), lambda day:prev, today, {'000001','000022','000026'}, lambda _: {})
    assert not {'920001','300001'}.intersection(group['top10'] + group['top20'])
    assert group['n'] == 21 and group['median'] == 5
    assert '000001' in group['codes']
    assert set(group['codes']).isdisjoint({'000000','000025','000026'})
    assert points({'gainers':group},[])[3][1:] == [0,2]
    assert points({'gainers':dict(group,n=14)},[])[3][1:] == [None,None]


def test_rank_windows_require_consecutive_eligible_quotes():
    days = list(reversed(range(20)))
    books = [{f'600{i:03}': ('普通股', 0, 100) for i in range(25)} for _ in days]
    for i, book in enumerate(books):
        # A single missed session and a risk designation in the older half only
        # affect the 20-day ranking. A volatile round trip trails a flat stock.
        for code, change in [('600100', 1), ('600101', 2), ('600102', 50 if i%2 else -45)]:
            book[code] = ('普通股', change, 100)
    del books[1]['600100']
    books[3]['600101'] = ('*ST测试', 2, 100)
    # Yesterday's wind also contains a renamed IPO and a resumed older stock.
    books[-1]['688888'] = ('新股简称已更新', 20, 100)
    books[-1]['688889'] = ('复牌股', 20, 100)
    bars = {'688888': {18:False,19:False}, '688889': {-30:False,19:False}}
    group = high_pool(days, books.__getitem__, books[-1], {'600000','688888','688889'}, bars.__getitem__)
    assert '688888' not in group['codes'] and '688889' in group['codes']
    assert group['top10'][:2] == ['600101','600100']
    assert not {'600100','600101','600102'}.intersection(group['top20'])
    assert '600102' not in group['top10']


def test_elastic_universe_and_yesterday_cohort():
    today = {'300001':('创业',19.5,100),'688001':('科创',-10,100),'301001':('成长',19.49,100),
             '300007':('东通退',20,100),'688007':('退市观典',20,100),'300002':('*ST风险',20,100),'600001':('主板',10,100),'920001':('北交所',20,100),
             '688005':('C新股',90,100),'301005':('N首发',150,100),'301006':('已更名新股',45,100)}
    current = elastic_members(today,lambda c:c!='301006')
    assert set(current)=={'300001','688001','301001'}
    daily = [current,{'300001':20,'688001':10,'301001':9.99},{'300001':19.5},{'300001':19.49}]
    daily.append({'300001':0})
    result = elastic_metrics(daily.__getitem__)
    assert result['height']==3 and result['consecutive']==1 and result['up50_5d']==1
    assert result['down10']==1 and result['n']==2 and result['yesterday']==4.75
    with pytest.raises(ValueError,match='五日区间'):
        elastic_metrics(lambda i: {} if i==4 else daily[i])
    assert points({'elastic':dict(up10=60,down7=0,n=20,yesterday=5)},[])[-1][1:]==[None,None]


def test_only_reconstruct_missing_board_heights_from_a_verified_previous_close():
    fact = dict(limit_up=3,stocks=[dict(code='a',boards=1),dict(code='b',boards=3)])
    pool = closing_pool(fact,{'a','b','c'})
    assert pool == {'a','b','c'}
    assert closing_pool(fact,{'a','b'}) is None
    assert ladder_pool(fact,pool,{'a','c'}) == {'b','c'}
    assert ladder_pool(fact,pool,None) is None


def test_elastic_archive_upgrades_existing_day_without_losing_other_close_inputs(tmp_path):
    import json
    from .review_store import ReviewStore, packed
    store = ReviewStore(tmp_path)
    days = ['2026-11-26','2026-11-27','2026-11-30','2026-12-01','2026-12-02','2026-12-03','2026-12-04','2026-12-07','2026-12-08','2026-12-09']
    day = days[-1]
    stocks = {f'300{i:03}':('样本',0,1000) for i in range(25)}
    def interval(start,end):
        assert (start,end)==(days[-5],day)
        return stocks
    source = SimpleNamespace(daily=lambda *_:stocks,book=interval)
    saved = dict(n=7,yesterday=2.5,one_word=2,micro=dict(change=1.25))
    with store.connect() as db:
        store.calendar(db,days)
        db.execute('INSERT INTO elastic_20cm_closes VALUES(?,?)',(day,packed(saved)))
    for _ in range(2):
        archive_elastic(store,source,day)
    with store.connect() as db:
        body=json.loads(db.execute('SELECT body FROM elastic_20cm_closes WHERE day=?',(day,)).fetchone()[0])
    assert all(body[k]==v for k,v in saved.items())
    assert body['five_day_start']==days[-5] and body['strength_v2']['height']==0
    assert body['strength_v2']['n']==0 and body['strength_v2']['yesterday'] is None
    assert points({'elastic':body},[])[-1][1:]==[None,None]


def test_published_score_matches_comparison_and_uses_calendar_edges(tmp_path):
    from .emotion_v2 import VERSION as VERSION19
    from .point_preview import preview_v2
    from .official_scores import compute_scores
    from .review_points import VERSION
    from .review_store import ReviewStore
    days = ['2026-12-03','2026-12-04','2026-12-07']
    store = ReviewStore(tmp_path)
    with store.connect() as db:
        store.calendar(db,days)
        for day in days:
            store.put(db,'facts',day,dict(date=day,limit_up=5,complete=True,
                stocks=[dict(code=str(i),boards=2) for i in range(5)]))
        store.put(db,'universe',days[-1],dict(rows={str(i):dict(change=4.5) for i in range(5)}))
        store.put(db,'scores',days[-1],dict(version=VERSION,ice=7,climax=3))
        from .official_scores import score_basis
        from .review_store import packed
        members = {str(i):2 for i in range(5)}
        basis = score_basis(days[-2], members, set(members), {c:(100,4.5) for c in members},5,4)
        db.execute('INSERT INTO score_basis_closes VALUES(?,?)',(days[-1],packed(basis)))
        # The pre-upgrade close had already been processed.
        db.execute('DELETE FROM score_pending')
    compute_scores(store)
    result = preview_v2(tmp_path,asof=days[-1],recent=1)
    row, = result['rows']
    assert row['old'] == [7,3] and row['items'][7][1:] == [0,2]
    assert len(result['styles']) == 5 and row['lamps'][0] == [0,2]
    with store.connect() as db:
        official = store.get(db,'scores',days[-1])
        assert official['version']==VERSION19 and official['items']==row['items']
        assert official['lamps']==row['lamps'] and official['tags']==row['tags']


def test_tags_do_not_change_score_and_history_gaps_do_not_create_first_day():
    items = [['',0,w] for w in WEIGHTS]
    data = dict(market=115,share=1.25,height=5,elastic=dict(one_word=25))
    past = [dict(market=100,share=1)] * 5
    row = summarize(items,data,past,[0,0])
    assert row['totals'] == [0,19] and row['lamps'] == [[0,2]]*5
    assert '放量启动高潮' in row['tags'] and '一致透支高潮' not in row['tags']
    assert '放量启动高潮' not in summarize(items,data,past[:4],[0,0])['tags']
    row = summarize(items,dict(data,elastic={}),past,[None,None],[0,1])
    assert row['streaks'][1] is None and row['streak_min'][1] == 2
    assert '一致透支高潮' in row['tags'] and '放量启动高潮' not in row['tags']


@pytest.mark.parametrize('changes,expected', [
    ([10,1,-1],[0,0]), ([10,1,0],[0,0]), ([1.8,1.8,1.8],[0,0]), ([2,3,4],[0,1]),
    ([2,3,4.01],[0,2]), ([-1,-1.4,-3],[0,0]), ([-2,-3,-4],[1,0]),
    ([-2,-3,-4.01],[2,0]), ([3,3],[None,None]),
])
def test_theme_unanimity(changes,expected):
    top = [dict(name=str(i),strength=10-i,change=v) for i,v in enumerate(changes)]
    assert points({'theme':{'top':top}},[])[9][1:] == expected


@pytest.mark.parametrize('sealed,broken,ice,hot', [
    (57,43,2,0), (58,42,1,0), (65,35,0,0), (83,17,0,0),
    (8301,1699,0,1), (87,13,0,1), (8701,1299,0,2),
    (59,0,0,0), (60,12,0,1), (60,0,0,2),
    (5,1,None,0), (59,None,None,0), (60,None,None,None), (None,5,None,None),
])
def test_seal_calibration(sealed,broken,ice,hot):
    assert points(dict(seal_lu=sealed,broken=broken),[])[2][1:]==[ice,hot]


def test_existing_19_point_scores_refresh_after_seal_revision(tmp_path):
    from .official_scores import compute_scores
    from .review_store import ReviewStore

    store = ReviewStore(tmp_path)
    day = '2026-12-04'
    with store.connect() as db:
        store.put(db,'facts',day,dict(limit_up=59,broken=0))
    compute_scores(store)
    with store.connect() as db:
        old = store.get(db,'scores',day)
        old.pop('rules_revision')
        old['climax'] = 2
        store.put(db,'scores',day,old)
    compute_scores(store)
    with store.connect() as db:
        updated = store.get(db,'scores',day)
        assert updated['climax'] == 0 and updated['items'][2][2] == 0


def test_turnover_uses_mean_of_daily_ratios_and_strict_boundaries():
    history=[dict(amount=10,market_yuan=100)]*4 + [dict(amount=100,market_yuan=10000)]
    def score(amount,past):
        return points(dict(amount=amount,market_yuan=1000),past)[5][1:]
    assert score(19,history)==[1,0] and score(20,history)==[0,0]
    assert score(14,[])==[1,0] and score(15,[])==[None,0]
    assert score(52,[])==[0,None] and score(53,[])==[0,1]
    assert score(50,[dict(amount=2,market_yuan=100)]*5)==[0,1]


@pytest.mark.parametrize('a,b,result',[(0,6,[1,0]),(1,-1,[2,0]),(4,-1,[0,1])])
def test_ladder_direction(a,b,result):
    assert points(dict(y1=a,y2=b,promotion=10),[])[7][1:]==result


def test_extreme_clearance_requires_three_formal_and_four_leaning():
    items = [['',0,0] for _ in WEIGHTS]
    for i in [3,8,9,10]:
        items[i][1] = 1
    def tags():
        return summarize(items,dict(market=85),[dict(market=100)]*5,[0,0])['tags']
    assert '全风格极致出清' not in tags()
    for i in [3,8,9]:
        items[i][1] = 2
    assert '全风格极致出清' in tags()
    items[10][1]=0
    assert '全风格极致出清' not in tags()


@pytest.mark.parametrize('micro,move,pos,down,expected',[
    (-2,5,20,3500,False), (-2.01,4.01,6,3500,True), (-3,2.51,16,3500,True),
    (-3,2.5,16,3500,False), (-3,4,15,3500,False), (-3,5,20,3499,False),
    (None,5,20,4000,False),
])
def test_capacity_drain(micro,move,pos,down,expected):
    items=[['',0,0] for _ in WEIGHTS]
    items[7][1]=1
    data=dict(down=down,cap=dict(n=20,avg=move,pos=pos),elastic=dict(micro=dict(change=micro,source='开盘啦微盘股指数')))
    assert ('大票抽血小票' in summarize(items,data,[],[0,0])['tags']) == expected
    items[7][1]=0
    assert '大票抽血小票' not in summarize(items,data,[],[0,0])['tags']


def test_micro_prefers_index_then_smallest_400_and_uses_yesterday_capacity_roster():
    today = {f'600{i:03}':('A',i,10+i,i+1) for i in range(401)}
    today['000001']=('*ST测试',80,10,1)
    caps = {c:(i+1,i+1) for i,c in enumerate(today) if c.startswith('60')}
    assert micro_close([],today,caps)['change']==199.5
    caps['600399']=(399,402)
    assert not basket(caps)[0]
    assert micro_close([],today) is None
    assert not verified_micro(dict(change=2,source='非 ST 流通市值最小 400 股等权'))
    assert micro_close([dict(name='微盘股指数',change=-3,code='803010')],today)['change']==-3
    prev = {c:(r[0],0,5000-r[2],r[3]) for c,r in today.items() if c.startswith('60')}
    result=capacity_turnover(prev,today)
    assert result['today_yuan']==sum(range(10,30)) and result['amount_cohort_change']==9.5
    assert capacity_turnover(prev,today,['wrong']) is None


def test_micro_proxy_ranks_ordinary_value_and_excludes_st(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from .micro_close import MicroHistory
    today = {f'920{i:03}': ('股票', i/100, 1000, 1, []) for i in range(401)}
    today['920401'] = ('*ST测试', -10, 500, 1, ['北交所'])
    # Actual free floats are equal, but the first stock has the largest ordinary float.
    caps = {code: i+1 for i,code in enumerate(today)}
    caps['920000'] = 1000
    with ThreadPoolExecutor(2) as workers:
        history = MicroHistory(None, workers)
        monkeypatch.setattr(history, '_plate', lambda day, plate: caps if plate=='801375' else {})
        result = history.close('2026-12-04', [dict(name='其他题材',code='801001'),
                                               dict(name='题材成分',code='801375')], today)
    assert result['n'] == 400 and result['change'] == 2.005
    assert '920000' not in result['codes'] and '920401' not in result['codes']
    assert verified_micro(result)


def test_21_point_archive_does_not_replace_legacy(tmp_path):
    from .official_scores import compute_scores
    from .review_store import ReviewStore
    store=ReviewStore(tmp_path)
    day='2026-12-04'
    with store.connect() as db:
        store.put(db,'scores',day,dict(version='emotion-21-v2',ice=17))
        store.put(db,'facts',day,dict(up=4801))
    compute_scores(store)
    compute_scores(store,refresh=[day])
    with store.connect() as db:
        assert db.execute("SELECT json_extract(body,'$.ice') FROM scores_21_archive WHERE day=?",(day,)).fetchone()[0]==17
        assert store.get(db,'legacy_scores',day) is None
        assert store.get(db,'scores',day)['version']==VERSION


def test_unconfirmed_startup_does_not_generate_exhaustion():
    items=[['',0,w] for w in WEIGHTS]
    tags=summarize(items,dict(height=4,elastic=dict(one_word=25)),[],[0,0])['tags']
    assert '一致透支高潮' not in tags and '放量启动高潮' not in tags


def test_actual_one_price_and_exhaustion_count_are_independent():
    items = [['',0,w] for w in WEIGHTS]
    def row(gap, actual):
        return summarize(items,dict(height=6,market=100,limit_gap=gap,elastic=dict(one_word=actual)),
                         [dict(market=100)]*5,[0,0])
    result = row(31,7)
    assert result['limit_gap']==31 and result['one_word']==7
    assert '一致透支高潮' in result['tags']
    assert '一致透支高潮' not in row(24,31)['tags']
    assert '一致透支高潮' not in row(None,31)['tags']


def test_micro_index_checks_identity_date_and_close():
    from .micro_close import index_close
    packet=dict(code='803010',day='20261118',preclose_px=100,trend=[['15:00',98]])
    def fetch(**overrides):
        return index_close(SimpleNamespace(_post=lambda *_:dict(packet,**overrides)), '2026-11-18')
    assert fetch()['change']==-2
    assert fetch(code='803011') is None and fetch(day='20261117') is None
    assert fetch(trend=[['14:59',98]]) is None


def test_prior_returns_require_explicit_board_level_and_traded_quotes():
    from .official_scores import score_basis
    boards={str(i):2 if i<3 else 1 for i in range(5)}
    boards.update(suspended=2, unknown=None)
    quotes={c:(100,3) for c in boards}
    quotes.update(unknown=(200,-50),suspended=(0,0))
    result=score_basis('2026-06-29',boards,{'0'},quotes,168,137)
    assert (result['y1'],result['y2'],result['promotion'])==(3,3,25)
