import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from . import review_api
from .api import Dashboard
from .app import create_app
from .clock import TZ
from .live_broadcast import BroadcastService
from .review_quotes import actual_turnover
from .review_legacy import _kline_stats
from .review_store import ReviewStore
from .review_sync import compute_scores, import_legacy, ingest, save_scores
from .terminal import RefreshEngine

DAYS = [
    "2026-11-23",
    "2026-11-24",
    "2026-11-25",
    "2026-11-26",
    "2026-11-27",
    "2026-11-30",
    "2026-12-01",
]


def populate(store):
    with store.connect() as db:
        store.calendar(db, DAYS)
    for day in DAYS[:-1]:
        stocks = [
            dict(
                code="600111",
                name="一",
                theme="芯片",
                boards=2,
                time="09:30",
                change=10,
            ),
            dict(
                code="600112",
                name="二",
                theme="芯片",
                boards=1,
                time="10:00",
                change=10,
            ),
        ]
        ingest(
            store,
            dict(
                date=day,
                stocks=stocks,
                complete=True,
                highest=2,
                source="测试",
                strength=[],
                up=4000,
                down=300,
                limit_up=2,
                limit_down=0,
                broken=4,
            ),
        )
    with store.connect() as db:
        store.put(
            db,
            "universe",
            DAYS[5],
            dict(
                complete=True,
                rows={
                    "600113": dict(
                        code="600113",
                        name="仅20日",
                        theme="芯片",
                        return_10d=30,
                        return_20d=50.01,
                        change=-4,
                    ),
                    "600114": dict(
                        code="600114",
                        name="边界",
                        theme="芯片",
                        return_10d=50,
                        return_20d=50,
                        change=3,
                    ),
                },
            ),
        )


@pytest.fixture
def client(tmp_path, monkeypatch):
    for cls, method in [
        (Dashboard, "track"),
        (RefreshEngine, "schedule"),
        (BroadcastService, "schedule"),
    ]:
        monkeypatch.setattr(cls, method, lambda service: service.stop.wait())
    monkeypatch.setattr(
        review_api, "now", lambda: datetime(2026, 11, 30, 10, tzinfo=TZ)
    )
    app = create_app(tmp_path)
    with TestClient(app, base_url="http://localhost") as c:
        populate(app.state.short_term.review)
        c.headers.update(
            {"X-Review-Key": "a" * 64, "X-Preview-Token": app.state.short_term.token}
        )
        yield c


def write(client, day, note, revision=0, **options):
    return client.post(
        "/api/short-term/review/note",
        params=dict(day=day),
        json=dict(note=note, revision=revision, **options),
    )


def view(client, day):
    return client.get("/api/short-term/review/data", params=dict(day=day)).json()


def test_private_judgment_choices_reusable_without_changing_history(client):
    day, later = DAYS[4:6]
    node = dict(start=True, confirmed=True, tags=["拐点"], carriers=["芯片"],
                theme_states={"芯片": "分歧转强"}, forms=["连板接力", "趋势加速"])
    extra = dict(states=[" 分歧转强 ", "分歧转强"], forms=["趋势加速", "连板接力"])
    for _ in range(2):
        saved = write(client, day, dict(node=node), judgment_additions=extra)
        assert saved.json()["revision"] == 1
    model = view(client, later)
    library = model["judgment_choices"]
    assert library["states"].count("分歧转强") == library["forms"].count("连板接力") == 1
    assert "趋势加速" in library["forms"] and "趋势加速" not in library["states"]
    assert not model["note"].get("node", {}).get("theme_states")
    assert not model["note"].get("node", {}).get("forms")
    cleared = dict(node, confirmed=False, theme_states={}, forms=["连板接力"])
    assert write(client, day, {"node": cleared}, 1).is_success
    old = view(client, day)["note"]
    assert old["node"]["forms"] == node["forms"] and old["node"]["theme_states"] == node["theme_states"]
    assert write(client, day, {"node": cleared}, old["rev"], judgment_additions={}).is_success
    model = view(client, day)
    assert model["note"]["node"]["theme_states"] == {} and model["note"]["plan_version"] == 0
    card = client.get("/api/short-term/review/archive", params={"start": day}).json()["days"][0]
    assert card["themes"][0]["state"] == "分歧转强" and card["forms"] == node["forms"]
    assert model["judgment_choices"] == library
    public = client.get("/api/short-term/review/data", params={"day": day, "market_only": True})
    assert "judgment_choices" not in public.json()
    client.headers["X-Review-Key"] = "b" * 64
    other = view(client, day)["judgment_choices"]
    assert "分歧转强" not in other["states"] and "趋势加速" not in other["forms"]
    assert write(client, day, dict(node=node)).status_code == 422


def test_judgment_choice_validation_and_atomic_conflict(client):
    day = DAYS[4]
    assert write(client, day, {"node": {"assessment": "先保存"}}).is_success
    for name in [" ", "字" * 25, "待标注", "＋ 新增状态", "跨\n行"]:
        assert write(client, day, {}, 1, judgment_additions={"states": [name]}).status_code == 422
    extra = {"states": ["二次启动"], "forms": ["二次启动"]}
    assert write(client, day, {}, 0, judgment_additions=extra).status_code == 409
    model = view(client, day)
    assert all("二次启动" not in names for names in model["judgment_choices"].values())
    assert model["note"]["rev"] == 1
    assert write(client, day, {}, 1, judgment_additions=extra).is_success
    assert all("二次启动" in names for names in view(client, day)["judgment_choices"].values())


def test_structured_plan_history_and_private_mode_library(client):
    day, target = DAYS[2:4]
    legacy = {"market": "指数判断\n第二行", "themes": "1、主线\n2、备选", "modes": "模式和说明"}
    def submit(plan, rev, **options):
        return write(client, day, {"plan": {"target": target, **plan}}, rev,
                     plan_action="confirm", **options)

    old = submit(legacy, 0).json()
    draft = {**legacy, "node_expectation": "回流", "market_outlook": "放量确认",
             "mainlines": [{"name": "算力"}, {"outlook": "等确认"}, {"name": " "}],
             "selected_modes": ["高位接力", "轮动确认", "轮动确认"]}
    new = submit(draft, old["revision"], plan_outlook_version=2,
                 plan_mode_additions=[" 轮动确认 ", "轮动确认"]).json()
    plan = new["published_plan"]
    assert new["plan_version"] == 2
    assert plan["mainlines"] == [{"name": "算力", "outlook": ""}, {"name": "", "outlook": "等确认"}]
    assert plan["selected_modes"] == ["高位接力", "轮动确认"]
    for field, value in legacy.items():
        assert plan[field] == value
    repeated = submit(draft, new["revision"], plan_outlook_version=2).json()
    assert repeated["plan_version"] == 2
    assert submit(legacy, repeated["revision"]).json()["published_plan"] == plan
    history = client.get("/api/short-term/review/plan/history", params={"day": day}).json()
    assert history[1]["plan"]["themes"] == legacy["themes"]
    assert history[1]["plan"]["mainlines"] == []
    assert view(client, target)["plan_mode_library"] == ["轮动确认"]
    assert "plan_mode_library" not in client.get("/api/short-term/review/data",
                                                  params={"day": day, "market_only": True}).json()
    client.headers["X-Review-Key"] = "b" * 64
    assert view(client, target)["plan_mode_library"] == []


def test_refill_uses_observation_date_preserves_pool_and_is_private(
    client, monkeypatch
):
    from .review_node_quotes import PreviewSource, SourceError

    day, start = DAYS[4], DAYS[0]
    assert (
        write(client, start, {"node": {"start": True, "confirmed": True}}).status_code
        == 200
    )
    store = client.app.state.short_term.review
    with store.connect() as db:
        fact = store.get(db, "facts", day)
        fact["stocks"] = []
        store.put(db, "facts", day, fact)
    seen = []

    def window(self, requested, n, directory):
        seen.append(requested)
        if len(seen) == 2:
            raise SourceError("供应商未归档")
        code = "600111" if len(seen) == 1 else "600112"
        return dict(
            end=requested,
            start=requested,
            directory=[dict(code=code, name="样本", price=10, return_1d=0)],
        )

    monkeypatch.setattr(PreviewSource, "fetch_interval_leaders", window)
    endpoint = "/api/short-term/review/node-quotes"
    params = dict(day=day, start=start)
    for known, added, missing in ((1, 1, 1), (1, 0, 1), (2, 1, 0), (2, 0, 0)):
        res = client.post(endpoint, params=params)
        assert res.status_code == 200
        obj = res.json()
        assert (obj["known"], obj["added"], obj["missing"]) == (known, added, missing)
        assert [s["code"] for s in obj["members"]] == ["600111", "600112"]
        assert obj["members"][0]["change"] == 0
    assert seen == [day] * 3
    assert (
        client.post(
            endpoint, params=params, headers={"X-Review-Key": "b" * 64}
        ).status_code
        == 422
    )
    assert (
        client.post(
            endpoint, params=params, headers={"X-Preview-Token": "wrong"}
        ).status_code
        == 403
    )
    assert (
        client.post(endpoint, params=dict(start=start, day=DAYS[-1])).status_code == 422
    )
    assert len(view(client, day)["members"]) == 2


