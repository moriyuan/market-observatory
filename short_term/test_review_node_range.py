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
