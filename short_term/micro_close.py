"""Date-checked micro-cap index or a certified ordinary-float bottom-400 basket."""
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
from math import inf
from statistics import mean

import requests

from .review_indices import URL
from .clock import TZ
from .sources.base import SourceError
from .sources.kaipanla import _HIS, _HQ, code_value, number, source_date


INDEX_NAMES = {'微盘股', '微盘股指数', '开盘啦微盘股指数'}
PREFIXES = ('00', '30', '60', '68', '92', '43', '83', '87', '88')
PROXY = '非 ST 流通市值最小 400 股等权'


def index_close(source, day):
    code = '803010'
    params = dict(c='ZhiShuL2Data', a='GetTrendIncremental', StockID=code,
                  Date=day, Day=day.replace('-', ''))
    hosts = (_HQ,_HIS) if day == datetime.now(TZ).date().isoformat() else (_HIS,_HQ)
    for host in hosts:
        try:
            raw = source._post(host,params)
            source_date(raw.get('day'),day)
            if raw.get('code') != code or not raw.get('trend'):
                continue
            last = raw['trend'][-1]
            if last[0] != '15:00':
                continue
            close, previous = number(last[1]),number(raw['preclose_px'])
            if close>0 and previous>0:
                return dict(code=code,day=day,close=close,previous=previous,change=100*(close-previous)/previous,
                            source='开盘啦微盘股指数')
        except (SourceError,OSError,ValueError,KeyError,IndexError,TypeError):
            continue
    return None


def risk_warning(name):
    return name.upper().lstrip('*').startswith(('ST', 'SST', 'S*ST'))


def verified_micro(record):
    return record and record.get('change') is not None and (
        record.get('source') == '开盘啦微盘股指数' or record.get('basis') == 'circulation_value')


def basket(bounds):
    """Accept membership only if every selected upper bound precedes every outside lower bound."""
    if len(bounds) < 400:
        return [], set()
    ordered = sorted(bounds, key=lambda c: (bounds[c][1], c))
    inside = ordered[:400]
    upper = bounds[inside[-1]][1], inside[-1]
    lower = min(((bounds[c][0], c) for c in ordered[400:]), default=(inf, ''))
    if upper[0] < inf and upper < lower:
        return inside, set()
    return [], {c for c, (lo, hi) in bounds.items()
                if lo < hi and (lo, c) <= upper and (hi, c) >= lower}


def micro_close(boards, today, bounds=None):
    for b in boards:
        if b.get('code') == '803010' and b.get('name') in INDEX_NAMES and b.get('change') is not None:
            return dict(change=number(b['change']), source='开盘啦微盘股指数', code=b['code'])
    codes, _ = basket(bounds or {})
    if codes and all(today[c][1] is not None for c in codes):
        return dict(change=round(mean(today[c][1] for c in codes), 12), source=PROXY,
                    basis='circulation_value', n=len(codes), codes=sorted(codes))


class MicroHistory:
    def __init__(self, source, workers):
        self.source, self.workers = source, workers
        self.bars = lru_cache(maxsize=2048)(self._bars)
        self.series_keys = set()
        self.plate_hints = defaultdict(set)

    def _bars(self, code, year):
        # Tencent's unadjusted daily close, traded lots, ordinary turnover (%) and traded value (万元).
        exchange = 'sh' if code.startswith(('60', '68')) else 'sz'
        symbol = exchange + code
        params = {'param': f'{symbol},day,{year}-01-01,{year}-12-31,260,'}
        response = requests.get(URL, params=params, timeout=(3, 8))
        response.raise_for_status()
        packet = response.json()
        bars = packet['data'][symbol]['day'] if packet.get('code') == 0 else []
        result = {}
        for r in bars:
            if len(r) > 8 and r[5] and r[7] and r[8]:
                price, lots, rate, amount = map(number, (r[2], r[5], r[7], r[8]))
                if min(price, lots, rate, amount) > 0:
                    # Allow one last-place unit for both rounded turnover and volume.
                    lo = price * max(0, lots-1) * 10000 / (rate+.01)
                    hi = price * (lots+1) * 10000 / (rate-.01) if rate > .01 else inf
                    result[r[0]] = (amount*10000, lo, hi)
        return result

    def _plate(self, day, plate):
        host = _HQ if day == datetime.now(TZ).date().isoformat() else _HIS
        packet = self.source._post(host, dict(c='ZhiShuRanking', a='ZhiShuStockList_W8',
            PlateID=plate, Date=day, RStart='0925', REnd='1500', Index=0, st=6000,
            Type=6, Order=1, TSZB=0, old=1, IsZZ=0, IsKZZType=0, TSZB_Type=0,
            filterType=0, apiv='w42', VerSion='5.21.0.2'))
        source_date(packet.get('Day'), day)
        # W8 column 38 is ordinary circulating value; 37 is total and 10 is actual free float.
        return {code_value(r[0]): number(r[38]) for r in packet['list']
                if len(r) > 38 and r[38] not in (None, '', '-', '—') and number(r[38]) > 0}

    def close(self, day, boards, today):
        direct = micro_close(boards, today)
        if direct:
            return direct
        bounds = {c: (max(0, (r[3] or 0)*.98), inf) for c, r in today.items()
                  if c.startswith(PREFIXES) and not risk_warning(r[0])}
        plates = {b['name']: b['code'] for b in boards}
        tried = set()
        def bar_bound(code):
            from .sources.base import SourceError
            try:
                year = day[:4]
                bar = self.bars(code, year).get(day)
                if bar and abs(bar[0]-today[code][2]) <= max(200, today[code][2]*.001):
                    return code, bar[1:]
            except (requests.RequestException, KeyError, ValueError, TypeError, SourceError):
                pass
            return code, None
        def apply_series(codes):
            tried.update(codes)
            for c, interval in self.workers.map(bar_bound, sorted(codes)):
                if interval:
                    self.series_keys.add((c, day[:4]))
                    bounds[c] = interval
        apply_series({c for c in bounds if (c, day[:4]) in self.series_keys})
        while True:
            chosen, unclear = basket(bounds)
            if chosen:
                return micro_close([], today, bounds)
            if not unclear:
                return None
            candidates = {c for c in unclear-tried if c.startswith(('60','68','00','30'))}
            # Historical membership is a lookup hint only. Values always come from the requested day.
            counts = Counter(n for c in unclear for n in self.plate_hints[c].union(today[c][4]) if n in plates)
            if '北交所' in plates:
                counts['北交所'] += sum(c.startswith(('92','43','83','87','88')) for c in unclear)
            if candidates and (len(candidates) <= 350 or not counts):
                apply_series(candidates)
                continue
            if not plates:
                return None
            # Interval quotes expose only a few theme names. Untagged stocks may belong
            # to other boards on the same day, including when ranking depends on a single stock.
            name = counts.most_common(1)[0][0] if counts else next(iter(plates))
            for c, cap in self._plate(day, plates.pop(name)).items():
                self.plate_hints[c].add(name)
                if c in bounds:
                    bounds[c] = (cap, cap)
