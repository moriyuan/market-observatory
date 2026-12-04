"""Cycle and stage edits share the archive history. Call within the note transaction."""
import hashlib
import json

from .review_archives import description_versions, directory, save_description
from .review_store import Conflict


def version(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()


def checked_directory(db, owner, expected):
    rows = directory(db, owner)
    if version(rows) != expected:
        raise Conflict("周期范围或阶段已变化，请核对最新档案后重新提交")
    return rows


def parent(rows, day):
    return next((a for a in rows if a["start"] <= day and a["status"] != "起点已撤销"), None)


def update_stage(db, owner, day, change):
    """After primary activation/withdrawal, modify only today's stage in its new parent."""
    if change.level == 1:
        return
    archive = parent(directory(db, owner), day)
    if not archive or not archive["end"] or day > archive["end"]:
        if change.level == 2:
            raise ValueError("二级节点需要一个已确认的上级周期")
        return
    start = archive["start"]
    boundary = next((p for p in archive["phase_nodes"][1:] if p["day"] == day), None)
    if not boundary and change.level == 0:
        return
    versions = description_versions(db, owner, start, 1)
    old = versions[0] if versions else {}
    phases = [dict(p) for p in old.get("phases", [])] or [dict(start=start, name="")]
    if boundary:
        phases = [p for p in phases if p["start"] != boundary["start"]]
    if change.level == 2:
        # Preserve the original non-trading boundary when editing its first session.
        name = change.name if change.name is not None else (boundary or {}).get("name", "")
        phases.append(dict(start=boundary["start"] if boundary else day, name=name.strip()))
        phases.sort(key=lambda p: p["start"])
    save_description(db, owner, start, archive["revision"], old.get("body", ""), {"phases": phases})


def impact(db, before, after, day):
    """Summarize the actual new layout, including restored or hidden stages."""
    def shape(row):
        return [p["start"] for p in row["phase_nodes"]]
    def active(rows):
        return {r["start"]: r for r in rows if r["status"] != "起点已撤销"}
    old, new = active(before), active(after)
    if old.keys() == new.keys() and all(shape(r) == shape(new[s]) for s, r in old.items()):
        return []
    lines = []
    for start in sorted(old.keys() | new.keys()):
        prev, curr = old.get(start), new.get(start)
        if not curr:
            lines.append(f"撤销 {start} 周期起点，原档案与阶段保留在历史中。")
            continue
        if prev and prev["end"] == curr["end"] and shape(prev) == shape(curr):
            continue
        nodes = curr["phase_nodes"]
        lines.append(f"周期 {start} 至 {curr['end'] or '待核验'} · " +
                     (f"{len(nodes)} 个阶段" if nodes else "未分段"))
        for i, p in enumerate(nodes):
            end = curr["end"]
            if i + 1 < len(nodes):
                end = db.execute("SELECT MAX(day) FROM sessions WHERE day<?", (nodes[i+1]["start"],)).fetchone()[0]
            lines.append(f"第 {i+1} 阶段 {p.get('name', '')}　{p['day'] or '待核验'} 至 {end}" +
                         (f"（分界 {p['start']}）" if p["day"] != p["start"] else ""))
        if prev:
            for p in prev["phase_nodes"]:
                if p["start"] not in shape(curr):
                    verb = "暂时隐藏" if curr["end"] and p["start"] > curr["end"] else "移除"
                    lines.append(f"{verb} {p['start']} 阶段分界。")
    prior, current = parent(before, day), parent(after, day)
    origin = lambda row: row["start"] if row else "无起点"
    if origin(prior) != origin(current):
        lines.append(f"{day} 起新日评按所属周期读取主线、行情关联和前排，已提交日卡保留原快照。")
    lines.append("涨停股追踪与题材来源 " + (
        f"{origin(prior)} → {origin(current)}" if origin(prior) != origin(current)
        else f"仍为 {origin(current)}"))
    return lines
