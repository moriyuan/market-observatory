"""Point-in-time post-close quote enrichment. Turnover is expressed as a percentage."""

import math

from .review_data import detail, ranked
from .sources.base import SourceError


def actual_turnover(packet, code, day):
    if (
        str(packet.get("day")).replace("-", "") != day.replace("-", "")
        or packet.get("code") != code
    ):
        return None
    q = packet.get("real", {})
    try:
        price, volume, shares, cap, free_cap, ordinary = [
            float(q[k])
            for k in (
                "last_px",
                "total_amount",
                "circulation_amount",
                "circulation_value",
                "actualcirculation_value",
                "turnover_ratio",
            )
        ]
        clock = int(q["time"]) // 1000
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    values = (price, volume, shares, cap, free_cap, ordinary)
    if not all(math.isfinite(v) for v in values) or not 150000 <= clock <= 235959:
        return None
    if min(price, shares, cap, free_cap) <= 0 or volume < 0 or free_cap > cap * 1.001:
        return None
    # Validate the price denominator as well as the vendor volume unit (100 shares per lot).
    if (
        abs(shares * price / cap - 1) > 0.002
        or abs(volume * 10000 / shares - ordinary) > 0.025
    ):
        return None
    return round(volume * 10000 * price / free_cap, 4)


def enrich_turnover(store, source, day):
    with store.connect() as db:
        f = store.get(db, "facts", day, {})
        u = store.get(db, "universe", day, {})
        if not u:
            return
        codes = set()
        for t in ranked(f)[:3]:
            codes.update(r["code"] for r in detail(db, day, t["name"])["rows"])
        pending = sorted(
            c
            for c in codes
            if c in u["rows"] and u["rows"][c].get("actual_turnover") is None
        )
    for start in range(0, len(pending), 20):
        updates = {}
        for code in pending[start : start + 20]:
            try:
                packet = source._app("StockL2Data", "GetStockPanKou", StockID=code)
                value = actual_turnover(packet, code, day)
                if value is not None:
                    updates[code] = value
            except SourceError:
                continue
        if updates:
            with store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                u = store.get(db, "universe", day)
                for code, value in updates.items():
                    if code in u["rows"]:
                        u["rows"][code]["actual_turnover"] = value
                store.put(db, "universe", day, u)
