"""Cycle rosters and market aliases are dated changes. Journal entries are daily snapshots."""

import json

from . import review_boundaries as boundaries
from .review_archives import attach_stock_quotes, day_quotes, description_versions, save_description
from .review_cycle import ranked
from .review_store import Conflict, ReviewStore, packed


def overview(db, user, start):
    versions = description_versions(db, user, start, 1) if start else []
    return versions[0] if versions else {}


def members(rows):
    return [{k: s[k] for k in ("code", "name", "identity")} for s in rows]


def closing_day(db, user, day):
    return db.execute(
        """SELECT max(day) FROM sessions WHERE day>=? AND day<(
           SELECT min(start) FROM cycle_archives WHERE owner=? AND active=1 AND start>?)""",
        (day, user, day),
    ).fetchone()[0]


def timeline(db, user, day, start, end, mainline, prices=None):
    ctx = dict(start=start, end=end, mainline=mainline, alias="", roster=[],
               since="", next_roster="", next_alias="")
    if not mainline:
        return ctx
    for field in ("alias", "roster"):
        where = f"FROM cycle_focus_changes WHERE owner=? AND start=? AND mainline=? AND {field} IS NOT NULL"
        args = (user, start, mainline, day)
        row = db.execute(f"SELECT day,{field} {where} AND day<=? ORDER BY day DESC LIMIT 1", args).fetchone()
        following = db.execute(f"SELECT min(day) {where} AND day>? AND day<=?",
                               (*args, end or "9999-12-31")).fetchone()[0]
        ctx["next_" + field] = following or ""
        if not row:
            continue
        if field == "alias":
            ctx["alias"] = row[field]
        else:
            ctx["since"] = row["day"]
            ctx["roster"] = json.loads(row[field])
    if ctx["roster"]:
        prices = day_quotes(db, day) if prices is None else prices
        for s in ctx["roster"]:
            quote = prices.get(s["code"], {})
            s.update(name=quote.get("name") or s["name"], change=quote.get("change"))
    return ctx


def context(db, user, day, archives, prices=None):
    active = boundaries.parent(archives, day)
    start = active["start"] if active else ""
    end = max(day, active["end"] or day) if active else ""
    saved = overview(db, user, start)
    ctx = timeline(db, user, day, start, end, saved.get("mainline", ""), prices)
    ctx["leaders"] = saved.get("leaders", "")
    if day != start and any(a["start"] == day for a in archives):
        restored = overview(db, user, day)
        ctx["restore"] = timeline(db, user, day, day, end or closing_day(db, user, day) or "",
                                  restored.get("mainline", ""), prices)
        ctx["restore"]["leaders"] = restored.get("leaders", "")
    # Include later edits that can change the range shown in the preview, even
    # after an edit and reversal. Quotes are public and don't lock a draft.
    changes = [tuple(r) for r in db.execute(
        """SELECT start,mainline,day,rev FROM cycle_focus_changes
           WHERE owner=? AND start IN (?,?) ORDER BY start,mainline,day""", (user, start, day)
    )]
    ctx["version"] = boundaries.version([user, day, archives, changes])
    return ctx


def validate_strongest(db, day, focus, old, groups):
    strongest, source = focus["strongest"], focus["source"]
    if bool(strongest) != (source != "none"):
        raise ValueError("请核对最强题材及选择来源")
    if not strongest or (strongest, source) == (old.get("strongest"), old.get("source")):
        return
    fact = ReviewStore.get(db, "facts", day, {})
    rows = ranked(fact) if fact.get("date", day) == day else []
    if source == "rank":
        if (not fact.get("complete") or not rows
                or (len(rows) > 1 and all((rows[0][k] or 0) == (rows[1][k] or 0)
                                          for k in ("count", "multi", "high")))):
            raise ValueError("收盘池不完整或榜首并列，请手动选择最强题材")
        winner = rows[0]["name"]
        if strongest != (focus["mainline"] if winner == focus["alias"] else winner):
            raise ValueError("榜首已变化，请核对最强题材")
    elif strongest not in {focus["mainline"], old.get("strongest"),
                           *(g.theme for g in groups), *(r["name"] for r in rows)}:
        raise ValueError("请从主线、当日榜单或已选方向中选择最强题材")


