import pytest

from .sources.base import SourceError
from .ten_day_source import PreviewSource
from .test_review import DAYS, client, view, write  # noqa: F401


def test_range_requests_original_dates_and_returns_unmodified_vendor_values():
    class Source:
        def _post(self, url, args):
            assert args["DStart"] == "2026-09-01" and args["DEnd"] == "2026-12-03"
            return {"List": [["000001", "甲", 0, -2.75], ["000002", "乙", 999, 0],
                             ["600001", "丙", 0, 61.1], ["600002", "丁", 0, "—"]]}
    values = PreviewSource.node_returns(Source(), "2026-09-01", "2026-12-03",
                                        {"000001", "000002", "600001", "600002"})
    assert values == {"000001": -2.75, "000002": 0, "600001": 61.1}


@pytest.mark.parametrize("override", [
    {"DEnd":"2026-12-02"}, {"DStart":"2026-11-30"}, {"Count":2},
    {"List":[]}, {"List":[["600111","一",0,1]]*2}, {"List":[["600111","一",0,"nan"]]},
    {"List":[["600111","一",0,False]]},
])
def test_wrong_dates_and_invalid_packets_are_not_cached(override):
    class Source:
        def _post(self, url, args):
            return {"List":[["600111","一",0,12]], **override}
    with pytest.raises(SourceError):
        PreviewSource.node_returns(Source(), "2026-11-27", "2026-12-03", {"600111"})


def test_interval_is_cached_per_node_and_observation_not_private_workspace(client, monkeypatch):
    start, day = DAYS[0], DAYS[4]
    write(client,start,{"node":{"confirmed":True,"start":True}}).raise_for_status()
    calls=[]
    def fetch(self,a,b,codes):
        calls.append((a,b))
        return {"600111":7.65 if a==b else 0}
    monkeypatch.setattr(PreviewSource,"node_returns",fetch)
    url="/api/short-term/review/node-quotes"
    params=dict(day=day,start=start,scope="range")
    assert client.post(url, params=params,headers={"X-Review-Key":"b"*64}).status_code==422
    assert client.post(url, params={**params,"day":DAYS[5]}).status_code==422
    assert view(client,day)["nodeRangePending"]
    for _ in range(2):
        assert client.post(url,params=params).json()["values"]=={"600111":0,"600112":None}
    assert calls==[(start,day)]
    assert not view(client,day)["nodeRangePending"]
    assert client.post(url,params={**params,"day":start}).json()["values"]["600111"]==7.65
    write(client,DAYS[1],{"node":{"confirmed":True,"start":True}}).raise_for_status()
    assert all(row["return_node"] is None for row in view(client,day)["members"])
    assert client.post(url,params=params).status_code==422


def test_failed_manual_refresh_preserves_cache_and_unrelated_quotes(client, monkeypatch):
    start,day=DAYS[0],DAYS[4]
    write(client,start,{"node":{"confirmed":True,"start":True}}).raise_for_status()
    url="/api/short-term/review/node-quotes"
    def unavailable(*args,**kwargs):
        raise SourceError("offline")
    monkeypatch.setattr(PreviewSource,"fetch_interval_leaders",unavailable)
    monkeypatch.setattr(PreviewSource,"node_returns",lambda *_: {"600111":-3.2})
    params=dict(day=day,start=start,scope="all")
    first=client.post(url,params=params).json()["members"]
    assert next(s for s in first if s["code"]=="600111")["return_node"]==-3.2
    monkeypatch.setattr(PreviewSource,"node_returns",unavailable)
    result=client.post(url,params=params).json()
    assert any("节点区间" in warning for warning in result["warnings"])
    assert result["members"]==first