def test_node_ranges_refill_independently_without_overwriting_existing_returns(client, monkeypatch):
    from .review_node_quotes import PreviewSource
    import datetime
    store = client.app.state.short_term.review
    day, start = DAYS[4], DAYS[0]
    assert write(client,start,{"node":{"start":True,"confirmed":True}}).status_code == 200
    history = [datetime.date.fromisoformat(day)-datetime.timedelta(days=i) for i in range(36)]
    history = [d.isoformat() for d in history if d.weekday()<5]
    with store.connect() as db:
        store.calendar(db,sorted(history))
        store.put(db,"universe",day,{"rows":{"600111":{"return_10d":0,"change":1}}})
    seen=[]

    def fetch(self, requested, window, directory):
        assert requested==day and directory
        seen.append(window)
        return dict(start=history[window-1],end=start if seen==[10,20] else day,
                    directory=[{"name":"样本","code":code,f"return_{window}d":-window}
                               for code in ("600111","600112","600113")])

    monkeypatch.setattr(PreviewSource,"fetch_interval_leaders",fetch)
    def refill():
        r=client.post("/api/short-term/review/node-quotes",params=dict(day=day,start=start))
        assert r.status_code==200
        return {s["code"]:s for s in r.json()["members"]}
    first=refill()
    assert first["600111"]["return_10d"]==0 and first["600112"]["return_10d"]==-10
    assert all(s["return_20d"] is None for s in first.values())
    assert refill()["600111"]["return_20d"]==-20
    assert refill()["600111"]["change"]==1
    assert seen==[10,20,20]
    assert len(view(client,day)["members"])==2
    assert all(s["return_20d"] is None for s in view(client,start)["members"])


def test_one_missing_interval_keeps_other_ranks_and_quotes(tmp_path):
    from .review_sync import fetch_market
    from .sources.base import SourceError

    store = ReviewStore(tmp_path)
    day = DAYS[4]
    with store.connect() as db:
        store.put(db, "heights", day, {"ten": {"name": "原榜首"}})
        store.put(db, "universe", day, {"rows": {"600111": {"actual_turnover": 12}}})

    class Intervals:
        def fetch_interval_leaders(self, d, n, directory):
            if n == 10:
                raise SourceError("空区间")
            row = dict(
                code="600111", name="一", theme="芯片", price=22, **{f"return_{n}d": n}
            )
            return dict(
                directory=[row],
                rows=[row],
                scope="测试",
                basis="日历",
                trading_days=[day],
                universe_count=1,
            )

    fetch_market(store, Intervals(), day)
    with store.connect() as db:
        h = store.get(db, "heights", day)
        assert h["ten"]["name"] == "原榜首" and h["twenty"]["return_20d"] == 20
        q = store.get(db, "universe", day)["rows"]["600111"]
        assert (q["change"], q["return_20d"], q["actual_turnover"]) == (1, 20, 12)


def test_dated_sector_membership_includes_nonsealed_height_stock(client):
    from .review_data import detail
    from .sources.base import SourceError
    from .ten_day_source import PreviewSource

    day = DAYS[5]
    source = PreviewSource()
    pages = {0: [["600113", "仅20日"]], 1: [["600114", "边界"]]}
    source._post = lambda host, params: {
        "Day": [day],
        "Count": 2,
        "list": pages[params["Index"]],
    }
    try:
        book = source.review_members(day, "801464")
        source._post = lambda *args: {
            "Day": [DAYS[3]],
            "Count": 1,
            "list": [["600113", "错日"]],
        }
        with pytest.raises(SourceError):
            source.review_members(day, "801464")
    finally:
        source.close()
    store = client.app.state.short_term.review
    with store.connect() as db:
        u = store.get(db, "universe", day)
        u["theme_books"] = {"算力": book}
        store.put(db, "universe", day, u)
        result = detail(db, day, "算力")
    assert result["membership_count"] == 2
    assert [r["code"] for r in result["rows"]] == ["600113"]
    assert result["rows"][0]["hits"] == ["20日 >50%"]


def test_nodes_top_five_sources_and_isolation(client):
    for i, carrier in enumerate(["旧主线", "芯片", "算力", "机器人"]):
        assert write(
            client,
            DAYS[i],
            dict(
                node=dict(
                    start=True, confirmed=True, carriers_ready=True, carriers=[carrier]
                )
            ),
        ).is_success
    data = view(client, DAYS[5])
    assert (
        data["nodeDays"][0] == DAYS[3] and data["themes"][0]["origin"]["day"] == DAYS[1]
    )
    assert len(data["members"]) == 2
    note = {"origins": {"芯片": DAYS[0]}}
    assert write(client, DAYS[5], note).is_success
    assert view(client, DAYS[5])["themes"][0]["origin"] == {
        "day": DAYS[0],
        "kind": "手选",
    }
    assert write(client, DAYS[5], {"origins": {}}, 0).status_code == 409
    assert write(client, DAYS[5], {"origins": {"芯片": DAYS[6]}}, 1).status_code == 422
    assert write(
        client,
        DAYS[3],
        dict(node=dict(start=True, confirmed=False, carriers=["草稿"])),
        1,
    ).is_success
    assert view(client, DAYS[5])["nodeDays"][0] == DAYS[3]
    client.headers["X-Review-Key"] = "b" * 64
    assert view(client, DAYS[5])["nodeDays"] == []
    assert view(client, DAYS[5])["note"] == {}


def test_theme_union_partial_evidence_and_confirmed_plan(client):
    table = client.get(
        "/api/short-term/review/theme", params={"day": DAYS[5], "name": "芯片"}
    ).json()
    assert set(r["code"] for r in table["rows"]) == {"600111", "600113"}
    only = next(r for r in table["rows"] if r["code"] == "600113")
    assert only["time"] == "" and only["turnover"] is None and only["change"] == -4
    assert len(table["pool"]) == 2
    assert write(
        client,
        DAYS[4],
        dict(plan=dict(target=DAYS[5], confirmed=True, actions="条件 A")),
    ).is_success
    assert (
        write(
            client, DAYS[4], dict(plan=dict(target=DAYS[6], confirmed=True)), 1
        ).status_code
        == 422
    )
    assert (
        len(
            client.get(
                "/api/short-term/review/history", params=dict(day=DAYS[4])
            ).json()
        )
        == 1
    )


