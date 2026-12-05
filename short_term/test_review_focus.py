from .test_review import DAYS, client, write  # noqa: F401
from .test_review_boundaries import ROOT, overview
from .review_store import ReviewStore
from .review_sync import close_facts


def test_archive_strengths_match_each_day_and_keep_sectors_outside_top_five(client):
    first_day, second_day = DAYS[4:6]
    store = client.app.state.short_term.review
    for day, strength in ((first_day, 0), (second_day, -12.5)):
        board = [dict(name="题材" + str(i), strength=20-i) for i in range(6)]
        board.append(dict(name="网安量子", strength=strength))
        captured = close_facts(dict(date=day,capturedAt=day+"T15:10:00+08:00",boards=board))
        with store.connect() as db:
            fact = store.get(db,"facts",day)
            store.put(db,"facts",day,dict(fact,strength=captured["strength"]))
    write(client,first_day,dict(node=dict(confirmed=True,start=True)),confirm_boundary=True).raise_for_status()
    archive = client.get(ROOT+"/archive?start="+first_day).json()
    by_day = {row["day"]:row["theme_strengths"] for row in archive["days"]}
    assert by_day[first_day]["网安量子"] == 0
    assert by_day[second_day]["网安量子"] == -12.5
    assert "网安量子" not in by_day.get(DAYS[-1], {})


def edit(client, day, level=0, **fields):
    v = overview(client, day)
    ctx = v["focus_context"]
    focus = v["note"].get("journal", {}).get("focus") or dict(ctx, strongest="", source="none")
    focus = {k: focus[k] for k in ("start", "mainline", "alias", "roster", "strongest", "source")}
    focus["roster"] = [{k:s[k] for k in ("code","name","identity")} for s in focus["roster"]]
    focus.update(version=ctx["version"], **fields)
    return dict(boundary=dict(level=level, version=v["boundary_version"]), confirm_boundary=True,
                node=dict(confirmed=True, start=level == 1),
                journal=dict(revision=v["note"].get("rev", 0), focus=focus))


def submit(client, day, body):
    return client.post(ROOT + "/daily?day=" + day, json=body)


def first(client, day):
    return edit(client, day, 1, start=day, mainline="国产半导体", alias="芯片",
                roster=[dict(code="600111", identity="龙头"), dict(code="600113", name="仅20日", identity="容量")],
                strongest="芯片", source="rank")


def test_initial_mainline_atomic_preview_owner_and_repetition(client):
    a, b = DAYS[:2]
    original = overview(client, a)
    body = first(client, a)
    preview = submit(client, a, dict(body, confirm_boundary=False)).json()["preview"]
    assert any("芯片" in line and a in line for line in preview)
    assert overview(client, a) == original
    result = submit(client, a, body)
    assert result.is_success, result.text
    snap = result.json()["journal"]["focus"]
    assert "version" not in snap and snap["strongest"] == "国产半导体" and snap["source"] == "rank"
    assert snap["roster"][1]["change"] is None and snap["roster"][0]["change"] == 10
    archive = client.get(ROOT+"/archive?start="+a).json()
    assert archive["mainline"] == "国产半导体" and archive["days"][0]["journal"]["focus"] == snap
    ctx = overview(client, b)["focus_context"]
    assert (ctx["alias"], ctx["since"], ctx["start"], ctx["leaders"]) == ("芯片", a, a, "")
    assert overview(client, a)["calendar"][a]["leaders"] == "一"
    assert submit(client, a, edit(client, a, 1)).json()["revision"] == 1
    foreign = client.get(ROOT+"/data?overview=true&day="+b, headers={"X-Review-Key":"b"*64}).json()
    assert not foreign["focus_context"]["roster"] and foreign["focus_context"]["version"] != ctx["version"]
    assert "focus_context" not in client.get(ROOT+"/data?overview=true&market_only=true").json()