def prepare(db, user, day, archives, body, prior, prices):
    edit, old = body.journal.focus, prior.get("focus", {})
    if not edit:
        if old:
            raise Conflict("此日已有主线或最强题材快照，请刷新页面后再编辑")
        return None, [], ""
    ctx = context(db, user, day, archives, prices)
    if ctx["version"] != edit.version:
        raise Conflict("周期、主线关联或前排名单已变化，请保留草稿并核对最新版本")
    focus = edit.model_dump(exclude={"version"})
    if focus["alias"] and focus["strongest"] == focus["alias"]:
        focus["strongest"] = focus["mainline"]
    if old and focus == dict(old, roster=members(old["roster"])):
        return old, [], ""
    if body.boundary.level == 1 and ctx["start"] != day:
        ctx = ctx.get("restore") or timeline(db, user, day, day, ctx["end"] or day, "", prices)
    elif body.boundary.level != 1 and ctx["start"] == day:
        raise Conflict("撤销周期起点时请保留日评快照，提交后再调整主线")
    initialize = edit.mainline if day == ctx["start"] and not ctx["mainline"] else ""
    if edit.start != ctx["start"] or edit.mainline != (initialize or ctx["mainline"]):
        raise Conflict("此日所属周期或主线已变化，请核对最新档案")
    if not edit.mainline and (edit.alias or edit.roster):
        raise ValueError("请先在周期档案中登记主线")
    if initialize:
        ctx = timeline(db, user, day, day, ctx["end"], initialize, prices)
    validate_strongest(db, day, focus, old, body.journal.groups)
    rows = focus["roster"]
    attach_stock_quotes([dict(stocks=rows)], prices)
    saved = {s["code"]: s for s in old.get("roster", [])}
    for s in rows:
        if not s["code"]:
            raise ValueError("主线前排请选定股票代码")
        previous = saved.get(s["code"], {})
        if s["change"] is None and previous:
            s["change"] = previous.get("change")
        if not s["name"]:
            s["name"] = previous.get("name", "")

    # Compare with the saved snapshot when editing that day. Backfilling an
    # earlier change doesn't turn a later text-only edit into a roster change.
    same_cycle = old.get("start") == edit.start and old.get("mainline") == edit.mainline
    base = old if same_cycle else ctx
    roster = members(rows)
    roster_changed = roster != members(base["roster"])
    alias_changed = edit.alias != base["alias"]
    if same_cycle and not roster_changed:
        focus["roster"] = old["roster"]
    if roster_changed or alias_changed:
        db.execute(
            """INSERT INTO cycle_focus_changes(owner,start,mainline,day,rev,alias,roster)
               VALUES(?,?,?,?,?,?,?) ON CONFLICT(owner,start,mainline,day) DO UPDATE SET
               rev=excluded.rev,alias=coalesce(excluded.alias,alias),roster=coalesce(excluded.roster,roster)""",
            (user, edit.start, edit.mainline, day, body.journal.revision + 1,
             edit.alias if alias_changed else None, packed(roster) if roster_changed else None),
        )
    preview = []
    if alias_changed:
        end = (f"{ctx['next_alias']} 前" if ctx["next_alias"] else closing_day(db, user, day) or "本周期结束")
        preview.append(f"{day} 起至 {end}，主线「{edit.mainline}」的行情名由"
                       f"「{base['alias'] or '未关联'}」改为「{edit.alias or '未关联'}」。后续已提交日评保留原快照。")
    return focus, preview, initialize


def register_mainline(db, user, day, mainline):
    old = overview(db, user, day)
    save_description(db, user, day, old.get("rev", 0), old.get("body", ""), {"mainline": mainline})


def guard_legacy_boundary(db, user, day):
    row = db.execute(
        """SELECT 1 FROM notes WHERE owner=? AND day>=?
           AND day<coalesce((SELECT min(start) FROM cycle_archives WHERE owner=? AND active=1 AND start>?), '9999')
           AND json_type(body,'$.journal.focus')='object' LIMIT 1""", (user, day, user, day)
    ).fetchone()
    if row:
        raise Conflict("此范围已有复盘快照，请在新版页面核对周期起点变更")


def rename_preview(db, user, start, edit):
    if "mainline" not in edit.model_fields_set:
        return []
    name = overview(db, user, start).get("mainline", "")
    if not name or name == edit.mainline:
        return []
    if not db.execute("""SELECT 1 FROM notes WHERE owner=? AND day>=?
                         AND json_extract(body,'$.journal.focus.start')=? LIMIT 1""",
                      (user, start, start)).fetchone():
        return []
    if edit.boundary_version is None:
        raise Conflict("周期已有主线快照，请在新版页面核对主线变更")
    end = closing_day(db, user, start) or "本周期结束"
    return [f"{start} 至 {end} 的周期主线由「{name}」改为「{edit.mainline or '未登记'}」。"
            "新日评按新主线读取名单与行情关联，已提交日评保留原快照。"]