def test_ordered_trade_ideas_keep_legacy_text_and_confirmed_snapshot(
    client, monkeypatch
):
    from . import review_store

    day, target = DAYS[4:6]
    stamp = [datetime.fromisoformat(day + "T18:00:00").replace(tzinfo=TZ)]
    monkeypatch.setattr(review_store, "now", lambda: stamp[0])
    assert write(client, day, {"plan": {"actions": "原有计划原文"}}).is_success
    with client.app.state.short_term.review.connect() as db:
        # The fixture starts with a historical revision written before the new field existed.
        db.execute(
            "UPDATE notes SET body=json_remove(body,'$.plan.trade_ideas') WHERE day=? AND rev=1",
            (day,),
        )
    initial = view(client, day)["note"]["plan"]
    assert "trade_ideas" not in initial and initial["actions"] == "原有计划原文"

    first = {
        "stock": "杭州解百",
        "reason": "板块承接",
        "mode": "自己的模式",
        "condition": "观察回流",
        "position": "1～2成",
    }
    second = {**first, "condition": "放量后再确认", "position": "15%"}
    draft = {"stock": "", "reason": "先记逻辑", "mode": "", "condition": "", "position": ""}
    ideas = [first, second, draft]
    assert write(
        client,
        day,
        {"plan": {"trade_ideas": [first, second, {"reason": "先记逻辑"}]}},
        1,
    ).is_success
    saved = view(client, day)["note"]["plan"]
    assert saved["trade_ideas"] == ideas and saved["actions"] == "原有计划原文"
    # A legacy client confirms the plan without knowing about the ordered rows.
    assert write(
        client,
        day,
        {"plan": {"confirmed": True, "target": target, "actions": "旧版调整原文"}},
        2,
    ).is_success
    stamp[0] = datetime.fromisoformat(target + "T09:15:01").replace(tzinfo=TZ)
    assert write(
        client,
        day,
        {"plan": {"confirmed": True, "target": target, "trade_ideas": []}},
        3,
    ).is_success
    latest = view(client, day)["note"]["plan"]
    assert latest["trade_ideas"] == [] and latest["actions"] == "旧版调整原文"
    previous = view(client, target)["prevPlan"]
    assert previous["day"] == day and previous["plan"]["trade_ideas"] == ideas
    assert previous["plan"]["actions"] == "旧版调整原文"
    history = client.get("/api/short-term/review/history", params={"day": day}).json()
    assert [r["revision"] for r in history] == [4, 3, 2, 1]
    assert [r["note"]["plan"].get("trade_ideas") for r in history] == [
        [],
        ideas,
        ideas,
        None,
    ]
    invalid = write(client, day, {"plan": {"trade_ideas": [{"stock": 600814}]}}, 4)
    assert invalid.status_code == 422 and view(client, day)["note"]["rev"] == 4


def test_plan_autosave_cannot_publish_and_late_confirmation_cannot_rewrite_prior(client, monkeypatch):
    from . import review_store

    day, target = DAYS[4:6]
    stamp = [datetime.fromisoformat(day + "T18:30:00").replace(tzinfo=TZ)]
    monkeypatch.setattr(review_store, "now", lambda: stamp[0])
    plan = dict(market="初稿", target=target, confirmed=True, trade_ideas=[{"stock": "甲", "position": "一成"}])
    draft = write(client, day, {"plan": plan}, plan_action="draft").json()
    assert draft["published_plan"] is None and not view(client, day)["note"]["plan"]["confirmed"]
    first = write(client, day, {"plan": plan}, draft["revision"], plan_action="confirm").json()
    assert first["published_plan_revision"] == 2 and first["published_plan"]["trade_ideas"][0]["position"] == "一成"
    modified = dict(plan, market="修订中", comparison="盘后补记", trade_ideas=[])
    assert write(client, day, {"plan": modified}, 2, plan_action="draft").is_success
    reloaded = view(client, day)["note"]
    assert not reloaded["plan"]["confirmed"] and reloaded["plan"]["market"] == "修订中"
    assert reloaded["plan"]["comparison"] == "盘后补记" and reloaded["published_plan"] == first["published_plan"]
    prior = view(client, target)["prevPlan"]
    assert prior["plan"] == first["published_plan"] and prior["stamp"] == stamp[0].isoformat()
    stale = write(client, day, {"plan": plan}, 2, plan_action="confirm")
    assert stale.status_code == 409
    invalid = write(client, day, {"plan": dict(modified, target=DAYS[6])}, 3, plan_action="confirm")
    assert invalid.status_code == 422 and view(client, day)["note"]["rev"] == 3
    stamp[0] = datetime.fromisoformat(target + "T09:15:00").replace(tzinfo=TZ)
    second = write(client, day, {"plan": modified}, 3, plan_action="confirm").json()
    assert second["published_plan_revision"] == 4 and second["published_plan"]["market"] == "修订中"
    assert view(client, target)["prevPlan"] == prior
    assert view(client, day)["note"]["plan"]["confirmed"]
    history = client.get("/api/short-term/review/history", params={"day": day}).json()
    assert [r["note"]["published_plan_revision"] for r in history] == [4, 2, 2, None]
    same = write(client, day, {"plan": dict(modified, comparison="另补一条")}, 4, plan_action="draft").json()
    assert same["published_plan_revision"] == 4 and view(client, day)["note"]["plan"]["confirmed"]


def test_plan_history_counts_only_changed_submissions(client):
    day, target = DAYS[4:6]
    history_url = "/api/short-term/review/plan/history"
    params = {"day": day}
    plan = {"market": "原计划", "target": target}
    draft = write(client, day, {"plan": plan}, plan_action="draft").json()
    assert client.get(history_url, params=params).json() == []
    first = write(client, day, {"plan": plan}, draft["revision"], plan_action="confirm").json()
    assert first["plan_version"] == 1
    assert write(client, day, {"plan": plan}, draft["revision"], plan_action="confirm").json()["plan_version"] == 1

    modified = dict(plan, market="修订", comparison="单独补记")
    draft = write(client, day, {"plan": modified}, first["revision"], plan_action="draft").json()
    restored = write(client, day, {"plan": dict(plan, comparison="盘后对照")},
                     draft["revision"], plan_action="confirm").json()
    assert restored["plan_version"] == 1
    private_edit = write(client, day, {"node": {"assessment": "仅修改当日判断"}},
                         restored["revision"], plan_action="draft").json()
    assert view(client, day)["note"]["plan_version"] == 1
    assert write(client, day, {"plan": modified}, draft["revision"], plan_action="confirm").status_code == 409
    second = write(client, day, {"plan": modified}, private_edit["revision"], plan_action="confirm").json()
    assert second["plan_version"] == 2
    history = client.get(history_url, params=params).json()
    assert [(r["version"], r["plan"]["market"]) for r in history] == [(2, "修订"), (1, "原计划")]
    assert all(r["plan"]["target"] == target and r["stamp"] and "comparison" not in r["plan"] and "note" not in r for r in history)
    assert client.get(history_url, params={"day": target}).json() == []
    assert client.get(history_url, params=params, headers={"X-Review-Key": "b" * 64}).json() == []


def test_plan_history_folds_legacy_confirmed_echoes(client):
    day, target = DAYS[4:6]
    plan = {"target": target, "confirmed": True, "actions": "旧版计划"}
    write(client, day, {"plan": plan}).raise_for_status()
    write(client, day, {"plan": dict(plan, comparison="盘后")}, 1).raise_for_status()
    write(client, day, {"plan": dict(plan, confirmed=False, actions="未提交")}, 2).raise_for_status()
    with client.app.state.short_term.review.connect() as db:
        db.execute("UPDATE notes SET body=json_remove(body,'$.published_plan','$.published_plan_revision') WHERE day=?", (day,))
    history = client.get("/api/short-term/review/plan/history", params={"day": day}).json()
    assert [(r["version"], r["revision"], r["plan"]["actions"]) for r in history] == [(1, 1, "旧版计划")]
    assert view(client, day)["note"]["plan_version"] == 1


def test_legacy_confirmed_revision_recovered_after_older_editor_started_a_draft(client):
    day, target = DAYS[4:6]
    assert write(client, day, {"plan": {"market": "确认版本", "confirmed": True, "target": target}}).is_success
    assert write(client, day, {"plan": {"market": "旧版草稿", "target": target}}, 1).is_success
    with client.app.state.short_term.review.connect() as db:
        db.execute("UPDATE notes SET body=json_remove(body,'$.published_plan','$.published_plan_revision') WHERE day=?", (day,))
    restored = view(client, day)["note"]
    assert restored["published_plan"]["market"] == "确认版本" and restored["plan"]["market"] == "旧版草稿"
    history = client.get("/api/short-term/review/history", params={"day": day}).json()
    assert [entry["note"]["published_plan_revision"] for entry in history] == [1, 1]
    saved = write(client, day, {"node": {"assessment": "补记"}}, 2, plan_action="draft").json()
    assert saved["published_plan_revision"] == 1 and view(client, day)["note"]["plan"]["market"] == "旧版草稿"