def test_inheritance_across_phases_backfill_empty_event_and_boundary(client):
    a,b,c,d,e,f = DAYS[:6]
    submit(client, a, first(client, a)).raise_for_status()
    snap = submit(client, c, edit(client, c, 2)).json()["journal"]["focus"]
    assert snap["roster"][0]["identity"] == "龙头"
    submit(client, e, edit(client, e, roster=[])).raise_for_status()
    submit(client, b, edit(client, b, roster=[dict(code="600111", identity="")])).raise_for_status()
    assert overview(client, c)["note"]["journal"]["focus"] == snap
    # An unchanged snapshot must not create a dated event on an unrelated edit.
    body = edit(client, c, 2)
    body["journal"]["market"] = "补充"
    submit(client, c, body).raise_for_status()
    mid = overview(client, d)["focus_context"]
    assert mid["since"] == b and mid["next_roster"] == e
    assert len(mid["roster"]) == 1 and mid["roster"][0]["identity"] == ""
    last = overview(client, f)["focus_context"]
    assert not last["roster"] and last["since"] == e
    submit(client, d, edit(client, d, 1, start=d, mainline="国产半导体", alias="", roster=[])).raise_for_status()
    last = overview(client, f)["focus_context"]
    assert last["start"] == d and not last["alias"] and not last["roster"]
    submit(client, d, edit(client, d)).raise_for_status()  # revoke, preserve saved focus
    assert overview(client, f)["focus_context"]["since"] == e
    assert overview(client, d)["focus_context"]["restore"]["mainline"] == "国产半导体"


def test_alias_only_preview_and_stale_other_day(client):
    a,b,c,d = DAYS[:4]
    submit(client, a, first(client, a)).raise_for_status()
    pending = edit(client, c)
    body = edit(client, b, alias="半导体")
    dry = submit(client, b, dict(body, confirm_boundary=False)).json()["preview"]
    assert any(b in line and "半导体" in line for line in dry)
    assert overview(client,c)["focus_context"]["alias"] == "芯片"
    submit(client,b,body).raise_for_status()
    assert submit(client,c,pending).status_code == 409
    assert not overview(client,c)["note"]
    assert overview(client,d)["focus_context"]["since"] == a
    assert overview(client,d)["focus_context"]["alias"] == "半导体"
    assert overview(client,a)["focus_context"]["next_alias"] == b
    # Alias events cannot pin the old roster when an earlier date is corrected.
    submit(client,a,edit(client,a,1,roster=[])).raise_for_status()
    assert not overview(client,d)["focus_context"]["roster"]
    assert overview(client,b)["note"]["journal"]["focus"]["roster"]


def test_archive_projects_dated_roster_for_legacy_journals_without_touching_snapshots(client):
    first_day, recorded_day, legacy_day, saved_day, clear_day, after_clear = DAYS[:6]
    write(client, first_day, dict(node=dict(confirmed=True, start=True)), confirm_boundary=True).raise_for_status()
    client.post(ROOT+"/archive?start="+first_day, json=dict(
        revision=0, description="", mainline="国产半导体")).raise_for_status()
    legacy = {}
    for day in (first_day, legacy_day, after_clear):
        r = client.post(ROOT+"/journal?day="+day, json=dict(
            revision=overview(client, day)["note"].get("rev", 0), market="已提交的旧日评",
            groups=[dict(theme="芯片", stocks=[dict(code="600111")])]))
        assert r.is_success, r.text
        legacy[day] = r.json()["journal"]
    submit(client, recorded_day, edit(client, recorded_day, alias="芯片", roster=[
        dict(code="600111", identity="龙头"), dict(code="600113", name="仅20日", identity="容量")])).raise_for_status()
    snapshot = submit(client, saved_day, edit(client, saved_day)).json()["journal"]
    assert snapshot["focus"]["roster"]
    submit(client, clear_day, edit(client, clear_day, roster=[])).raise_for_status()

    archive = client.get(ROOT+"/archive?start="+first_day).json()
    cards = {card["day"]: card for card in archive["days"]}
    inherited = cards[legacy_day]["inherited_focus"]
    ctx = overview(client, legacy_day)["focus_context"]
    assert inherited == {key: ctx[key] for key in ("start", "mainline", "alias", "roster")}
    assert [row["identity"] for row in inherited["roster"]] == ["龙头", "容量"]
    assert cards[legacy_day]["journal"] == legacy[legacy_day]
    assert overview(client, legacy_day)["note"]["journal"] == legacy[legacy_day]
    assert cards[saved_day]["journal"] == snapshot
    for day in (first_day, saved_day, clear_day, after_clear):
        assert "inherited_focus" not in cards[day]
    assert cards[clear_day]["journal"]["focus"]["roster"] == []


