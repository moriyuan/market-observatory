"""Private archive boundaries and dated, user-selected evidence."""

from .review_cycle import cycle_track
from .review_store import Conflict, ReviewStore
from .review_data import quotes
from .terminal import now


def directory(db, owner):
    records = db.execute(
        """
        SELECT a.start,a.active,substr(d.body,1,120) AS excerpt,coalesce(d.rev,0) AS revision
        FROM cycle_archives a LEFT JOIN cycle_descriptions d
          ON a.owner=d.owner AND a.start=d.start AND d.rev=(SELECT MAX(v.rev) FROM cycle_descriptions v
              WHERE v.owner=a.owner AND v.start=a.start)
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
                excerpt=row["excerpt"] or "",
                revision=row["revision"],
            )
        )
        if active:
            newer = start
    return result


def archive_detail(db, owner, start):
    meta = next((a for a in directory(db, owner) if a["start"] == start), None)
    if meta is None:
        return None
    latest = db.execute(
        "SELECT stamp,body FROM cycle_descriptions WHERE owner=? AND start=? ORDER BY rev DESC LIMIT 1",
        (owner, start),
    ).fetchone()
    days = []
    if meta["end"]:
        notes = ReviewStore.notes(db, owner, meta["end"], since=start)
        first = notes.get(start, {})
        node = first.get("published_node") or first.get("node", {})
        days = cycle_track(db, meta["end"], notes, [(start, {"node": node})])["days"]
        for d in days:
            record = notes.get(d["day"], {})
            legacy = record.get("published_node") or record.get("node", {})
            d["assessment"] = legacy.get("assessment", "")
            d["forms"] = legacy.get("forms", [])
            d["leaders"] = legacy.get("leaders", "")
            d["legacy_draft"] = not legacy.get("confirmed")
            d["journal"] = record.get("journal", {})
    return dict(
        **meta,
        description=latest["body"] if latest else "",
        stamp=latest["stamp"] if latest else None,
        days=days,
    )


def save_description(db, owner, start, revision, content):
    if not db.execute(
        "SELECT 1 FROM cycle_archives WHERE owner=? AND start=?", (owner, start)
    ).fetchone():
        raise KeyError(start)
    row = db.execute(
        "SELECT rev,body FROM cycle_descriptions WHERE owner=? AND start=? ORDER BY rev DESC LIMIT 1",
        (owner, start),
    ).fetchone()
    current = row["rev"] if row else 0
    if (row["body"] if row else "") == content:
        return current
    if revision != current:
        raise Conflict("周期描述已被修改，请保留草稿并核对最新版本")
    db.execute(
        "INSERT INTO cycle_descriptions VALUES(?,?,?,?,?)",
        (owner, start, current + 1, now().isoformat(), content),
    )
    return current + 1


def day_quotes(db, day):
    return quotes(
        ReviewStore.get(db, "facts", day, {}), ReviewStore.get(db, "universe", day, {})
    )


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