def test_position_only_draft_survives_legacy_save_and_can_be_cleared(client):
    day = DAYS[4]
    first = {"stock": "同股", "condition": "回踩", "position": "15%"}
    second = {"stock": "同股", "condition": "回流", "position": "1～2成"}
    version = {"trade_idea_fields_version": 2}
    rows = [first, {"position": "待确认"}, second]
    assert write(client, day, {"plan": {"trade_ideas": rows}}, **version).is_success

    # The previous editor filters the position-only row and may omit the new field.
    legacy = [{"stock": "同股", "condition": "回流"}, {"stock": "同股", "condition": "回踩"}]
    assert write(client, day, {"plan": {"trade_ideas": legacy}}, 1).is_success
    saved = view(client, day)["note"]["plan"]["trade_ideas"]
    assert [row["position"] for row in saved] == ["1～2成", "待确认", "15%"]

    ambiguous = [{"stock": "同股", "condition": "已修改"}, legacy[1]]
    assert write(client, day, {"plan": {"trade_ideas": ambiguous}}, 2).status_code == 409
    assert view(client, day)["note"]["rev"] == 2
    assert write(client, day, {"plan": {"trade_ideas": [{**second, "position": ""}]}},
                 2, **version).is_success
    saved = view(client, day)["note"]["plan"]["trade_ideas"]
    assert len(saved) == 1 and saved[0]["position"] == ""

    assert write(client, day, {"plan": {"trade_ideas": [{"position": "2成"}]}}, 3, **version).is_success
    legacy_save = write(client, day, {"plan": {"trade_ideas": []}}, 4)
    assert legacy_save.is_success
    assert view(client, day)["note"]["plan"]["trade_ideas"][0]["position"] == "2成"
    assert write(client, day, {"plan": {"trade_ideas": []}}, legacy_save.json()["revision"], **version).is_success
    assert view(client, day)["note"]["plan"]["trade_ideas"] == []


def test_holdings_draft_preservation_deletion_and_target_day_review(client, monkeypatch):
    from . import review_store

    day, target = DAYS[4:6]
    stamp = [datetime.fromisoformat(day + "T18:30:00").replace(tzinfo=TZ)]
    monkeypatch.setattr(review_store, "now", lambda: stamp[0])
    holding = {"stock": "甲", "position": "一成半", "expectation": "放量后观察",
               "response": "观察同组回流\n  强于预期再处理"}
    partial = {"stock": "", "position": "", "expectation": "", "response": "先记下应对条件"}
    plan = {"target": target, "holdings": [holding, {"response": partial["response"]}],
            "trade_ideas": [{"stock": "甲", "position": "两成"}]}
    new_editor = {"trade_idea_fields_version": 3}
    published = write(client, day, {"plan": plan}, plan_action="confirm", **new_editor).json()
    assert published["published_plan"]["holdings"] == [holding, partial]
    assert published["published_plan"]["trade_ideas"][0]["position"] == "两成"
    old_client = write(client, day, {"plan": {"comparison": "收盘补记", "target": target}},
                       published["revision"], plan_action="draft").json()
    assert old_client["published_plan_revision"] == published["revision"]
    stored = view(client, day)["note"]
    assert stored["plan"]["holdings"] == [holding, partial] and stored["opportunities"] == []

    draft = write(client, day, {"plan": {"target": target, "holdings": []}},
                  old_client["revision"], plan_action="draft", **new_editor).json()
    assert view(client, day)["note"]["plan"]["holdings"] == []
    assert draft["published_plan"]["holdings"] == [holding, partial]
    assert write(client, day, {"plan": plan}, old_client["revision"],
                 plan_action="confirm", **new_editor).status_code == 409
    unaware = write(client, day, {"plan": dict(plan, comparison="旧页面补记")},
                    draft["revision"], plan_action="draft", trade_idea_fields_version=2).json()
    assert unaware["published_plan"]["holdings"] == [holding, partial]
    assert view(client, day)["note"]["plan"]["holdings"] == []
    for legacy_plan in ({"target": target}, {"target": target, "holdings": []}):
        conflict = write(client, day, {"plan": legacy_plan}, unaware["revision"],
                         plan_action="confirm", trade_idea_fields_version=2)
        assert conflict.status_code == 409 and "新版复盘页" in conflict.json()["detail"]
    assert view(client, day)["note"]["rev"] == unaware["revision"]
    stamp[0] = datetime.fromisoformat(target + "T11:00:00").replace(tzinfo=TZ)
    cleared = write(client, day, {"plan": {"target": target, "holdings": []}},
                    unaware["revision"], plan_action="confirm", **new_editor).json()
    assert cleared["published_plan"]["holdings"] == []
    assert view(client, target)["prevPlan"]["plan"]["holdings"] == [holding, partial]
    route = "/api/short-term/review/history"
    history = client.get(route, params={"day": day}).json()
    assert [r["note"]["published_plan"]["holdings"] for r in history] == [
        [], [holding, partial], [holding, partial], [holding, partial], [holding, partial]]
    client.headers["X-Review-Key"] = "b" * 64
    assert view(client, day)["note"] == {} and not view(client, target)["prevPlan"]
    assert client.get(route, params={"day": day}).json() == []


def test_old_confirmed_snapshot_with_no_holdings_remains_same_publication(client):
    day, target = DAYS[4:6]
    plan = {"confirmed": True, "target": target, "market": "保持原预期"}
    first = write(client, day, {"plan": plan}, plan_action="confirm").json()
    with client.app.state.short_term.review.connect() as db:
        db.execute("UPDATE notes SET body=json_remove(body,'$.plan.holdings','$.published_plan.holdings') "
                   "WHERE day=?", (day,))
    old = view(client, day)["note"]
    assert old["plan"]["holdings"] == old["published_plan"]["holdings"] == []
    autosave = write(client, day, {"plan": dict(plan, comparison="补写对照")},
                     first["revision"], plan_action="draft").json()
    assert autosave["published_plan_revision"] == first["revision"]
    assert view(client, day)["note"]["plan"]["confirmed"]
    same = write(client, day, {"plan": dict(plan, holdings=[])},
                 autosave["revision"], plan_action="confirm").json()
    assert same["published_plan_revision"] == first["revision"]


def test_legacy_partial_position_on_identical_alternatives_is_ambiguous(client):
    day = DAYS[4]
    rows = [{"stock": "同股", "position": "10%"}, {"stock": "同股", "position": "20%"}]
    assert write(client, day, {"plan": {"trade_ideas": rows}}, trade_idea_fields_version=2).is_success
    assert write(client, day, {"plan": {"trade_ideas": [rows[1], {"stock": "同股"}]}}, 1).status_code == 409
    stored = view(client, day)["note"]["plan"]["trade_ideas"]
    assert [row["position"] for row in stored] == ["10%", "20%"]


def test_old_trade_idea_without_position_accepts_new_size(client):
    day = DAYS[4]
    assert write(client, day, {"plan": {"trade_ideas": [{"stock": "旧股票"}]}}).is_success
    with client.app.state.short_term.review.connect() as db:
        db.execute("UPDATE notes SET body=json_remove(body,'$.plan.trade_ideas[0].position') "
                   "WHERE day=? AND rev=1", (day,))
    row = view(client, day)["note"]["plan"]["trade_ideas"][0]
    assert "position" not in row
    assert write(client, day, {"plan": {"trade_ideas": [{**row, "position": "20%"}]}}, 1,
                 trade_idea_fields_version=2).is_success
    assert view(client, day)["note"]["plan"]["trade_ideas"][0]["position"] == "20%"
    assert write(client, day, {"plan": {"trade_ideas": [{"position": "a" * 151}]}}, 2).status_code == 422
    assert view(client, day)["note"]["rev"] == 2


def test_concurrent_old_and_new_plan_edits_require_matching_revision(client):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    day = DAYS[4]
    idea = {"stock": "杭州解百", "reason": "候选", "mode": "", "condition": "", "position": ""}
    assert write(
        client, day, {"plan": {"trade_ideas": [idea], "actions": "原文"}}
    ).is_success
    barrier = Barrier(2)

    def submit(plan):
        barrier.wait(timeout=5)
        return write(client, day, {"plan": plan}, 1).status_code

    edited = {**idea, "condition": "观察承接"}
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                submit, [{"actions": "旧客户端修改"}, {"trade_ideas": [edited]}]
            )
        )
    assert sorted(results) == [200, 409]
    note = view(client, day)["note"]
    assert note["rev"] == 2
    if results[0] == 200:
        assert note["plan"]["actions"] == "旧客户端修改" and note["plan"][
            "trade_ideas"
        ] == [idea]
    else:
        assert note["plan"]["actions"] == "原文" and note["plan"]["trade_ideas"] == [
            edited
        ]