def test_legacy_star_explicit_empty_and_legacy_writers(client):
    day = DAYS[5]
    stock = dict(code="600113",leader=True)
    groups = [dict(theme="芯片",stocks=[stock])]
    path = ROOT+"/journal?day="+day
    client.post(path,json=dict(revision=0,groups=groups)).raise_for_status()
    body = edit(client,day,strongest="芯片",source="manual")
    stock["identity"] = ""
    body["journal"]["groups"] = groups
    saved = submit(client,day,body).json()
    row = saved["journal"]["groups"][0]["stocks"][0]
    assert row["identity"] == "" and not row.get("leader") and row["change"] == -4
    assert not overview(client,day)["calendar"][day]["leaders"]
    history = client.get(ROOT+"/daily/history?day="+day).json()
    assert history[-1]["content"]["journal"]["groups"][0]["stocks"][0]["leader"]
    old = edit(client,day)
    del old["journal"]["focus"]
    assert submit(client,day,old).status_code == 409
    assert client.post(path,json=dict(revision=2)).status_code == 409
    assert write(client,day,dict(plan=dict(market="草稿")),2).is_success
    assert overview(client,day)["note"]["journal"] == saved["journal"]


def test_no_foreign_quotes_invalid_stock_or_strongest(client):
    a,b = DAYS[:2]
    store = client.app.state.short_term.review
    with store.connect() as db:
        store.put(db, "universe", b, dict(date=a, rows={"600113": dict(code="600113",name="仅20日",change=4)}))
    submit(client, a, first(client, a)).raise_for_status()
    assert overview(client,b)["focus_context"]["roster"][1]["change"] is None
    for fields in (dict(roster=[dict(code="600111",change=9)]), dict(roster=[dict(name="未匹配")]),
                   dict(roster=[dict(code="600111"),dict(name="一")]), dict(roster=[dict(code="600111",identity="长"*17)]),
                   dict(strongest="未选择",source="manual"),dict(strongest="",source="rank")):
        assert submit(client,b,edit(client,b,**fields)).status_code == 422, fields
    assert not overview(client,b)["note"]
    f = DAYS[5]
    assert overview(client,f)["focus_context"]["roster"][1]["change"] == -4
    assert submit(client,f,edit(client,f)).json()["journal"]["focus"]["roster"][1]["change"] == -4


def test_rank_requires_verified_unique_winner_except_retained_snapshot(client):
    a,b,c = DAYS[:3]
    submit(client,a,first(client,a)).raise_for_status()
    store = client.app.state.short_term.review
    with store.connect() as db:
        for day in (a,b,c):
            fact = store.get(db, "facts", day)
            if day == c:
                fact["stocks"] += [dict(row,theme="算力",code=str(int(row["code"])+10)) for row in fact["stocks"]]
            else:
                fact["complete"] = False
            store.put(db,"facts",day,fact)
    assert submit(client,a,edit(client,a,1)).json()["revision"] == 1
    for day in (b,c):
        assert submit(client,day,edit(client,day,strongest="芯片",source="rank")).status_code == 422
        assert submit(client,day,edit(client,day,strongest="芯片",source="manual")).is_success


