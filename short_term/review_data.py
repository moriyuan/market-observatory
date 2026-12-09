import json
from collections import defaultdict
from statistics import median

from .review_cycle import cycle_track, ranked, theme_names
from .review_store import ReviewStore, plan_publication


def stock_identity(stock):
    return stock.get("identity", "龙头" if stock.get("leader") else "")


def calendar_node(record):
    node = record.get("published_node") or record.get("node", {})
    if not node.get("confirmed") and record.get("journal"):
        # A saved legacy journal has a calendar dot, but never publishes draft tags.
        node = dict(confirmed=True, start=False, tags=[], carriers=[], leaders="", forms=[], links={})
    journal = record.get("journal", {})
    groups = journal.get("groups", [])
    focus = journal.get("focus", {})
    roster = focus.get("roster", [])
    if not (groups or roster) or not node.get("confirmed"):
        return node
    tracked = {s["code"] for s in roster}
    themes = {focus.get("mainline"), focus.get("alias")} - {""}
    stocks = roster + [s for g in groups for s in g["stocks"]
                       if g["theme"] not in themes or s.get("code") not in tracked]
    explicit = {name for s in stocks if "identity" in s
                for name in (s["code"], s["name"], f"{s['code']} {s['name']}")}
    manual = [n for n in node.get("leaders", "").split("、") if n and n not in explicit]
    leaders = [s.get("name") or s["code"] for s in stocks if stock_identity(s) == "龙头"]
    forms = [g["form"] for g in groups if g["form"]]
    return dict(node, forms=list(dict.fromkeys([*node.get("forms", []), *forms])),
                leaders="、".join(dict.fromkeys([*manual, *leaders])))


def quotes(fact, universe):
    rows = dict(universe.get("rows", {}))
    for s in fact.get("stocks", []):
        rows[s["code"]] = {
            **{k: v for k, v in s.items() if v is not None},
            **{k: v for k, v in rows.get(s["code"], {}).items() if v is not None},
            "name": s.get("name") or rows.get(s["code"],{}).get("name",s["code"]),
        }
    return rows


def feedback(previous, current, fact):
    seals = {s["code"] for s in fact.get("stocks", [])}
    rows = []
    for old in previous:
        c = old["code"]
        q = current.get(c, {})
        change = q.get("change")
        sealed = c in seals
        if sealed:
            state = "继续封板"
        elif change is None or not fact.get("complete"):
            state = "待核验"
        elif change < 0:
            state = "断板收绿"
        elif change == 0:
            state = "断板收平"
        else:
            state = "断板收红"
        rows.append(dict(code=c, name=old["name"], change=change, state=state))
    changes = [s["change"] for s in rows if s["change"] is not None]
    eligible = [s for s in rows if s["state"] != "待核验"]
    return dict(
        total=len(rows),
        eligible=len(eligible),
        quoted=len(changes),
        promoted=sum(s["state"] == "继续封板" for s in rows),
        median=median(changes) if changes else None,
        rows=rows,
    )


def market_styles(db, day, previous, pf, f, prices):
    def cohort(items):
        values = [prices.get(s["code"], {}).get("change") for s in items]
        actual = [v for v in values if v is not None]
        return dict(
            base=len(items),
            quoted=len(actual),
            median=median(actual) if actual else None,
            positive=sum(v > 0 for v in actual),
        )

    old_pool = pf.get("stocks", [])
    old_rank = ReviewStore.get(db, "heights", previous, {})
    current_rank = ReviewStore.get(db, "heights", day, {})
    old_leads = {
        item["code"]: item
        for key, item in old_rank.items()
        if key in ("ten", "twenty") and item
    }
    growth = [s for s in f.get("stocks", []) if s["code"].startswith("30")]

    def names(items):
        return "、".join(dict.fromkeys(row["name"] for row in items)) or "—"

    return [
        dict(
            name="连板接力",
            evidence="收盘最高 " + str(f["highest"]) + " 板"
            if f.get("highest") is not None
            else "收盘梯队待补",
            **cohort([s for s in old_pool if (s.get("boards") or 0) >= 2]),
        ),
        dict(
            name="高位抱团观察",
            evidence="区间榜首 · "
            + names(
                [current_rank[k] for k in ("ten", "twenty") if current_rank.get(k)]
            ),
            **cohort(old_leads.values()),
        ),
        dict(
            name="300 弹性",
            evidence=f"{len(growth)} 只创业板收盘涨停"
            if f.get("complete")
            else "收盘名单待核验",
            **cohort([s for s in old_pool if s["code"].startswith("30")]),
        ),
        dict(name="大容量趋势", evidence="成交额与趋势观察池待核验"),
        dict(name="可转债", evidence="转债行情与债股映射待接入"),
    ]


def node_lookup(notes, day):
    nodes = []
    for d, record in notes.items():
        node = record.get("published_node") or record.get("node", {})
        if d <= day and node.get("confirmed") and node.get("start"):
            nodes.append((d, dict(record, node=node)))
    nodes.sort(reverse=True)
    return nodes


