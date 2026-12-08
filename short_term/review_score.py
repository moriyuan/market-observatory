"""Daily score anchors ported from sector-dashboard/backend/emotion_score.py (2026-11-10)."""


def _lerp(value, anchors):
    """分段线性映射：anchors=[(x,分),...] 按 x 升序，两端钳制，结果按 0.5 取整。"""
    if value <= anchors[0][0]:
        s = anchors[0][1]
    else:
        s = anchors[-1][1]
        for (xa, sa), (xb, sb) in zip(anchors, anchors[1:]):
            if value <= xb:
                s = sa + (sb - sa) * (value - xa) / (xb - xa)
                break
    return round(s * 2) / 2


def _surge(today, prev5):
    """今日值 ÷ 近 5 日均值 → (ratio, base)；样本 <3 天或均值为 0 返回 None。"""
    if not prev5 or len(prev5) < 3:
        return None
    base = sum(prev5) / len(prev5)
    if base <= 0:
        return None
    return today / base, base


def _ice_dims(breadth, boards, leaders, leaders_note, prev5_ld=None, yday=None, *,
              kpl_drawdown=None, wind=False):
    dims = []
    if breadth and breadth[1] is not None:
        up_n, down_n = breadth
        n = down_n or 0
        if n < 3000:
            s = 0
        elif n < 3600:
            s = 0.5
        else:
            s = _lerp(n, [(3600, 1), (4000, 2), (4400, 3), (4800, 4), (5000, 5)])
        dims.append({"key": "breadth", "name": "下跌广度", "score": s, "input": n})
    if boards:
        lu, ld, broken = boards["limit_up"], boards["limit_down"], boards["broken"]
        s = 0 if ld < 15 else _lerp(ld, [(15, 1), (25, 2), (40, 3), (60, 4)])
        bonus = 2 if ld > lu else 0
        dims.append(
            {
                "key": "limit_down",
                "name": "跌停个数",
                "score": min(s + bonus, 6),
                "input": ld,
                "bonus": bonus,
            }
        )
        sample = lu + broken if broken is not None else 0
        if sample >= 10:
            rate = lu / sample * 100
            dims.append(
                {
                    "key": "seal_rate",
                    "name": "封板率(冰)",
                    "score": _lerp(rate, [(50, 2), (58, 1), (66, 0)]),
                    "input": round(rate, 1),
                }
            )
        surge = _surge(ld, prev5_ld)
        if surge:
            ratio, base = surge
            s = 0 if ratio <= 1.8 else _lerp(ratio, [(1.8, 1), (3, 2)])
            dims.append(
                {
                    "key": "ld_surge",
                    "name": "跌停放大",
                    "score": s,
                    "input": round(ratio, 2),
                    "base": round(base, 1),
                }
            )
    if leaders is not None:
        changes = leaders
        if len(changes) >= 3:  # 样本太小不记分，防单股噪声
            avg = sum(c for c, _ in changes) / len(changes)
            threshold = 3 if wind else 5
            if wind:
                avg = round(avg, 12)  # Remove summation noise, not the displayed 2-decimal rounding.
            s1 = 0 if avg > -threshold else _lerp(-avg, [(threshold, 1), (8, 2)])
            s2 = 2 if any(dn for _, dn in changes) else 0
            dims.append(
                {
                    "key": "leaders",
                    "name": "龙头表现(冰)",
                    "score": max(s1, s2),
                    "input": round(avg, 2),
                    "count": len(changes),
                    "note": leaders_note,
                }
            )
    dd = kpl_drawdown if kpl_drawdown is not None else (boards or {}).get("drawdown")
    if dd is not None:
        s = 0 if dd <= 10 else _lerp(dd, [(10, 1), (20, 2), (40, 3)])
        dims.append({"key": "drawdown", "name": "大面个数", "score": s, "input": dd})
        if kpl_drawdown is not None:
            dims[-1]["note"] = "开盘啦大幅回撤"
    if yday:
        if yday.get("lu"):
            avg, n = yday["lu"]
            if n >= 5:
                s = 0 if avg >= 0 else _lerp(-avg, [(0, 1), (1.5, 1.5), (2.5, 2)])
                dims.append(
                    {
                        "key": "lu_yday",
                        "name": "昨涨停今表现",
                        "score": s,
                        "input": avg,
                        "count": n,
                    }
                )
        if yday.get("streak"):
            avg, n = yday["streak"]
            if n >= 3:
                s = 0 if avg >= 0 else _lerp(-avg, [(0, 1), (1.5, 1.5), (3, 2)])
                dims.append(
                    {
                        "key": "st_yday",
                        "name": "昨连板今表现",
                        "score": s,
                        "input": avg,
                        "count": n,
                    }
                )
    return dims