def test_statistics_different_denominators(client):
    base = dict(
        mode="接力",
        version="1",
        rule="事前规则",
        exit_rule="约定退出",
        state="已触发可成交",
        sim_in=100,
        sim_cost=1,
    )
    items = []
    for i, (out, executed, state) in enumerate(
        [
            (106, True, "已触发可成交"),
            (96, False, "已触发可成交"),
            (101, False, "已触发可成交"),
            (None, False, "已触发可成交"),
            (None, False, "不可成交"),
        ]
    ):
        t = dict(
            base,
            code=f"60000{i}",
            sim_out=out,
            executed=executed,
            state=state,
            source="盘中登记",
        )
        if executed:
            t.update(real_in=100, real_out=105, real_cost=1)
        items.append(t)
    assert write(client, DAYS[5], {"opportunities": items}).is_success
    stats = client.get("/api/short-term/review/stats").json()
    assert (stats["sim"]["wins"], stats["sim"]["count"], stats["sim"]["flat"]) == (
        1,
        3,
        1,
    )
    assert stats["real"]["count"] == 1 and stats["real"]["mean"] == 4
    assert (stats["executed"], stats["eligible"]) == (1, 4)
    assert (
        write(client, DAYS[5], {"opportunities": items + [items[0]]}, 1).status_code
        == 422
    )


def test_import_preserves_legacy_and_actual_turnover_checks(tmp_path):
    store = ReviewStore(tmp_path)
    populate(store)
    row = dict(
        date=DAYS[0], ice=14, climax=2, source="pool", subs=dict(ice=[], climax=[])
    )
    save_scores(store, [row])
    compute_scores(store)
    with store.connect() as db:
        assert store.get(db, "legacy_scores", DAYS[0])["ice"] == 14
    q = dict(
        day="20261130",
        code="600814",
        real=dict(
            last_px=10,
            total_amount=100,
            circulation_amount=100000,
            circulation_value=1000000,
            actualcirculation_value=500000,
            turnover_ratio=10,
            time=150100000,
        ),
    )
    assert actual_turnover(q, "600814", DAYS[5]) == 20
    assert actual_turnover(q, "600814", DAYS[0]) is None
    q["real"]["total_amount"] = 10000
    assert actual_turnover(q, "600814", DAYS[5]) is None


def test_half_year_import_preserves_existing_records_and_reports_shortfall(tmp_path):
    import gzip
    import json
    from .review_sync import import_close_history

    store = ReviewStore(tmp_path)
    day, existing = DAYS[:2]
    stock = dict(code="600001", name="甲", boards=2, theme="芯片")
    partial = dict(date=day, stocks=[stock], limit_up=2, highest=2, complete=False, source="收盘池")
    closed = dict(partial, date=existing, complete=True, limit_up=1)
    ingest(store, dict(closed, source="本机收盘"))
    with store.connect() as db:
        store.put(db, "universe", existing, {"rows": {}, "scope": "本机报价"})
        store.write(db, "owner", day, 0, {"memo": "私人复盘"})
    archive = tmp_path / "history.json.gz"
    def write_packet(rows):
        with gzip.open(archive, "wt", encoding="utf-8") as fp:
            json.dump(dict(rows=rows, universes={existing: {"rows": {}}}), fp)

    write_packet([partial, dict(closed, stocks=[stock, stock])])
    with pytest.raises(ValueError, match="涨停池校验失败"):
        import_close_history(store, archive)
    with store.connect() as db:
        assert store.get(db, "facts", day) is None
    write_packet([partial, closed])
    score = dict(date=day, ice=11, climax=3, source="pool", subs=dict(ice=[], climax=[]))
    save_scores(store, [score])
    for _ in range(2):
        import_close_history(store, archive)
        save_scores(store, [dict(score, ice=8)], fill_only=True)
    with store.connect() as db:
        assert store.get(db, "facts", day) == partial
        assert store.get(db, "facts", existing)["source"] == "本机收盘"
        assert store.get(db, "universe", existing)["scope"] == "本机报价"
        assert store.get(db, "legacy_scores", day)["ice"] == 11
        assert db.execute("SELECT count(*) FROM pool_versions").fetchone()[0] == 2
        assert store.notes(db, "owner")[day]["memo"] == "私人复盘"


def test_resumption_partial_requires_explicit_opt_in_and_checked_stock_counts():
    from .sources.kaipanla import KaipanlaSource
    from .sources.base import SourceError

    item = ["600001", "甲", None, None, 10, None, None, None, 0, "2连板"] + [None] * 8
    packet = {"nums": dict(ZT=2, DT=0, SZJS=50, XDJS=70),
              "list": [dict(ZSCode="x", ZSName="芯片", StockList=[item], num=1)]}
    source = KaipanlaSource()
    try:
        with pytest.raises(SourceError, match="覆盖不足"):
            source._parse_resumption(packet, DAYS[0])
        result = source._parse_resumption(packet, DAYS[0], allow_partial=True)
        assert result["complete"] is False and result["themes"][0]["stocks"][0]["boards"] == 2
        packet["nums"]["ZT"] = 0
        with pytest.raises(SourceError, match="覆盖不足"):
            source._parse_resumption(packet, DAYS[0], allow_partial=True)
    finally:
        source.close()


def test_read_only_legacy_missing_inputs(tmp_path):
    import json
    from contextlib import closing

    path = tmp_path / "archive.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE snapshots(id INTEGER PRIMARY KEY,kind,trade_date,mode,payload)"
        )
        db.execute(
            "INSERT INTO snapshots VALUES(1,?,?,?,?)",
            ("market", DAYS[0], "close", json.dumps({"stats": {"down": 4200}})),
        )
        db.execute("CREATE TABLE emotion_scores(trade_date,ice,climax,source,subs)")
        db.execute(
            "INSERT INTO emotion_scores VALUES(?,?,?,?,?)",
            (DAYS[1], 1, 7, "pool", '{"ice":[],"climax":[]}'),
        )
    original = path.read_bytes()
    store = ReviewStore(tmp_path)
    import_legacy(store, path)
    with store.connect() as db:
        row = store.get(db, "legacy_scores", DAYS[0])
        assert row["ice"] > 0 and row["climax"] is None
        assert store.get(db, "legacy_scores", DAYS[1])["published"]
    assert path.read_bytes() == original
    facts = _kline_stats([{"code": "600111", "price": 10, "change": 10}])
    assert all(facts[k] is None for k in ["drawdown", "broken", "lu_amount"])


def test_pool_revisions_are_dated_and_latest_read_is_private(client):
    store = client.app.state.short_term.review
    day = DAYS[0]
    with store.connect() as db:
        fact = store.get(db, "facts", day)
    fact["stocks"] = fact["stocks"][:1]
    ingest(store, fact)
    ingest(store, fact)
    url = "/api/short-term/review/pool"
    current = client.get(url, params={"day": day}).json()
    assert len(current["stocks"]) == 1 and [
        r["revision"] for r in current["versions"]
    ] == [2, 1]
    assert (
        len(client.get(url, params={"day": day, "revision": 1}).json()["stocks"]) == 2
    )
    assert (
        client.get("/api/short-term/review/data").headers["cache-control"]
        == "private, no-store"
    )


def test_chart_history_keeps_names_and_local_close_together(client):
    from .review_sync import import_board_history

    store = client.app.state.short_term.review
    old = "2026-11-20"
    packet = {"source": "kline", "tiers": [{"boards": 4, "names": ["甲", "乙", "甲"]}]}
    import_board_history(store, [dict(packet, date=d) for d in (old, DAYS[0])])
    with store.connect() as db:
        assert store.get(db, "heights", old)["leaders"] == ["甲", "乙"]
        assert store.get(db, "heights", old)["board_source"] == "原系统日 K 近似回补"
        assert store.get(db, "heights", DAYS[0])["leaders"] == ["一"]
    assert client.get("/api/short-term/review/score", params={"day": old}).json() == {}


def test_full_chart_links_keep_review_day_and_load_without_private_workspace(client):
    import json
    import re

    day = DAYS[0]
    root = "/api/short-term/review"
    client.headers.pop("X-Review-Key")
    page = client.get(root, params={"day": day}).text
    for kind in ("emotion", "height"):
        href = f"./review/chart?kind={kind}&amp;day={day}"
        assert page.count(f'href="{href}"') == 2
        response = client.get(root + "/chart", params={"day": day, "kind": kind})
        assert response.is_success and 'id="largeCurve"' in response.text
        model = json.loads(
            re.search(r'id="curveModel">(.*?)</script>', response.text).group(1)
        )
        assert set(model) == {"day", "series", "score"}
        assert model["day"] == model["series"][-1]["day"] == day