def test_archive_rename_preview_preserves_legacy_fields_and_saved_snapshot(client):
    a,b = DAYS[:2]
    path = ROOT+"/archive?start="+a
    write(client,a,dict(node=dict(confirmed=True,start=True))).raise_for_status()
    client.post(path,json=dict(revision=0,description="旧文",leaders="原文")).raise_for_status()
    submit(client,a,first(client,a)).raise_for_status()
    archived = client.get(path).json()
    assert archived["description"] == "旧文" and overview(client,b)["focus_context"]["leaders"] == "原文"
    body = dict(revision=archived["revision"],description="旧文",mainline="算力")
    assert client.post(path,json=body).status_code == 409
    body["boundary_version"] = overview(client,b)["boundary_version"]
    assert client.post(path,json=body).json()["preview"]
    client.post(path,json=dict(body,confirm_boundary=True)).raise_for_status()
    assert not overview(client,b)["focus_context"]["roster"]
    assert overview(client,a)["note"]["journal"]["focus"]["mainline"] == "国产半导体"
    submit(client,a,edit(client,a,1)).raise_for_status()
    assert overview(client,a)["focus_context"]["mainline"] == "算力"


def test_promote_preserves_same_day_quote_and_explicit_identity_wins_calendar(client):
    from .review_data import calendar_node

    day = DAYS[5]
    path = ROOT+"/journal?day="+day
    stock = dict(code="600113", name="仅20日", leader=True)
    groups = [dict(theme="芯片", form="趋势", stocks=[stock])]
    client.post(path, json=dict(revision=0, groups=groups)).raise_for_status()
    store = client.app.state.short_term.review
    with store.connect() as db:
        store.put(db, "universe", day, {})
    body = edit(client, day, 1, start=day, mainline="芯片",
                roster=[dict(code="600113",name="仅20日",identity="")])
    body["journal"]["groups"] = groups
    body["node"]["leaders"] = "仅20日、其他"
    assert submit(client,day,body).json()["journal"]["focus"]["roster"][0]["change"] == -4
    assert overview(client,day)["calendar"][day]["leaders"] == "其他"
    assert calendar_node(dict(node=dict(confirmed=True,leaders="原文")))["leaders"] == "原文"


def test_old_node_editor_cannot_split_focus_cycle_without_preview(client):
    a,b,c = DAYS[:3]
    submit(client,a,first(client,a)).raise_for_status()
    submit(client,c,edit(client,c)).raise_for_status()
    assert write(client,b,dict(node=dict(confirmed=True,start=True))).status_code == 409
    assert overview(client,c)["focus_context"]["start"] == a
    assert write(client,b,dict(plan=dict(market="独立草稿"))).is_success


def test_roster_conflict_and_invalid_journal_roll_back_together(client):
    a, b, c = DAYS[:3]
    submit(client, a, first(client, a)).raise_for_status()
    pending = edit(client, c)
    failed = edit(client, b, roster=[])
    failed["journal"]["groups"] = [dict(theme="芯片")] * 2
    assert submit(client, b, failed).status_code == 422
    assert overview(client, c)["focus_context"]["version"] == pending["journal"]["focus"]["version"]
    submit(client, b, edit(client, b, roster=[])).raise_for_status()
    assert submit(client, c, pending).status_code == 409
    assert not overview(client, c)["note"]


def test_ambiguous_name_needs_code_and_foreign_quote_rows_are_skipped(client):
    a, b = DAYS[:2]
    submit(client, a, first(client, a)).raise_for_status()
    store = client.app.state.short_term.review
    with store.connect() as db:
        store.put(db, "universe", b, dict(rows={
            "600113": dict(name="仅20日", change=-7, day=a),
            "600114": dict(name="一", change=1, day=b),
        }))
    assert overview(client, b)["focus_context"]["roster"][1]["change"] is None
    assert submit(client, b, edit(client, b, roster=[dict(name="一")])).status_code == 422
    roster = [dict(code="600114", name="一", identity="补涨龙")]
    saved = submit(client, b, edit(client, b, roster=roster)).json()
    assert saved["journal"]["focus"]["roster"][0] == dict(roster[0], change=1)


def test_alias_preview_shows_closed_cycle_end(client):
    a, b, c, d = DAYS[:4]
    submit(client, a, first(client, a)).raise_for_status()
    submit(client, d, edit(client, d, 1, start=d, mainline="", alias="", roster=[])).raise_for_status()
    body = edit(client, b, alias="算力")
    preview = submit(client, b, dict(body, confirm_boundary=False)).json()["preview"]
    assert any(b in line and c in line for line in preview)
