"""Private archive boundaries and dated, user-selected evidence."""

import json
from bisect import bisect_left

from .review_cycle import cycle_track
from .review_store import Conflict, ReviewStore
from .review_data import quotes
from .terminal import now


def directory(db, owner):
    records = db.execute(
        """
        SELECT a.start,a.active,substr(d.body,1,120) AS excerpt,coalesce(d.rev,0) AS revision,
          substr(json_extract(o.fields,'$.mainline'),1,120) AS headline,
          json_extract(o.fields,'$.phases') AS phases
        FROM cycle_archives a LEFT JOIN cycle_descriptions d
          ON a.owner=d.owner AND a.start=d.start AND d.rev=(SELECT MAX(v.rev) FROM cycle_descriptions v
              WHERE v.owner=a.owner AND v.start=a.start)
        LEFT JOIN cycle_overviews o ON o.owner=a.owner AND o.start=a.start AND o.rev=d.rev
        WHERE a.owner=? ORDER BY a.start DESC""",
        (owner,),
    ).fetchall()
    if not records:
        return []
    latest = db.execute(
        """SELECT MAX(day) FROM (SELECT MAX(day) day FROM facts UNION ALL
        SELECT MAX(day) FROM scores UNION ALL SELECT MAX(day) FROM cycle_summaries UNION ALL
        SELECT MAX(day) FROM review_indices UNION ALL SELECT MAX(day) FROM notes WHERE owner=?
        AND (json_extract(body,'$.journal.stamp') IS NOT NULL OR json_extract(body,'$.node.confirmed')=1))""",
        (owner,),
    ).fetchone()[0]
    sessions = [r[0] for r in db.execute("SELECT day FROM sessions ORDER BY day")]
    newer = None
    result = []
    for row in records:
        start = row["start"]
        active = bool(row["active"])
        end = None
        if active:
            end = (
                max(start, latest or start)
                if not newer
                else db.execute(
                    "SELECT MAX(day) FROM sessions WHERE day<? AND day>=?",
                    (newer, start),
                ).fetchone()[0]
            )
        status = ("已结束" if newer else "进行中") if active else "起点已撤销"
        result.append(
            dict(
                start=start,
                end=end,
                status=status,
                name=start.replace("-", ".") + "周期",
                headline=row["headline"] or "",
                excerpt=row["excerpt"] or "",
                revision=row["revision"],
                phase_nodes=phase_nodes(json.loads(row["phases"] or "[]"), end, sessions),
            )
        )
        if active:
            newer = start
    return result


def phase_nodes(phases, end, sessions):
    """Locate each visible boundary by verified session, independently of quote coverage."""
    nodes = []
    for i, phase in enumerate(phases):
        if not end or phase["start"] > end:
            break
        first = bisect_left(sessions, phase["start"])
        day = sessions[first] if first < len(sessions) else None
        if day and (day > end or (i + 1 < len(phases) and day >= phases[i + 1]["start"])):
            day = None
        nodes.append(dict(phase, day=day))
    return nodes


def description_versions(db, owner, start, limit=-1):
    records = db.execute(
        """SELECT d.rev,d.stamp,d.body,o.fields FROM cycle_descriptions d
           LEFT JOIN cycle_overviews o USING(owner,start,rev)
           WHERE d.owner=? AND d.start=? ORDER BY d.rev DESC LIMIT ?""",
        (owner, start, limit),
    )
    return [
        dict(rev=r["rev"], stamp=r["stamp"], body=r["body"], **json.loads(r["fields"] or "{}"))
        for r in records
    ]


def archive_detail(db, owner, start):
    meta = next((a for a in directory(db, owner) if a["start"] == start), None)
    if meta is None:
        return None
    versions = description_versions(db, owner, start, 1)
    latest = versions[0] if versions else {}
    days = []
    if meta["end"]:
        notes = ReviewStore.notes(db, owner, meta["end"], since=start)
        first = notes.get(start, {})
        node = first.get("published_node") or first.get("node", {})
        days = cycle_track(db, meta["end"], notes, [(start, {"node": node})], include_strengths=True)["days"]
        for d in days:
            record = notes.get(d["day"], {})
            legacy = record.get("published_node") or record.get("node", {})
            d["assessment"] = legacy.get("assessment", "")
            d["forms"] = legacy.get("forms", [])
            d["leaders"] = legacy.get("leaders", "")
            d["legacy_draft"] = not legacy.get("confirmed")
            d["node"] = legacy if legacy.get("confirmed") else {}
            d["journal"] = record.get("journal", {})
    return dict(
        **meta,
        description=latest.get("body", ""),
        mainline=latest.get("mainline", ""),
        leaders=latest.get("leaders", ""),
        height=latest.get("height", ""),
        phases=latest.get("phases", []),
        formats=latest.get("formats", {}),
        stamp=latest.get("stamp"),
        days=days,
    )


