import json
from datetime import datetime

from .official_scores import compute_scores, yesterday
from .point_preview import preview
from .review_jobs import ReviewJobs
from .emotion_v2 import VERSION
from .review_store import ReviewStore
from .review_sync import save_scores


def test_migration_and_repeat_sync(tmp_path):
    store=ReviewStore(tmp_path)
    d="2026-12-04"
    with store.connect() as db:
        store.put(db,"scores",d,dict(date=d,ice=22,climax=3,published=True,subs={}))
        store.put(db,"facts",d,dict(date=d,down=4801,up=100,limit_up=50,broken=50,
                                   kpl_drawdown=16,stocks=[],leaders_wind=dict(a=-4,b=-4,c=-4)))
    compute_scores(store)
    with store.connect() as db:
        score=store.get(db,"scores",d)
        assert (score["version"],score["max_score"],score["ice"],score["climax"])==(VERSION,19,5,0)
        assert len(score["items"])==11 and len(score["subs"]["ice"])==3
        assert store.get(db,"scores_v1",d)["max_score"]==16
        assert store.get(db,"legacy_scores",d)["ice"]==22
        version=store.publication(db,d)
    assert preview(tmp_path)["rows"][0]["old"]==[22,3]
    compute_scores(store,refresh=[d])
    with store.connect() as db:
        assert store.publication(db,d)==version
    save_scores(store,[dict(date=d,ice=11,climax=1,subs={})],fill_only=True)
    save_scores(store,[dict(date=d,ice=11,climax=1,subs={})],fill_only=False)
    with store.connect() as db:
        assert store.get(db,"scores",d)==score
        assert store.get(db,"legacy_scores",d)["ice"]==22


def test_yesterday_sample_and_calendar(tmp_path):
    pool=dict(complete=True,stocks=[dict(code=str(i),boards=2 if i<3 else 1) for i in range(5)])
    quotes={str(i):{"change":float(i)} for i in range(5)}
    assert yesterday(pool,quotes,1,5)==2 and yesterday(pool,quotes,2,3)==1
    assert yesterday(dict(pool,complete=False),quotes,1,5) is None
    del quotes["2"]
    assert yesterday(pool,quotes,2,3) is None
    store=ReviewStore(tmp_path)
    with store.connect() as db:
        store.calendar(db,["2026-12-04","2026-12-07","2026-12-08"])
    jobs=ReviewJobs(tmp_path)
    assert jobs.due(datetime(2026,12,7,10))==["2026-12-04"]
    assert jobs.due(datetime(2026,12,7,16))==["2026-12-04","2026-12-07"]


def test_collect_missing_yesterday_returns_with_capacity_already_stored(tmp_path, monkeypatch):
    from . import official_scores as scorer
    prev, day = "2026-12-03", "2026-12-04"
    store = ReviewStore(tmp_path)
    with store.connect() as db:
        store.calendar(db, [prev, day])
        store.put(db, "facts", prev, dict(complete=True, stocks=[dict(code="000001", boards=2)]))
        store.put(db, "facts", day, dict(stocks=[]))
        db.execute("INSERT INTO capacity_closes VALUES(?,?)", (day,"{}"))
    seen = []
    def quotes(source, requested, wind):
        seen.append(requested)
        return {f"{i:06d}": (100*i, -2.0) for i in range(1,12)}
    monkeypatch.setattr(scorer, "close_quotes", quotes)
    monkeypatch.setattr(scorer.limit_turnover, "totals", lambda _: {day: 1})
    for module in (scorer.non_st_limits, scorer.theme_strength):
        monkeypatch.setattr(module, "backfill", lambda *args: None)
    from types import SimpleNamespace
    source = SimpleNamespace(fetch_rise_fall=lambda _: dict(limit_up=11, natural_limit_up=9),
                             fetch_resumption=lambda *a, **kw: dict(complete=True, themes=[]))
    assert scorer.collect_score_inputs(store, source, day) == []
    assert seen == [day]
    with store.connect() as db:
        assert store.get(db, "universe", day)["rows"]["000001"]["change"] == -2.0
        assert tuple(db.execute("SELECT market_yuan,top10_yuan,stock_count FROM turnover_closes").fetchone()) == (6600,6500,11)

def test_turnover_series_is_dated_and_excludes_non_stock_codes(tmp_path):
    from .official_scores import save_market_turnover
    from .review_data import chart_series

    store = ReviewStore(tmp_path)
    days = ["2026-12-02", "2026-12-03", "2026-12-04"]
    with store.connect() as db:
        store.calendar(db, days)
    quotes = {f"60000{i}": (10, 0) for i in range(10)}
    quotes.update({"920001": (20, 0), "510300": (1000, 0)})
    save_market_turnover(store, days[0], quotes)
    save_market_turnover(store, days[2], quotes)
    with store.connect() as db:
        series = chart_series(db, days[1])
        assert db.execute("SELECT hs_yuan FROM turnover_closes WHERE day=?",(days[0],)).fetchone()[0]==100
    assert [(row["day"], row["market_yuan"], row["top10_yuan"]) for row in series] == [
        (days[0], 120, 110), (days[1], None, None)]
