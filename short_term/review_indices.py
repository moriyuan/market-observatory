"""Closing index moves for verified trading sessions, collected off the request path."""

import math
from datetime import datetime

import requests

from .clock import TZ
from .review_store import valid_day

SYMBOLS = ("sh000001", "sz399001", "sz399006")
URL = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"


def closing_rows(packet, symbol, sessions):
    if packet.get("code") != 0:
        raise ValueError("指数日线返回错误")
    bars = packet["data"][symbol]["day"]
    if not bars:
        raise ValueError("指数日线为空")
    prices = {}
    for bar in bars:
        day = valid_day(bar[0])
        close = float(bar[2])
        if day in prices or not math.isfinite(close) or close <= 0:
            raise ValueError("指数收盘价或日期异常")
        prices[day] = close
    rows = []
    for day, prior in sessions:
        if day in prices and prior in prices:
            previous, close = prices[prior], prices[day]
            rows.append(
                (day, symbol, close, previous, round((close / previous - 1) * 100, 2))
            )
    return rows


def archive_indices(store, end, count):
    clock = datetime.now(TZ)
    with store.connect() as db:
        sessions = db.execute(
            """
            SELECT following,day FROM session_edges WHERE following<=?
            AND (following<? OR (following=? AND ?))
            ORDER BY following DESC LIMIT ?""",
            (
                end,
                clock.date().isoformat(),
                clock.date().isoformat(),
                clock.hour >= 15,
                count,
            ),
        ).fetchall()
    if not sessions:
        return
    errors = []
    for symbol in SYMBOLS:
        try:
            first, last = sessions[-1][1], sessions[0][0]
            response = requests.get(
                URL,
                params={"param": f"{symbol},day,{first},{last},{len(sessions) + 1},"},
                timeout=(5, 15),
            )
            response.raise_for_status()
            rows = closing_rows(response.json(), symbol, sessions)
            with store.connect() as db:
                db.executemany(
                    """INSERT INTO review_indices VALUES(?,?,?,?,?)
                       ON CONFLICT(day,symbol) DO UPDATE SET close=excluded.close,
                       previous_close=excluded.previous_close,change=excluded.change
                       WHERE close!=excluded.close OR previous_close!=excluded.previous_close OR change!=excluded.change""", rows
                )
            if len(rows) < len(sessions):
                errors.append(f"{symbol} 仅覆盖 {len(rows)}/{len(sessions)} 日")
        except (
            requests.RequestException,
            KeyError,
            IndexError,
            ValueError,
            TypeError,
        ) as exc:
            errors.append(f"{symbol} {type(exc).__name__}")
    if errors:
        raise ValueError("指数收盘归档待补：" + "、".join(errors))