def _climax_dims(
    breadth,
    boards,
    leaders,
    leaders_note,
    max_boards,
    promote=None,
    prev5_lu=None,
    prev5_lu_amount=None,
    yday=None,
    abnormal=None,
    hi3=None,
):
    dims = []
    if breadth and breadth[0] is not None:
        up_n, _ = breadth
        n = up_n or 0
        s = 0 if n < 3800 else _lerp(n, [(3800, 1), (4200, 2), (4600, 3), (5000, 4)])
        dims.append({"key": "breadth", "name": "上涨广度", "score": s, "input": n})
    if boards:
        lu, broken = boards["limit_up"], boards["broken"]
        s = 0 if lu < 70 else _lerp(lu, [(70, 1), (85, 2), (100, 3), (115, 4)])
        dim = {"key": "limit_up", "name": "涨停个数", "score": s, "input": lu}
        # 成交额加成：今日涨停股成交额 ÷ 近 5 日均值，2/3 倍 → +1/+2 两档，
        # 叠加在个数分上，本维合计最高 6（用户拍板 2026-11-09）
        lu_amount = boards.get("lu_amount")
        if lu_amount is not None:
            dim["lu_amount"] = round(lu_amount / 1e8, 2)  # 亿元
        bonus = 0
        surge = _surge(lu_amount or 0, prev5_lu_amount) if lu_amount else None
        if surge:
            ratio, base = surge
            dim["amount_ratio"] = round(ratio, 2)
            dim["amount_base"] = round(base / 1e8, 2)  # 近5日均值，亿元
            bonus = 0 if ratio < 2 else _lerp(ratio, [(2, 1), (3, 2)])
            if bonus:
                dim["bonus"] = bonus
        dim["score"] = min(s + bonus, 6)
        dims.append(dim)
        sample = lu + broken if broken is not None else 0
        if sample >= 10:
            rate = lu / sample * 100
            dims.append(
                {
                    "key": "seal_rate",
                    "name": "封板率(潮)",
                    "score": 0 if rate <= 80 else _lerp(rate, [(80, 1), (85, 2)]),
                    "input": round(rate, 1),
                }
            )
        surge = _surge(lu, prev5_lu)
        if surge:
            ratio, base = surge
            s = 0 if ratio <= 1.3 else _lerp(ratio, [(1.3, 1), (1.7, 2)])
            dims.append(
                {
                    "key": "lu_surge",
                    "name": "涨停放大",
                    "score": s,
                    "input": round(ratio, 2),
                    "base": round(base, 1),
                }
            )
    if leaders is not None:
        changes = leaders
        if len(changes) >= 3:  # 样本太小不记分，防单股噪声
            avg = sum(c for c, _ in changes) / len(changes)
            s = 0 if avg <= 3 else _lerp(avg, [(3, 1), (6, 2)])
            dims.append(
                {
                    "key": "leaders",
                    "name": "龙头表现(潮)",
                    "score": s,
                    "input": round(avg, 2),
                    "count": len(changes),
                    "note": leaders_note,
                }
            )
    if max_boards is not None:
        # 6 板起步，6 / 7 / 8 / 9+ 四档（整数保持阶梯）；
        # 绕异动高度（10 日 ≥100% 或 30 日 ≥200% 个股出现）额外 +1，合计封顶 5
        s = 0 if max_boards < 6 else min(max_boards - 5, 4)
        dim = {"key": "max_boards", "name": "最高板", "input": max_boards}
        bonus = 1 if abnormal else 0
        if abnormal:
            dim["abnormal"] = abnormal
        if bonus:
            dim["bonus"] = bonus
        dim["score"] = min(s + bonus, 5)
        dims.append(dim)
    if hi3 is not None:
        # 高位股群：当日 3 板及以上家数，5 家→1、7 家→2 线性
        dims.append(
            {
                "key": "hi3",
                "name": "高位股群",
                "score": 0 if hi3 < 5 else _lerp(hi3, [(5, 1), (7, 2)]),
                "input": hi3,
            }
        )
    if promote:
        rate, count = promote
        dims.append(
            {
                "key": "promote",
                "name": "连板晋级率",
                "score": 0 if rate <= 45 else _lerp(rate, [(45, 1), (60, 2)]),
                "input": round(rate, 1),
                "count": count,
            }
        )
    if yday:
        if yday.get("lu"):
            avg, n = yday["lu"]
            if n >= 5:
                s = 0 if avg <= 2 else _lerp(avg, [(2, 1), (3, 1.5), (4, 2)])
                dims.append(
                    {
                        "key": "lu_yday",
                        "name": "昨涨停今表现",
                        "score": s,
                        "input": avg,
                        "count": n,
                    }
                )
        if yday.get("streak"):
            avg, n = yday["streak"]
            if n >= 3:
                s = 0 if avg <= 3 else _lerp(avg, [(3, 1), (4, 1.5), (5, 2)])
                dims.append(
                    {
                        "key": "st_yday",
                        "name": "昨连板今表现",
                        "score": s,
                        "input": avg,
                        "count": n,
                    }
                )
    return dims


def _sum(dims):
    if not dims:
        return None
    return round(sum(d["score"] for d in dims), 1)