def test_themes_and_tiers_share_row_with_date_review_entry(client):
    page = client.get("/api/short-term/review").text
    for name in ("mainThemes", "tiers", "dailyReview", "openDaily"):
        assert page.count(f'id="{name}"') == 1
    assert page.index('id="day"') < page.index('id="openDaily"') < page.index('id="marketEvidence"')
    assert page.index('id="dailyReview"') < page.index('id="mainThemes"') < page.index('id="tiers"') < page.index('id="cycleTrail"')
    assert 'id="dailyContent"' not in page and 'id="dailyJournal"' not in page
    assert '主线与梯队</a>' in page and '#dailyJournal' in page
    assert 'id="styles"' not in page and "$('styles')" not in page


def test_cycle_cards_follow_confirmed_starts_and_owner(client):
    default = view(client, DAYS[5])["cycle"]
    assert default["start"] is None
    assert [row["day"] for row in default["days"]] == DAYS[1:6]
    node = dict(
        confirmed=True,
        start=True,
        tags=["拐点", "分歧"],
        carriers=["芯片", "手填"],
        leaders="人工龙头",
        theme_states={"芯片": "回流", "手填": "分歧"},
    )
    assert write(client, DAYS[4], {"node": node}).is_success
    assert write(
        client, DAYS[4], {"node": dict(node, confirmed=False, theme_states={})}, 1
    ).is_success
    track = view(client, DAYS[5])["cycle"]
    assert track["start"] == DAYS[4]
    a, b = track["days"]
    assert [a["day"], b["day"]] == [DAYS[4], DAYS[5]]
    assert a["breadth"] == dict(up=4000, down=300, limit_up=2, limit_down=0)
    assert a["tags"] == ["拐点", "分歧"] and a["leaders"] == "人工龙头"
    chip, manual = a["themes"]
    assert (
        chip["state"] == "回流"
        and chip["scope"] == "涨停池领涨"
        and len(chip["leaders"]) == 2
    )
    assert chip["count"] == 2 and chip["delta"] == 0
    assert manual["state"] == "分歧" and not manual["leaders"]
    assert b["themes"][0]["state"] is None and b["themes"][0]["scope"] == "成分领涨"
    assert write(
        client, DAYS[5], {"node": dict(confirmed=True, start=True, tags=["主升"])}
    ).is_success
    assert [d["day"] for d in view(client, DAYS[5])["cycle"]["days"]] == [DAYS[5]]
    assert view(client, DAYS[4])["cycle"]["start"] == DAYS[4]
    # An archived trading day with no close facts remains visible after crossing the month.
    missing = view(client, DAYS[6])["cycle"]["days"][-1]
    assert all(value is None for value in missing["breadth"].values())
    assert (
        missing["day"] == DAYS[6]
        and missing["indices"] == {}
        and missing["themes"] == []
    )
    client.headers["X-Review-Key"] = "b" * 64
    assert view(client, DAYS[5])["cycle"]["start"] is None


def test_cycle_index_pair_requires_matching_symbol_and_verified_prior():
    from .review_indices import closing_rows

    symbol = "sh000001"
    bars = [
        [DAYS[0], "ignored", "100"],
        [DAYS[1], "ignored", "98"],
        [DAYS[3], "ignored", "102"],
    ]
    packet = {"code": 0, "data": {symbol: {"day": bars}}}
    assert closing_rows(packet, symbol, list(zip(DAYS[1:], DAYS))) == [
        (DAYS[1], symbol, 98, 100, -2.0)
    ]
    with pytest.raises(KeyError):
        closing_rows(packet, "sz399006", [])
    bars.append(bars[0])
    with pytest.raises(ValueError):
        closing_rows(packet, symbol, [])


def test_cycle_scores_share_dated_archive_and_preserve_missing_and_zero(client):
    start, later, missing = DAYS[2:5]
    store = client.app.state.short_term.review
    assert write(client, start, {"node": {"start": True, "confirmed": True}}).is_success
    with store.connect() as db:
        store.put(db, "scores", start, dict(ice=0, climax=20.5, source="kline",
                                            subs={"ice": [{"key": "x"}], "climax": []}))
        store.put(db, "scores", later, dict(ice=4, source="pool"))

    def cards():
        response = client.get("/api/short-term/review/archive", params={"start": start})
        return {row["day"]: row["score"] for row in response.json()["days"]}

    rows = cards()
    assert rows[start] == dict(ice=0, climax=20.5, source="kline", ice_n=1, climax_n=0)
    assert rows[later]["ice"] == 4 and rows[later]["climax"] is None
    assert rows[missing]["ice"] is None and rows[missing]["climax"] is None
    for point in view(client, missing)["series"]:
        if point["day"] in rows:
            assert all(rows[point["day"]][k] == point[k] for k in ("ice", "climax", "source"))
    with store.connect() as db:
        store.put(db, "scores", later, dict(ice=5, climax=0, source="pool"))
    assert cards()[later]["climax"] == 0 and cards()[start] == rows[start]


def test_daily_index_sync_fills_star50_gaps_without_replacing_older_closes(client, monkeypatch):
    from types import SimpleNamespace
    from . import review_indices

    store = client.app.state.short_term.review
    with store.connect() as db:
        db.execute("INSERT INTO review_indices VALUES(?,?,?,?,?)", (DAYS[1], "sh000688", 104, 100, 4))
        fact = store.get(db, "facts", DAYS[2])
        fact.update(complete=False, limit_up=53, down=None)
        store.put(db, "facts", DAYS[2], fact)

    requests = {}
    def get(url, params, timeout):
        symbol, _, first, last, count, _ = params["param"].split(",")
        requests[symbol] = int(count)
        bars = [[day, None, 100+i] for i, day in enumerate(DAYS) if first <= day <= last]
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"code":0, "data":{symbol:{"day":bars}}})

    monkeypatch.setattr(review_indices.requests, "get", get)
    review_indices.archive_indices(store, DAYS[3], 1, fill_gaps=True)
    assert requests["sh000688"] == 3
    days = {d["day"]:d for d in view(client, DAYS[3])["cycle"]["days"]}
    assert days[DAYS[1]]["indices"]["sh000688"] == 4
    assert days[DAYS[2]]["indices"]["sh000688"] == 0.99
    assert days[DAYS[2]]["breadth"] == dict(up=4000, down=None, limit_up=53, limit_down=0)
    review_indices.archive_indices(store, DAYS[3], 1, fill_gaps=True)
    assert set(requests.values()) == {2}


def test_archive_migration_split_revoke_and_private_history(client):
    root = "/api/short-term/review"
    store = client.app.state.short_term.review
    early, middle, later = DAYS[0], DAYS[2], DAYS[4]

    def mark(day, enabled=True, rev=0):
        return write(client, day, {"node": {"confirmed": True, "start": enabled}}, rev)

    assert mark(early).is_success
    with store.connect() as db:
        db.execute("DELETE FROM cycle_archives")
        db.execute("DELETE FROM sync_state WHERE key='cycle_archives_v1'")
    ReviewStore(store.path.parent)
    assert mark(later).is_success

    def listing():
        result = client.get(
            root + "/data", params={"day": DAYS[1], "overview": "true"}
        ).json()
        assert "cycle" not in result
        return result["archives"]

    assert [a["start"] for a in listing()] == [later, early]
    assert [a["end"] for a in listing()] == [DAYS[5], DAYS[3]]
    desc = root + "/archive?start=" + early
    assert client.post(
        desc, json={"revision": 0, "description": "第一轮观察"}
    ).is_success
    assert (
        client.post(desc, json={"revision": 0, "description": "过期修改"}).status_code
        == 409
    )
    assert client.post(
        desc, json={"revision": 1, "description": "收盘后补记"}
    ).is_success
    data = client.get(desc).json()
    assert (
        data["name"] == "2026.11.23周期"
        and [d["day"] for d in data["days"]] == DAYS[:4]
    )
    assert mark(middle).is_success
    assert client.get(desc).json()["end"] == DAYS[1]
    assert mark(early, False, 1).is_success
    retired = client.get(desc).json()
    assert (
        retired["status"] == "起点已撤销"
        and retired["description"] == "收盘后补记"
        and not retired["days"]
    )
    assert mark(early, True, 2).is_success and len(listing()) == 3
    assert (
        len(client.get(root + "/archive/history", params={"start": early}).json()) == 2
    )
    client.headers["X-Review-Key"] = "b" * 64
    assert not listing() and client.get(desc).status_code == 404
    assert (
        client.post(desc, json={"revision": 2, "description": "跨空间"}).status_code
        == 404
    )