def test_custom_range_keeps_node_pool_and_default_values(client, monkeypatch):
    start, day = DAYS[1], DAYS[4]
    write(client, start, {"node":{"confirmed":True,"start":True}}).raise_for_status()
    store = client.app.state.short_term.review
    with store.connect() as db:
        facts = store.get(db, "facts", DAYS[0])
        facts["stocks"] = []
        store.put(db, "facts", DAYS[0], facts)
    calls = []
    def fetch(self, a, b, codes):
        calls.append((a, b, codes))
        return {"600111":len(calls)}
    monkeypatch.setattr(PreviewSource, "node_returns", fetch)
    service = client.app.state.short_term.node_quotes
    monkeypatch.setattr(service, "CUSTOM_LIMIT", 1)
    url = "/api/short-term/review/node-quotes"
    params = dict(start=start, day=day, scope="range")
    client.post(url, params=params).raise_for_status()
    original = view(client, day)
    assert original["rangeDays"] == DAYS[:5]
    custom = dict(params, begin=DAYS[0], end=DAYS[2])
    for _ in range(2):
        r = client.post(url, params=custom).json()
        assert r["values"] == {"600111":2,"600112":None}
        assert (r["begin"], r["end"]) == (DAYS[0], DAYS[2])
    assert len(calls) == 2 and calls[-1][2] == {"600111","600112"}
    assert view(client, day)["members"] == original["members"]
    write(client,DAYS[2],{"node":{"confirmed":True,"start":True}}).raise_for_status()
    assert client.post(url,params=custom).status_code == 422
    assert client.post(url,params=dict(custom,start=DAYS[2])).json()["values"]["600111"] == 3
    assert list(service.custom) == [(DAYS[2], DAYS[0], DAYS[2])]


def test_custom_range_after_observation_uses_original_pool_at_close(client, monkeypatch):
    from datetime import datetime
    from . import review_api
    from .clock import TZ

    start, day, end = DAYS[1], DAYS[4], DAYS[5]
    write(client, start, {"node":{"confirmed":True,"start":True}}).raise_for_status()
    original = view(client, day)
    assert end not in original["rangeDays"]
    params = dict(day=day, start=start, begin=start, end=end, scope="range")
    url = "/api/short-term/review/node-quotes"
    assert client.post(url, params=params).status_code == 422
    monkeypatch.setattr(review_api, "now", lambda: datetime(2026, 11, 30, 15, tzinfo=TZ))
    assert view(client, day)["rangeDays"][-1] == end

    def fetch(self, begin, finish, codes):
        assert (begin, finish) == (start, end)
        assert codes == {s["code"] for s in original["members"]}
        return {"600111": 8.2}

    monkeypatch.setattr(PreviewSource, "node_returns", fetch)
    result = client.post(url, params=params)
    result.raise_for_status()
    assert result.json()["values"]["600111"] == 8.2
    assert view(client, day)["members"] == original["members"]


def test_both_endpoints_before_node_use_the_confirmed_pool(client, monkeypatch):
    node, day = DAYS[3:5]
    write(client, node, {"node":{"confirmed":True,"start":True}}).raise_for_status()
    store = client.app.state.short_term.review
    with store.connect() as db:
        for d in DAYS[:2]:
            facts = store.get(db, "facts", d)
            facts["stocks"] = []
            store.put(db, "facts", d, facts)
    original = view(client, day)["members"]
    def fetch(self, begin, end, codes):
        assert [begin,end] == DAYS[:2]
        assert codes == {s["code"] for s in original}
        return {"600112":-2.4}
    monkeypatch.setattr(PreviewSource, "node_returns", fetch)
    response = client.post("/api/short-term/review/node-quotes", params=dict(
        start=node, day=day, begin=DAYS[0], end=DAYS[1], scope="range"))
    response.raise_for_status()
    assert response.json()["values"] == {"600111":None,"600112":-2.4}
    assert view(client, day)["members"] == original


def test_custom_rejects_invalid_intervals_and_never_uses_another_cache(client, monkeypatch):
    write(client,DAYS[0],{"node":{"confirmed":True,"start":True}}).raise_for_status()
    url = "/api/short-term/review/node-quotes"
    base = dict(day=DAYS[4], start=DAYS[0], scope="range")
    monkeypatch.setattr(PreviewSource, "node_returns", lambda *_: {"600111":-4.2})
    client.post(url,params=base).raise_for_status()
    for extra in [dict(begin=DAYS[0]), dict(end=DAYS[1]),
                  dict(begin=DAYS[2],end=DAYS[1]), dict(begin=DAYS[0],end=DAYS[5]),
                  dict(begin="2026-11-22",end=DAYS[2])]:
        assert client.post(url,params=dict(base,**extra)).status_code == 422
    def fail(*_):
        raise SourceError("offline")
    monkeypatch.setattr(PreviewSource, "node_returns", fail)
    r = client.post(url,params=dict(base,begin=DAYS[1],end=DAYS[1])).json()
    assert r["warnings"] and not r["values"]
    assert client.post(url,params=base).json()["values"]["600111"] == -4.2
