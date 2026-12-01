import json
import sqlite3
import zipfile
from contextlib import closing
from datetime import date, timedelta

from .review_store import ReviewStore
from .review_tdx import BAR, apply_day, build


def test_asof_adjustment_suspension_and_market_coverage(tmp_path):
    dates = [(date(2026, 6, 1) + timedelta(days=i)).isoformat() for i in range(32)]
    dates = [d for d in dates if date.fromisoformat(d).weekday() < 5]
    start, end = dates[-2:]
    catalog = {}
    archive, actions, market = (
        tmp_path / n for n in ("days.zip", "events.db", "market.db")
    )
    with (
        zipfile.ZipFile(archive, "w") as z,
        closing(sqlite3.connect(actions)) as db,
        db,
    ):
        db.execute("CREATE TABLE actions(symbol,asof,body)")
        for code, ex in (("600111", "SH"), ("000111", "SZ"), ("920111", "BJ")):
            symbol = code + "." + ex
            catalog[symbol] = dict(name=code, list_date="20200101", delist_date="")
            records = []
            for d in dates:
                if ex == "BJ" and d == end:
                    continue
                cl = 2000 if ex == "BJ" and d == start else 1000
                if ex == "SH" and d >= start:
                    cl = 900
                records.append(
                    BAR.pack(int(d.replace("-", "")), cl, cl, cl, cl, 100.0, 10, 0)
                )
            z.writestr(
                ex.lower() + "/lday/" + ex.lower() + code + ".day", b"".join(records)
            )
            db.execute(
                "INSERT INTO actions VALUES(?,?,?)",
                (
                    symbol,
                    end,
                    json.dumps([[start, 1, 1, 0, 0, 0]] if ex == "SH" else []),
                ),
            )
    build(archive, catalog, actions, dates, start, end, market)
    with closing(sqlite3.connect(market)) as db:
        assert db.execute(
            "SELECT r10,change FROM bars WHERE day=? AND code='920111'", (end,)
        ).fetchone() == (100, None)
        assert db.execute(
            "SELECT r20 FROM bars WHERE day=? AND code='600111'", (end,)
        ).fetchone() == (0,)
    store = ReviewStore(tmp_path)
    with store.connect() as db:
        store.put(db, "heights", start, dict(ten=dict(name="已发布")))
    assert apply_day(store, market, start)
    with store.connect() as db:
        heights = store.get(db, "heights", start)
        assert heights["ten"]["name"] == "已发布"
        assert heights["twenty"]["code"] == "920111"
