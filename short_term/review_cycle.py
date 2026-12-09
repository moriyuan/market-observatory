"""Compact, dated market facts for the personal cycle timeline."""

import json
import re
from collections import Counter, defaultdict
from math import isfinite


def theme_names(value):
    # The interval provider may return several ideographic-comma-separated themes.
    return [
        name.strip() for name in re.split(r"[、，,;；|+]", value or "") if name.strip()
    ]


def ranked(fact):
    grouped = defaultdict(list)
    for row in fact.get("stocks", []):
        grouped[row.get("theme") or "待归类"].append(row)
    out = []
    for name, rows in grouped.items():
        if name == "待归类":
            continue
        levels = Counter(s["boards"] for s in rows if s.get("boards") is not None)
        out.append(
            dict(
                name=name,
                count=len(rows),
                first=levels[1],
                multi=sum(n for k, n in levels.items() if k >= 2),
                high=max(levels, default=None),
                levels=levels,
            )
        )
    return sorted(
        out, key=lambda t: (-t["count"], -t["multi"], -(t["high"] or 0), t["name"])
    )


def summarize(fact, universe):
    ranked_themes = ranked(fact)
    themes = {
        row["name"]: {"count": row["count"], "high": row["high"]}
        for row in ranked_themes
    }
    for row in fact.get("strength", []):
        themes.setdefault(row["name"], {})["strength"] = row.get("strength")
    sealed = {row["code"]: row for row in fact.get("stocks", [])}
    directory = universe.get("rows", {})
    for code in sealed.keys() | directory.keys():
        stock = sealed.get(code, {})
        quote = directory.get(code, {})
        names = set(theme_names(quote.get("theme")))
        stock_theme = stock.get("theme")
        if stock_theme:
            names.add(stock_theme)
            group = themes.get(stock_theme, {})
            if group.get("high") and stock.get("boards") == group["high"]:
                group.setdefault("board_leaders", []).append(stock.get("name") or code)
        change = quote.get("change")
        if change is None:
            change = stock.get("change")
        for name in names:
            item = themes.setdefault(name, {})
            if name in theme_names(quote.get("theme")):
                item["directory"] = True
            if change is None:
                item["missing"] = True
                continue
            top = item.get("change")
            if top is None or change > top:
                item.update(change=change, leaders=[])
            if item["change"] == change:
                item["leaders"].append(
                    [code, quote.get("name") or stock.get("name") or code]
                )
    for item in themes.values():
        if "leaders" in item:
            item["leaders"].sort()
            if item.get("directory"):
                item["scope"] = (
                    "成分领涨"
                    if universe.get("complete") and not item.get("missing")
                    else "已覆盖成分领涨"
                )
            else:
                item["scope"] = (
                    "涨停池领涨"
                    if fact.get("complete") and not item.get("missing")
                    else "已报价涨停股领涨"
                )
        item.pop("directory", None)
        item.pop("missing", None)
        if "board_leaders" in item:
            item["board_leaders"].sort()
    return dict(
        format=1,
        complete=bool(fact.get("complete")),
        top=[t["name"] for t in ranked_themes[:3]],
        themes=themes,
    )


def cycle_track(db, day, notes, nodes, *, include_strengths=False):
    start = nodes[0][0] if nodes else None
    if start:
        first = start
    else:
        recent = db.execute(
            "SELECT day FROM sessions WHERE day<=? ORDER BY day DESC LIMIT 5", (day,)
        ).fetchall()
        first = recent[-1][0] if recent else day
    # Read materialized daily summaries in one pass, including the trading day before the first card.
    prior = db.execute(
        "SELECT day FROM session_edges WHERE following=?", (first,)
    ).fetchone()
    summaries = {
        d: json.loads(body)
        for d, body in db.execute(
            "SELECT day,body FROM cycle_summaries WHERE day BETWEEN ? AND ?",
            (prior[0] if prior else first, day),
        )
    }
    indices = defaultdict(dict)
    for d, symbol, change in db.execute(
        "SELECT day,symbol,change FROM review_indices WHERE day BETWEEN ? AND ?",
        (first, day),
    ):
        indices[d][symbol] = change
    start_carriers = nodes[0][1]["node"].get("carriers", []) if nodes else []
    days = []
    for d, previous, up, down, limit_up, limit_down, ice, climax, source, ice_n, climax_n, dimension_count in db.execute(
        """
        SELECT s.day,e.day,json_extract(f.body,'$.up'),json_extract(f.body,'$.down'),
               json_extract(f.body,'$.limit_up'),json_extract(f.body,'$.limit_down'),
               json_extract(c.body,'$.ice'),json_extract(c.body,'$.climax'),json_extract(c.body,'$.source'),
               json_array_length(c.body,'$.subs.ice'),json_array_length(c.body,'$.subs.climax'),json_array_length(c.body,'$.dimensions')
        FROM sessions s LEFT JOIN session_edges e ON e.following=s.day
        LEFT JOIN facts f ON f.day=s.day
        LEFT JOIN scores c ON c.day=s.day
        WHERE s.day BETWEEN ? AND ? ORDER BY s.day""",
        (first, day),
    ):
        record = notes.get(d, {})
        n = record.get("published_node") or record.get("node", {})
        if not n.get("confirmed"):
            n = {}
        summary = summaries.get(d, {})
        yesterday = summaries.get(previous, {})
        carriers = n.get("carriers", [])
        states = n.get("theme_states", {})
        top = summary.get("top", [])
        themes = []
        for name in dict.fromkeys([*carriers, *start_carriers, *states, *top]):
            item = summary.get("themes", {}).get(name, {})
            count = item.get("count", 0 if summary.get("complete") else None)
            old = yesterday.get("themes", {}).get(name, {}).get("count", 0)
            delta = (
                count - old
                if summary.get("complete") and yesterday.get("complete")
                else None
            )
            themes.append(
                dict(
                    name=name,
                    state=states.get(name),
                    count=count,
                    delta=delta,
                    strength=item.get("strength"),
                    leaders=item.get("leaders", []),
                    change=item.get("change"),
                    scope=item.get("scope"),
                    high=item.get("high"),
                    board_leaders=item.get("board_leaders", []),
                    carrier=name in start_carriers,
                    rank=top.index(name) + 1 if name in top else None,
                )
            )
        days.append(
            dict(
                day=d,
                tags=n.get("tags", []),
                leaders=n.get("leaders", ""),
                themes=themes,
                indices=indices[d],
                score=dict(ice=ice, climax=climax, source=source, ice_n=ice_n, climax_n=climax_n,
                           **({"dimension_count":dimension_count} if dimension_count is not None else {})),
                breadth=dict(up=up, down=down, limit_up=limit_up, limit_down=limit_down),
            )
        )
        if include_strengths:
            days[-1]["theme_strengths"] = {
                name: value
                for name, item in summary.get("themes", {}).items()
                if type(value := item.get("strength")) in (int, float) and isfinite(value)
            }
    return dict(start=start, days=days)