def test_cycle_overview_preserves_old_body_and_versions_only_real_edits(client):
    start = DAYS[4]
    write(client, start, {"node": {"confirmed": True, "start": True}}).raise_for_status()
    url = "/api/short-term/review/archive"
    params = {"start": start}
    client.post(url, params=params, json={"description": "旧描述", "revision": 0}).raise_for_status()
    with client.app.state.short_term.review.connect() as db:
        db.execute("DELETE FROM cycle_overviews")
    assert client.get(url, params=params).json()["description"] == "旧描述"
    assert client.get(url, params=params).json()["headline"] == ""
    mark = {"start": 1, "end": 3, "bold": True, "color": "red"}
    body = dict(revision=1, description="旧描述", mainline="🔎算力", leaders="甲、乙",
                height="6板", formats={"mainline": [mark]})
    for _ in range(2):
        assert client.post(url, params=params, json=body).json()["revision"] == 2
    assert client.post(url, params=params, json=dict(body, leaders="丙")).status_code == 409
    client.post(url, params=params, json={"description": "旧端修改", "revision": 2}).raise_for_status()
    result = client.get(url, params=params).json()
    assert result["mainline"] == body["mainline"] and result["formats"] == body["formats"]
    assert result["headline"] == body["mainline"]
    rows = client.get(url + "/history", params=params).json()
    assert [r["body"] for r in rows] == ["旧端修改", "旧描述", "旧描述"]
    assert rows[1]["leaders"] == "甲、乙" and rows[1]["height"] == "6板"
    assert client.get(url + "/history", params=params, headers={"X-Review-Key": "b"*64}).json() == []


def test_phase_boundaries_survive_old_editors_and_parent_cycle_changes(client):
    start = DAYS[0]
    write(client, start, {"node": {"start": True, "confirmed": True}}).raise_for_status()
    url = "/api/short-term/review/archive"
    params = {"start": start}
    phases = [dict(start=start, name="启动"), dict(start=DAYS[2], name="分化"),
              dict(start="2026-11-28", name="回流")]
    payload = dict(description="原文", revision=0, phases=phases)
    for _ in range(2):
        assert client.post(url, params=params, json=payload).json()["revision"] == 1
    assert client.post(url, params=params, json=dict(payload, phases=[])).status_code == 409
    client.post(url, params=params, json={"description": "旧客户端编辑", "revision": 1}).raise_for_status()
    write(client, DAYS[3], {"node": {"start": True, "confirmed": True}}).raise_for_status()
    data = client.get(url, params=params).json()
    assert data["end"] == DAYS[2] and data["phases"] == phases
    shortened = dict(payload, revision=2, phases=phases[:2])
    assert client.post(url, params=params, json=shortened).status_code == 422
    phases[1]["name"] = "调整"
    client.post(url, params=params, json=dict(payload, revision=2)).raise_for_status()
    write(client, DAYS[3], {"node": {"start": False, "confirmed": True}}, 1).raise_for_status()
    with client.app.state.short_term.review.connect() as db:
        ReviewStore.put(db, "facts", DAYS[6], {"date": DAYS[6], "stocks": []})
    restored = client.get(url, params=params).json()
    assert restored["end"] == DAYS[6] and restored["phases"] == phases
    history = client.get(url + "/history", params=params).json()
    assert [row["phase_end"] for row in history] == [DAYS[2], DAYS[5], DAYS[5]]
    assert history[1]["phases"][1]["name"] == "分化"
    client.post(url, params=params, json=dict(payload, revision=3, phases=[])).raise_for_status()
    assert not client.get(url, params=params).json()["phases"]
    assert not client.get(url + "/history", params=params, headers={"X-Review-Key":"b"*64}).json()


def test_phase_intervals_require_order_and_a_trading_day(client):
    start = DAYS[4]
    write(client, start, {"node": {"start": True, "confirmed": True}}).raise_for_status()
    url = "/api/short-term/review/archive?start=" + start
    for starts in ([DAYS[5]], [start, start], [start, DAYS[6]], [start, DAYS[5], "2026-11-28"],
                   [start, "2026-11-28", "2026-11-29"]):
        body = dict(description="", revision=0, phases=[dict(start=day) for day in starts])
        assert client.post(url, json=body).status_code == 422
    assert client.get(url).json()["revision"] == 0
    write(client, DAYS[5], {"node": {"start": True, "confirmed": True}}).raise_for_status()
    client.post(url, json=dict(description="", revision=0, phases=[dict(start=start)])).raise_for_status()
    assert client.get(url).json()["phases"] == [dict(start=start, name="")]


def test_journal_format_only_edits_are_versioned_and_validated(client):
    url = "/api/short-term/review/journal"
    params = {"day": DAYS[5]}
    mark = {"start": 1, "end": 3, "bold": True, "color": "blue"}
    group = dict(theme="算力", evidence="🔎回流")
    body = dict(revision=0, market="🔎回流", profit="分化", groups=[group])
    client.post(url, params=params, json=body).raise_for_status()
    styled = dict(body, revision=1, formats={"market": [mark]},
                  groups=[dict(group, formats={"evidence": [mark]})])
    assert client.post(url, params=params, json=styled).json()["revision"] == 2
    assert client.post(url, params=params, json=body).json()["revision"] == 2
    for marks in ([dict(mark, end=4)], [mark, mark], [dict(mark, color="url(example)")]):
        bad = dict(styled, revision=2, formats={"market": marks})
        assert client.post(url, params=params, json=bad).status_code == 422
    clear = dict(styled, revision=2, formats={})
    assert client.post(url, params=params, json=clear).json()["revision"] == 3
    rows = client.get(url + "/history", params=params).json()
    assert len(rows) == 3 and "formats" not in rows[0]["journal"]
    assert rows[1]["journal"]["formats"]["market"] == [mark]
    assert rows[0]["journal"]["groups"][0]["formats"]["evidence"] == [mark]


def test_profit_group_states_share_only_the_choice_library(client):
    root = "/api/short-term/review"
    day = DAYS[4]
    url = root + "/journal?day=" + day
    node = {"confirmed": True, "start": True, "theme_states": {"芯片": "启动"}}
    assert write(client, day, {"node": node}).is_success
    groups = [dict(theme="芯片",form="趋势",state="分歧"),
              dict(theme="芯片",form="接力",state="分歧转强")]
    payload = dict(revision=1,groups=groups,state_additions=["分歧转强","未选中"])
    assert client.post(url,json=payload).json()["revision"]==2
    assert client.post(url,json=payload).json()["revision"]==2
    assert "未选中" not in client.get(url).json()["states"]
    assert "分歧转强" in view(client,DAYS[5])["judgment_choices"]["states"]
    assert "分歧转强" not in client.get(url,headers={"X-Review-Key":"b"*64}).json()["states"]
    note = view(client,day)["note"]
    assert note["node"]["theme_states"]=={"芯片":"启动"} and note["plan_version"]==0
    card = client.get(root+"/archive",params={"start":day}).json()["days"][0]
    assert [g["state"] for g in card["journal"]["groups"]]==["分歧","分歧转强"]
    legacy = [dict(theme=g["theme"],form=g["form"]) for g in groups]
    assert client.post(url,json=dict(revision=2,groups=legacy)).json()["revision"]==2
    assert client.post(url,json=dict(revision=2,groups=[])).status_code==409
    groups[0]["state"]=""
    assert client.post(url,json=dict(payload,revision=2)).json()["revision"]==3
    history = client.get(root+"/journal/history",params={"day":day}).json()
    assert "state" not in history[0]["journal"]["groups"][0]
    assert history[1]["journal"]["groups"][0]["state"]=="分歧"
    assert client.post(url,json=dict(revision=3,groups=[],state_additions=[])).is_success


def test_failed_journal_cannot_register_states(client):
    url="/api/short-term/review/journal?day="+DAYS[4]
    for name in ("待标注","＋ 新增状态","长"*25,"两行\n文字"):
        r=client.post(url,json=dict(revision=0,groups=[dict(theme="芯片",state=name)],state_additions=[name]))
        assert r.status_code==422
    r=client.post(url,json=dict(revision=0,groups=[dict(theme="芯片",state="新选项"),
                  dict(theme="算力",state="未注册")],state_additions=["新选项"]))
    assert r.status_code==422 and "新选项" not in client.get(url).json()["states"]
    r=client.post(url,json=dict(revision=1,groups=[dict(theme="芯片",state="冲突项")],state_additions=["冲突项"]))
    assert r.status_code==409 and "冲突项" not in client.get(url).json()["states"]