def keep_formats(value, previous):
    """Legacy editors send only plain text. Offsets remain valid for unchanged fields."""
    formats = value.pop("formats", None)
    if formats is None:
        formats = {k: v for k, v in previous.get("formats", {}).items() if previous[k] == value.get(k)}
    if formats:
        value["formats"] = formats


def validate_phases(db, start, end, phases, previous):
    if not end:
        raise ValueError("周期起点已撤销，请先恢复起点再修改阶段")
    if not phases:
        return
    starts = [p["start"] for p in phases]
    if starts[0] != start or starts != sorted(set(starts)):
        raise ValueError("第一阶段须从周期起点开始，后续阶段起始日须依次递增")
    # Splitting a parent cycle hides later boundaries. Keep them until explicitly cleared.
    hidden = [p for p in previous if p["start"] > end]
    if [p for p in phases if p["start"] > end] != hidden:
        raise ValueError("阶段起始日超出当前周期，请核对周期范围")
    sessions = [r[0] for r in db.execute(
        "SELECT day FROM sessions WHERE day BETWEEN ? AND ? ORDER BY day", (start, end)
    )]
    bounds = [bisect_left(sessions, d) for d in starts if d <= end] + [len(sessions)]
    for index, (left, right) in enumerate(zip(bounds, bounds[1:]), 1):
        if left == right:
            raise ValueError(f"第 {index} 阶段没有交易日，请调整分界")


def save_description(db, owner, start, revision, content, overview=None):
    meta = next((a for a in directory(db, owner) if a["start"] == start), None)
    if meta is None:
        raise KeyError(start)
    versions = description_versions(db, owner, start, 1)
    latest = versions[0] if versions else {}
    current = latest.get("rev", 0)
    old = {k: latest.get(k, "") for k in ("mainline", "leaders", "height")}
    old["description"] = latest.get("body", "")
    old["phases"] = latest.get("phases", [])
    value = {**old, **(overview or {}), "description": content}
    if latest.get("formats"):
        old["formats"] = latest["formats"]
    keep_formats(value, old)
    if value == old:
        return current
    if revision != current:
        raise Conflict("周期档案已被修改，请保留草稿并核对最新版本")
    if value["phases"] != old["phases"]:
        validate_phases(db, start, meta["end"], value["phases"], old["phases"])
    if value["phases"]:
        # History uses the end at submission. The active view uses the current end.
        value["phase_end"] = meta["end"]
    db.execute(
        "INSERT INTO cycle_descriptions VALUES(?,?,?,?,?)",
        (owner, start, current + 1, now().isoformat(), content),
    )
    del value["description"]
    db.execute(
        "INSERT INTO cycle_overviews VALUES(?,?,?,?)",
        (owner, start, current + 1, json.dumps(value, ensure_ascii=False)),
    )
    return current + 1


def day_quotes(db, day):
    def same_day(row):
        return all(str(row[key]).replace("-", "") == day.replace("-", "")
                   for key in ("day", "date", "trade_date") if row.get(key))

    fact = ReviewStore.get(db, "facts", day, {})
    universe = ReviewStore.get(db, "universe", day, {})
    stocks = fact.get("stocks", []) if same_day(fact) else []
    rows = universe.get("rows", {}) if same_day(universe) else {}
    return quotes(dict(stocks=[s for s in stocks if same_day(s)]),
                  dict(rows={c:r for c,r in rows.items() if same_day(r)}))


def attach_stock_quotes(groups, prices):
    for group in groups:
        seen = set()
        for stock in group["stocks"]:
            code, name = stock["code"], stock["name"]
            if not code:
                matches = [c for c, q in prices.items() if q.get("name") == name]
                if len(matches) > 1:
                    raise ValueError(f"{name} 匹配多只标的，请填写代码")
                code = matches[0] if matches else ""
            quote = prices.get(code, {})
            if code and name and quote.get("name") and name != quote["name"]:
                raise ValueError(f"{code} 与当日名称不匹配，请核对")
            if (code or name) in seen:
                raise ValueError("同一组内有重复标的")
            seen.add(code or name)
            stock.update(
                code=code, name=quote.get("name") or name, change=quote.get("change")
            )
