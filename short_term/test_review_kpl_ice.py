import pytest

from .review_store import ReviewStore
from .review_score import _ice_dims
from .review_sync import compute_scores, import_popular_core, import_wind_close, ingest


@pytest.mark.parametrize("avg,expected", [(-2.999, 0), (-3, 1), (-5.5, 1.5), (-8, 2), (-10, 2)])
def test_wind_ice_threshold(avg, expected):
    rows = [(avg, False)] * 3
    assert _ice_dims(None, None, rows, "", wind=True)[0]["score"] == expected
    if avg == -3:
        assert _ice_dims(None, None, rows, "")[0]["score"] == 0


def test_current_wind_only_affects_16_point_comparison(tmp_path):
    store = ReviewStore(tmp_path)
    day = "2026-12-04"
    fact = dict(date=day, complete=False, stocks=[], kpl_drawdown=49)
    ingest(store, fact)
    compute_scores(store)
    with store.connect() as db:
        before = store.get(db, "scores", day)
    rows = [dict(code=c, change=v) for c, v in
            [("000001", -10), ("000002", -5), ("000003", 0)]]
    packet = dict(day=day, source="开盘啦人气核心", session="close",
                  complete=True, total=3, rows=rows + rows[:1])
    wind = dict(day=day, source="开盘啦801225", verified=True, complete=True,
                total=3, rows=[dict(r, quote_day=day, change=-8) for r in rows])
    with pytest.raises(ValueError):
        import_wind_close(store, day, dict(wind, rows=wind["rows"][:-1]))
    import_wind_close(store, day, wind)
    compute_scores(store)
    with store.connect() as db:
        fallback = store.get(db, "scores", day)
        comparison = store.get(db, "scores_v1", day)
    assert fallback["ice"] == before["ice"] == 1 and fallback["climax"] == before["climax"]
    assert "gainers" in fallback["missing_reasons"]
    assert next(r for r in comparison["subs"]["ice"] if r["key"] == "wind")["score"] == 2
    for invalid in [dict(day="2026-12-03"), dict(total=4), dict(complete=False),
                    dict(rows=rows + [dict(code="000001", change=5)])]:
        with pytest.raises(ValueError):
            import_popular_core(store, day, dict(packet, **invalid))
    import_popular_core(store, day, packet)
    ingest(store, dict(date=day, complete=False, stocks=[]))
    compute_scores(store)
    with store.connect() as db:
        score = store.get(db, "scores", day)
    dims = {r["key"]: r for r in score["subs"]["ice"]}
    assert "wind" not in dims and "gainers" not in dims
    assert dims["drawdown"]["reading"].startswith("49 只") and score["ice"] == 1
    assert score["climax"] == before["climax"]


def test_zero_drawdowns_is_not_missing(tmp_path):
    store = ReviewStore(tmp_path)
    day = "2026-12-04"
    ingest(store, dict(date=day, complete=False, stocks=[], kpl_drawdown=0))
    compute_scores(store)
    with store.connect() as db:
        score = store.get(db, "scores", day)
    assert score["ice"] == 0
    assert [r["key"] for r in score["subs"]["ice"]] == ["drawdown"]