def test_stock_choices_include_directory_on_partial_historical_day(client):
    scope = client.app.state.short_term
    scope.registry.identify([dict(code="300413", name="芒果超媒"), dict(code="600111", name="现名")])
    day = DAYS[0]
    path = "/api/short-term/review/journal"
    stock = dict(code="300413", name="芒果超媒")
    for query in ("300413", "芒果", "芒果超媒"):
        assert client.get(path+"/stocks", params=dict(day=day, q=query)).json()[0] == stock
    assert client.get(path+"/stocks", params=dict(day=day, q="600111")).json() == [dict(code="600111", name="一")]
    response = client.post(path, params=dict(day=day), json=dict(
        revision=0, groups=[dict(theme="传媒",stocks=[stock])]))
    response.raise_for_status()
    stored = view(client, day)["note"]["journal"]["groups"][0]["stocks"][0]
    assert (stored["code"], stored["name"], stored["change"]) == ("300413", "芒果超媒", None)


def test_journal_is_shared_across_day_and_archive(client):
    root = "/api/short-term/review"
    start, day = DAYS[4], DAYS[5]
    assert write(client, start, {"node": {"confirmed": True, "start": True}}).is_success
    url = root + "/journal?day=" + day
    assert (
        client.get(root + "/journal/stocks", params=dict(day=day, q="600113")).json()[
            0
        ]["name"]
        == "仅20日"
    )
    note = dict(
        revision=0,
        market="盘面观察",
        profit="强弱切换",
        groups=[
            dict(
                theme="芯片",
                form="趋势",
                stocks=[dict(code="600113")],
                evidence="当日回撤",
            ),
            dict(theme="自选", form="连板", stocks=[dict(name="池外手填")]),
        ],
    )
    saved = client.post(url, json=note).json()
    assert saved["revision"] == 1
    stock = saved["journal"]["groups"][0]["stocks"][0]
    assert stock == {"name": "仅20日", "code": "600113", "change": -4}
    assert saved["journal"]["groups"][1]["stocks"][0]["change"] is None
    assert write(
        client, day, {"node": {"confirmed": True, "assessment": "旧日评原文"}}, 1
    ).is_success
    assert client.post(url, json=dict(note, profit="冲突")).status_code == 409
    assert client.post(url, json=dict(note, revision=2, profit="补记")).is_success
    card = client.get(root + "/archive", params={"start": start}).json()["days"][-1]
    assert (
        card["assessment"] == "旧日评原文"
        and card["journal"] == view(client, day)["note"]["journal"]
    )
    assert [
        r["journal"]["profit"]
        for r in client.get(root + "/journal/history", params={"day": day}).json()
    ] == ["补记", "强弱切换"]
    assert write(
        client, day, {"node": {"confirmed": True, "start": True}}, 3
    ).is_success
    assert client.get(root + "/archive", params={"start": start}).json()["end"] == start
    assert (
        client.get(root + "/archive", params={"start": day}).json()["days"][0][
            "journal"
        ]
        == card["journal"]
    )
    assert client.post(root + "/journal?day=" + DAYS[6], json=note).status_code == 422


def test_daily_atomic_submit_and_stale_writers(client):
    root = "/api/short-term/review"
    day = DAYS[5]
    assert write(client, day, {"plan": {"market": "独立草稿"}}).is_success
    v = client.get(root+"/data", params=dict(day=day,overview=1)).json()
    body = dict(boundary=dict(level=1, version=v["boundary_version"]), confirm_boundary=True,
                node=dict(confirmed=True, start=True, carriers=["芯片"], theme_states={"芯片": "回流"}),
                journal=dict(revision=1, market="观察", groups=[
                    dict(theme="芯片", form="趋势", state="回流", stocks=[dict(code="600113", leader=True)])]))
    path = root + "/daily?day=" + day
    r = client.post(path, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["revision"] == 2
    fresh = client.get(root+"/data", params=dict(day=day,overview=1)).json()
    assert fresh["note"]["plan"] == v["note"]["plan"]
    assert not fresh["note"].get("published_plan")
    card = client.get(root+"/archive", params={"start":day}).json()["days"][0]
    assert card["node"] == fresh["note"]["published_node"]
    assert card["journal"]["groups"][0]["stocks"][0]["leader"]
    assert "仅20日" in fresh["calendar"][day]["leaders"]
    assert client.post(path, json=body).status_code == 409
    body["boundary"]["version"] = fresh["boundary_version"]
    body["journal"]["revision"] = 2
    assert client.post(path, json=body).json()["revision"] == 2
    assert client.post(root+"/journal?day="+day,json=dict(revision=2,market="旧客户端")).status_code == 409
    body["additions"] = dict(states=["不应保存"])
    body["journal"]["groups"][0]["stocks"] *= 2
    assert client.post(path,json=body).status_code == 422
    assert view(client,day)["note"]["rev"] == 2
    assert "不应保存" not in view(client,day)["judgment_choices"]["states"]


def test_edit_old_direction_rejects_duplicate_and_preserves_other_forms(client, monkeypatch):
    day = DAYS[5]
    path = "/api/short-term/review/daily?day=" + day
    row = dict(theme="芯片", form="趋势", evidence="原判断", stocks=[dict(code="600113",leader=True)])
    v = client.get("/api/short-term/review/data", params=dict(day=day,overview=1)).json()
    body = dict(boundary=dict(level=0, version=v["boundary_version"]),
                node=dict(confirmed=True), journal=dict(revision=0, groups=[row]))
    assert client.post(path,json=body).is_success
    body["journal"]["revision"] = 1
    body["journal"]["groups"].append(dict(row))
    r = client.post(path,json=body)
    assert r.status_code == 422 and "重复" in r.text
    assert view(client,day)["note"]["rev"] == 1
    body["journal"]["groups"][1]["form"] = "连板"
    row["evidence"] = "已更新"
    row["stocks"][0]["name"] = "仅20日"
    monkeypatch.setattr(review_api, "day_quotes", lambda *_: {})
    assert client.post(path,json=body).is_success
    groups = view(client,day)["note"]["journal"]["groups"]
    assert [g["evidence"] for g in groups] == ["已更新","原判断"]
    assert groups[0]["stocks"][0]["leader"]
    assert groups[0]["stocks"][0]["change"] == -4


def test_daily_preview_rolls_back_both_parts_and_choices(client):
    root = "/api/short-term/review"
    day = DAYS[5]
    endpoint = root + "/daily?day=" + day
    version = client.get(root+"/data", params=dict(day=day, overview=True)).json()["boundary_version"]
    body = dict(node=dict(confirmed=True, start=True, tags=["主升"]),
                journal=dict(market="盘面", revision=0),
                boundary=dict(level=1, version=version), additions=dict(forms=["轮动抱团"]))
    assert client.post(endpoint, json=body).json()["preview"]
    data = view(client, day)
    assert not data["note"].get("rev") and "轮动抱团" not in data["judgment_choices"]["forms"]
    assert client.post(endpoint, json=dict(body,confirm_boundary=True)).is_success
    history = root + "/daily/history?day=" + day
    assert len(client.get(history).json()) == 1
    assert client.get(history, headers={"X-Review-Key":"b"*64}).json() == []
    body["journal"]["revision"] = 1
    assert client.post(endpoint,json=body).status_code == 409  # outdated directory
    assert not view(client,DAYS[4])["note"].get("journal")
    assert write(client,day,dict(plan=dict(market="草稿")),1).is_success
    assert len(client.get(history).json()) == 1


def test_legacy_journal_only_calendar_does_not_publish_draft_node(client):
    day = DAYS[5]
    assert write(client,day,dict(node=dict(tags=["退潮"],carriers=["草稿"]))).is_success
    assert client.post("/api/short-term/review/journal?day="+day,json=dict(revision=1,market="盘面")).is_success
    entry = view(client,day)["calendar"][day]
    assert entry["confirmed"] and not entry["tags"] and not entry["carriers"]
    assert not view(client,day)["note"]["node"]["confirmed"]
