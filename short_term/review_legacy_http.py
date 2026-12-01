"""Reuse the original dashboard's versioned, public post-close inputs."""

from datetime import datetime

from .clock import TZ
from .review_legacy import _kline_stats, _limit_down, _valid_hs


def public_close(session, base, day):
    url = base.rstrip("/") + "/api/gainers"

    def page(**params):
        response = session.get(
            url, params=dict(date=day, mode="close", **params), timeout=15
        )
        response.raise_for_status()
        packet = response.json()
        meta = packet["meta"]
        if (
            meta.get("trade_date") != day
            or meta.get("mode") != "close"
            or meta.get("status") != "available"
            or not meta.get("revision")
            or meta.get("provisional")
        ):
            raise ValueError("原系统缺少已确认收盘快照")
        return packet

    first = page(limit=1)
    total = first["total"]
    revision = first["meta"]["revision"]
    if total < 1:
        raise ValueError("原系统收盘榜为空")
    rows = {}
    pending = ["00", "30", "60", "68"]
    while pending:
        prefix = pending.pop()
        part = page(limit=500, revision=revision, q=prefix)
        if part["meta"]["revision"] != revision:
            raise ValueError("收盘榜修订已变化")
        if part["total"] > 500:
            if len(prefix) >= 6:
                raise ValueError("收盘榜分组计数异常")
            pending.extend(prefix + n for n in "0123456789")
            continue
        if len(part["rows"]) != part["total"]:
            raise ValueError("收盘榜分组不完整")
        rows.update(
            (r["code"], r) for r in part["rows"] if r["code"].startswith(prefix)
        )
    if len(rows) != total:
        raise ValueError(f"旧收盘榜有效行数 {len(rows)}/{total}")
    return dict(day=day, revision=revision, rows=list(rows.values()))


def current_pool(session, base, day):
    clock = datetime.now(TZ)
    if day != clock.date().isoformat() or clock.hour < 15:
        return None
    response = session.get(base.rstrip("/") + "/api/leaders", timeout=10)
    response.raise_for_status()
    for pool in response.json()["pools"]:
        if pool["pool"] == "emotion" and isinstance(pool.get("rows"), list):
            return dict(at=clock.isoformat(), codes=[r["code"] for r in pool["rows"]])
    return None


def apply_close(store, packet, pool=None):
    day = packet["day"]
    valid = _valid_hs(packet["rows"])
    stats = _kline_stats(packet["rows"])
    if not valid:
        raise ValueError("无有效收盘样本")
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        fact = store.get(db, "facts", day)
        if not fact:
            return
        # The published score is kept intact by compute_scores.
        fact.update(
            kline_drawdown=stats["drawdown"],
            kline_lu_amount=stats["lu_amount"],
            legacy_close_revision=packet["revision"],
            legacy_valid_count=len(valid),
            legacy_sealed=sorted(stats["sealed_codes"]),
        )
        if pool is not None:
            fact["emotion_pool"] = pool
        snapshot = fact.get("emotion_pool")
        if snapshot:
            codes = snapshot["codes"]
            note = "emotion_pool"
            if not codes:
                yesterday = store.neighbors(db, day)[0]
                before = store.neighbors(db, yesterday)[0] if yesterday else None
                prev = store.get(db, "facts", yesterday, {}).get("legacy_sealed")
                earlier = store.get(db, "facts", before, {}).get("legacy_sealed")
                codes = (
                    sorted(set(prev) & set(earlier))
                    if prev is not None and earlier is not None
                    else []
                )
                note = "kline_streak"
            fact["leaders_close"] = [
                (valid[c]["change"], _limit_down(valid[c])) for c in codes if c in valid
            ]
            fact["leaders_basis"] = note
        store.put(db, "facts", day, fact)
        universe = store.get(db, "universe", day, {})
        dest = universe.setdefault("rows", {})
        for r in packet["rows"]:
            item = dest.setdefault(r["code"], dict(code=r["code"], name=r["name"]))
            for key in ("price", "change"):
                if (
                    item.get(key) is None or key in item.get("tdx_fields", [])
                ) and r.get(key) is not None:
                    item[key] = r[key]
                    if key in item.get("tdx_fields", []):
                        item["tdx_fields"].remove(key)
            names = [
                s["name"]
                for group in ("concepts", "industry")
                for s in r.get(group, [])
                if s.get("name")
            ]
            if names:
                item["dated_themes"] = names
        store.put(db, "universe", day, universe)
