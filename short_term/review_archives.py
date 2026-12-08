"""Private archive boundaries and dated, user-selected evidence."""

import json
import math
from bisect import bisect_left
from collections import defaultdict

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


def strength_board(rows):
    """Accept a dated publisher board as a unit. A corrupt row invalidates that session."""
    if not isinstance(rows, list) or not rows:
        return {}
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            return {}
        code, name, strength = (row.get(k) for k in ("code", "name", "strength"))
        if (not isinstance(code, str) or not code or code in result or not isinstance(name, str)
                or not name.strip() or type(strength) not in (int, float) or not math.isfinite(strength)):
            return {}
        result[code] = (name, strength)
    return result


def cycle_theme_ranking(db, owner, start, day):
    archive = next((item for item in directory(db, owner) if item["start"] == start), None)
    if archive is None:
        raise KeyError(start)
    end = min(day, archive["end"]) if archive["end"] else None
    sessions = db.execute("""
        SELECT s.day, b.body, CASE WHEN json_extract(f.body,'$.source')='开盘啦收盘复盘'
            AND json_extract(f.body,'$.date')=s.day THEN json_extract(f.body,'$.strength') END AS board
        FROM sessions s LEFT JOIN facts f USING(day) LEFT JOIN kpl_strength_boards b USING(day)
        WHERE s.day BETWEEN ? AND ? ORDER BY s.day
    """, (start, end))
    totals, missing, count = {}, [], 0
    for session, cached, fact in sessions:
        count += 1
        board = strength_board(json.loads(fact or "null")) or strength_board(json.loads(cached or "null"))
        if not board:
            missing.append(session)
            continue
        for code, (name, strength) in board.items():
            item = totals.setdefault(code, dict(code=code, total=0))
            item["name"] = name
            item["total"] += strength
    ranking = sorted(totals.values(), key=lambda item: (-item["total"], item["code"]))
    return dict(start=start, end=end, sessions=count, missing=missing, rows=[] if missing else ranking[:5])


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
        cycle_lines=latest.get("cycle_lines"),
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
    if "cycle_lines" in latest:
        old["cycle_lines"] = latest["cycle_lines"]
    value = {**old, **(overview or {}), "description": content}
    if overview and "cycle_lines" in overview:
        lines = value["cycle_lines"]
        if len({line["name"] for line in lines}) != len(lines):
            raise ValueError("周期主线名称重复")
        leaders = {s["code"] for line in lines for s in line["stocks"] if s.get("leader")}
        for line in lines:
            if len({s["code"] for s in line["stocks"]}) != len(line["stocks"]):
                raise ValueError(f"「{line['name']}」中有重复的核心个股")
            for stock in line["stocks"]:
                if stock["code"] in leaders:
                    stock["leader"] = True
        value["mainline"] = "、".join(line["name"] for line in lines)
    elif "cycle_lines" in old and value["mainline"] != old["mainline"]:
        raise Conflict("请在编辑周期中修改已同步的周期主线")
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


def attach_stock_quotes(groups, prices, *, saved_stocks=()):
    # Historical journals may use the exchange's dated short name for the same code.
    saved_changes = defaultdict(set)
    for saved in saved_stocks:
        if saved.get("code") and saved.get("name"):
            saved_changes[saved["code"], saved["name"]].add(saved.get("change"))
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
            dated_name = quote.get("name")
            if dated_name == code:
                dated_name = ""
            change = quote.get("change")
            if code and name and dated_name and name != dated_name:
                changes = saved_changes.get((code, name))
                if not changes:
                    raise ValueError(f"{code} 与当日名称不匹配，请核对")
                dated_name = name
                change = next(iter(changes)) if len(changes) == 1 else None
            if (code or name) in seen:
                raise ValueError("同一组内有重复标的")
            seen.add(code or name)
            stock.update(
                code=code, name=dated_name or name or quote.get("name") or "", change=change
            )