def cached_node_returns(db, start, day):
    row = db.execute("SELECT body FROM kpl_node_returns WHERE start=? AND day=?", (start, day)).fetchone()
    return json.loads(row[0]) if row else {}


def pool_members(original, prices, interval=None):
    members = []
    for s in original.get("stocks", []):
        q = prices.get(s["code"], {})
        row = dict(code=s["code"], name=s["name"], theme=s["theme"], change=q.get("change"),
                   return_10d=q.get("return_10d"), return_20d=q.get("return_20d"),
                   return_node=(interval or {}).get(s["code"]))
        if q.get("tdx_fields"):
            row["tdx_fields"] = q["tdx_fields"]
        members.append(row)
    return sorted(members,key=lambda s:(s["change"] is None,-(s["change"] or 0),s["code"]))


def origin(theme, day, notes, nodes):
    if not nodes:
        return None
    for key in sorted(notes, reverse=True):
        if nodes[0][0] <= key <= day:
            overrides = notes[key].get("origins", {})
            if theme in overrides:
                if overrides[theme]:
                    return dict(
                        day=overrides[theme],
                        kind="手选"
                        if overrides[theme] in dict(nodes)
                        else "节点待复核",
                    )
                break
    for key, n in nodes[:3]:
        if not n["node"].get("carriers_ready"):
            return None
        if theme in n["node"].get("carriers", []):
            return dict(day=key, kind="载体匹配")
    return None


def detail(db, day, theme):
    f = ReviewStore.get(db, "facts", day, {})
    uni = ReviewStore.get(db, "universe", day, {})
    seals = {s["code"]: s for s in f.get("stocks", [])}
    all_quotes = quotes(f, uni)
    rows = []
    unassigned = 0
    book = uni.get("theme_books", {}).get(theme, {})
    members = book.get("members", {})
    for c, q in all_quotes.items():
        s = seals.get(c, {})
        tags = set(theme_names(uni.get("rows", {}).get(c, {}).get("theme")))
        tags.update(q.get("dated_themes", []))
        tags.update(s.get("dated_themes", []))
        if c in members:
            tags.add(theme)
        if s.get("theme"):
            tags.update(theme_names(s["theme"]))
            tags.add(s["theme"])
        r10 = q.get("return_10d")
        r20 = q.get("return_20d")
        hits = []
        if (s.get("boards") or 0) >= 2:
            hits.append(str(s["boards"]) + "板")
        if r10 is not None and r10 > 50:
            hits.append("10日 >50%")
        if r20 is not None and r20 > 50:
            hits.append("20日 >50%")
        if hits and not tags.difference({"待归类", "未分类", "--", "-"}):
            unassigned += 1
        if hits and theme in tags:
            rows.append(
                dict(
                    code=c,
                    name=s.get("name") or members.get(c) or q["name"],
                    hits=hits,
                    change=q.get("change"),
                    r10=r10,
                    r20=r20,
                    time=(s.get("time") or "待补")
                    if s
                    else ("" if f.get("complete") else "待核验"),
                    turnover=q.get("actual_turnover"),
                    boards=s.get("boards", 0),
                )
            )
    rows.sort(
        key=lambda r: (
            -(r["boards"] or 0),
            -(r["r10"] if r["r10"] is not None else -100),
            r["code"],
        )
    )
    return dict(
        rows=rows,
        coverage=uni.get("scope", "区间全量目录待补"),
        complete=bool(
            theme != "其他"
            and f.get("complete")
            and (
                (
                    members
                    and all(
                        c in all_quotes
                        and (
                            all_quotes[c].get("return_10d") is not None
                            and all_quotes[c].get("return_20d") is not None
                            or all_quotes[c].get("tdx_checked")
                        )
                        for c in members
                    )
                )
                or (uni.get("complete") and not unassigned)
            )
        ),
        membership_count=book.get("total"),
        unassigned=unassigned,
        pool=[s for s in seals.values() if s["theme"] == theme],
    )


def chart_series(db, day):
    series = []
    graph_days = [
        r[0]
        for r in db.execute(
            "SELECT day FROM sessions WHERE day<=? ORDER BY day DESC LIMIT 250", (day,)
        )
    ][::-1]
    first = graph_days[0] if graph_days else day
    scores = {
        d: json.loads(body)
        for d, body in db.execute(
            "SELECT day,body FROM scores WHERE day BETWEEN ? AND ?", (first, day)
        )
    }
    heights = {
        d: json.loads(body)
        for d, body in db.execute(
            "SELECT day,body FROM heights WHERE day BETWEEN ? AND ?", (first, day)
        )
    }
    turnover = {day: (market, top10) for day, market, top10 in db.execute(
        "SELECT day,market_yuan,top10_yuan FROM turnover_closes WHERE day BETWEEN ? AND ?", (first, day))}
    for d in graph_days:
        score = scores.get(d, {})
        h = heights.get(d, {})
        market, top10 = turnover.get(d, (None, None))
        series.append(
            dict(
                day=d,
                market_yuan=market, top10_yuan=top10,
                ice=score.get("ice"),
                climax=score.get("climax"),
                version=score.get("version"),
                max_score=score.get("max_score"),
                dimensions=score.get("dimensions"),
                source=score.get("source"),
                lamps=score.get("lamps"), tags=score.get("tags",[]),
                subs=score.get("subs", {}),
                missing_reasons=score.get("missing_reasons", {}),
                ice_n=len(score.get("subs", {}).get("ice", [])),
                climax_n=len(score.get("subs", {}).get("climax", [])),
                **h,
            )
        )
    return series


def dashboard_data(db, owner, requested, include_track=True, *, range_until=None):
    dates = ReviewStore.dates(db)
    notes = ReviewStore.notes(db, owner)
    days = sorted(set(dates) | set(notes))
    day = requested or (dates[-1] if dates else (days[-1] if days else None))
    if not day:
        return dict(day=None, days=[])
    f = ReviewStore.get(db, "facts", day, {})
    universe = ReviewStore.get(db, "universe", day, {})
    prices = quotes(f, universe)
    prev, next_day = ReviewStore.neighbors(db, day)
    pf = ReviewStore.get(db, "facts", prev, {})
    past = ranked(pf)
    old = {t["name"]: t for t in past}
    nodes = node_lookup(notes, day)
    current = ranked(f)
    for t in current:
        group = [s for s in pf.get("stocks", []) if s.get("theme") == t["name"]]
        name = t["name"]
        t["leaders"] = [
            s["name"]
            for s in f["stocks"]
            if s.get("theme") == name and t["high"] and s.get("boards") == t["high"]
        ]
        t["origin"] = origin(name, day, notes, nodes)
        t["share"] = 100 * t["count"] / len(f["stocks"]) if f.get("complete") else None
        t["previous"] = (
            old.get(name, {}).get("count", 0) if pf.get("complete") else None
        )
        t["previousShare"] = (
            100 * t["previous"] / len(pf["stocks"])
            if t["previous"] is not None and pf["stocks"]
            else None
        )
        t["feedback"] = feedback(group, prices, f) if pf.get("complete") else None
    members = []
    range_pending = False
    if nodes:
        original = ReviewStore.get(db, "facts", nodes[0][0], {})
        interval = cached_node_returns(db, nodes[0][0], day)
        members = pool_members(original, prices, interval)
        range_pending = bool(f) and any(r["code"] not in interval for r in members)
    tiers = defaultdict(list)
    for s in pf.get("stocks", []):
        if s.get("boards"):
            tiers[s["boards"]].append(s)
    note = notes.get(day, {})
    if note:
        publication = plan_publication(db, owner, day)
        note["plan_version"] = publication["version"] if publication else 0
        if "published_plan" not in note:
            note["published_plan"] = publication["plan"] if publication else None
            note["published_plan_revision"] = publication["revision"] if publication else None
    # Prior plan as it was last confirmed before the target trading session.
    last_plan = None
    if prev:
        pub = plan_publication(db, owner, prev, before_stamp=day + "T09:15:00")
        if pub and pub["plan"].get("target") == day:
            last_plan = dict(plan=pub["plan"], day=prev, stamp=pub["stamp"])
    return dict(
        day=day,
        days=days,
        rangeDays=[r[0] for r in db.execute(
            "SELECT day FROM sessions JOIN facts USING(day) WHERE day<=? ORDER BY day", (range_until or day,)
        )],
        sessions=[r[0] for r in db.execute("SELECT day FROM sessions ORDER BY day")],
        previous=prev,
        next=next_day,
        fact={k: v for k, v in f.items() if k not in ("stocks", "calendar", "legacy_sealed", "leaders_close","leaders_popular_core","leaders_wind","emotion_pool")},
        count=len(f.get("stocks", [])),
        styles=market_styles(db, day, prev, pf, f, prices),
        themes=current[:3],
        allThemes=[t["name"] for t in current],
        dropped=[
            t for t in past[:3] if t["name"] not in {s["name"] for s in current[:3]}
        ]
        if f.get("complete")
        else [],
        tiers=[
            dict(level=k, **feedback(v, prices, f))
            for k, v in sorted(tiers.items(), reverse=True)
        ],
        series=chart_series(db, day),
        score=ReviewStore.get(db, "scores", day, {}),
        **({"cycle": cycle_track(db, day, notes, nodes)} if include_track else {}),
        nodeDays=[d for d, _ in nodes],
        nodeRangePending=range_pending,
        nodeComplete=bool(
            nodes and ReviewStore.get(db, "facts", nodes[0][0], {}).get("complete")
        ),
        members=members,
        note=note,
        prevPlan=last_plan,
        calendar={
            d: {
                k: n.get(k)
                for k in (
                    "start",
                    "tags",
                    "carriers",
                    "confirmed",
                    "leaders",
                    "forms",
                    "links",
                )
            }
            for d, record in notes.items()
            for n in [calendar_node(record)]
        },
    )
