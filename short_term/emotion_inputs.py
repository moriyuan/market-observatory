"""Dated market-wide inputs for the official close score."""
import argparse
import json
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import lru_cache
from math import prod
from pathlib import Path
from statistics import mean, median

from .sources.base import SourceError
from .review_store import ReviewStore, packed
from .limit_turnover import member_lists
from .sources.kaipanla import _HIS, code_value, number, source_date
from .ten_day_source import PreviewSource
from .wind_source import WindSource
from .micro_close import MicroHistory, index_close, risk_warning, verified_micro



def six_months_before(day):
    from calendar import monthrange
    d = date.fromisoformat(day)
    year, month = divmod(d.year * 12 + d.month - 1 - 6, 12)
    return date(year, month + 1, min(d.day, monthrange(year, month + 1)[1])).isoformat()


def closing_pool(fact, archived):
    expected = fact.get('limit_up')
    if archived is not None and len(archived) == expected:
        return archived
    stocks = {r['code'] for r in fact.get('stocks', [])}
    return stocks if fact.get('complete') and len(stocks) == expected else None


def ladder_pool(fact, pool, preceding):
    if pool is None:
        return None
    heights = {r['code']: r.get('boards') for r in fact.get('stocks', [])}
    result = set()
    for code in pool:
        level = heights.get(code)
        if level is None and preceding is None:
            return None
        if (level is not None and level >= 2) or (level is None and code in preceding):
            result.add(code)
    return result


class CloseHistory:
    def __init__(self, source):
        self.source = source
        self.book = lru_cache(maxsize=32)(self._book)
        self.wind_close = lru_cache(maxsize=24)(self._wind_close)
        self.one_price_days = lru_cache(maxsize=4096)(self._one_price_days)
        self.workers = ThreadPoolExecutor(max_workers=4)
        self.micro_history = MicroHistory(source, self.workers)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.workers.shutdown()
        self.book.cache_clear()
        self.one_price_days.cache_clear()
        self.wind_close.cache_clear()
        self.micro_history.bars.cache_clear()

    def _book(self, start, end):
        packet = self.source._post(_HIS, dict(c='StockLineData', a='GetInterviewsByDateStock',
            DStart=start, DEnd=end, Index=0, st=6000, Type=2, Order=1, apiv='w41', VerSion='5.20.0.8'))
        for key, day in [('Day', end), ('Date', end), ('DStart', start), ('DEnd', end)]:
            if key in packet:
                source_date(packet[key], day)
        raw = packet['List']
        if not 4600 < len(raw) < 6000 or int(packet.get('Count', len(raw))) != len(raw):
            raise ValueError('全市场区间行情数量未核齐')
        rows = {}
        for r in raw:
            code, name = code_value(r[0]), str(r[1] or '').strip()
            if code in rows or not name:
                raise ValueError('区间行情证券重复或缺名称')
            value = None if r[3] in ('', '-', '—', None) else number(r[3])
            amount = number(r[8])
            if amount < 0 or amount != int(amount):
                raise ValueError('区间成交额无效')
            # W41 column 9 is actual free float, a lower bound, never the ordinary float rank.
            cap = number(r[9]) if r[9] not in (None, '', '-', '—') else None
            rows[code] = (name, value if value is not None and value > -100 else None, int(amount), cap,
                          str(r[10] or '').split('、'))
        return rows

    @staticmethod
    def _wind_close(day):
        with closing(WindSource()) as source:
            packet = source.wind(day, historical=True)
        if packet.get('day') != day or not packet.get('verified') or not packet.get('complete'):
            raise ValueError(f'{day} 风向标收盘成分未核验')
        return {r['code']:r['change'] for r in packet['rows']}

    def daily(self, day, fact, quotes):
        rows = self.book(day, day)
        refs = fact.get('leaders_wind') or fact.get('leaders_popular_core') or {}
        if len(refs) < 3:
            refs = {c:q['change'] for c,q in quotes.get('rows',{}).items() if q.get('change') is not None}
        if len(refs) < 3:
            refs = self.wind_close(day)
        pairs = [(rows[c][1], v) for c, v in refs.items() if c in rows and rows[c][1] is not None]
        if len(pairs) < 3 or any(abs(a-b) > .101 for a,b in pairs):
            raise ValueError(f'{day} 收盘行情日期未核验')
        return rows

    def _one_price_days(self, code):
        packet = self.source._post(_HIS, dict(c='StockLineData', a='GetKLineDay_W14',
            StockID=code, Type='d', Index=0, st=260, Is_FS=1))
        if packet.get('StockID') != code or not packet.get('x') or len(packet['x']) != len(packet['y']):
            raise ValueError('日线证券或日期不完整')
        days = {}
        for d, prices in zip(packet['x'], packet['y']):
            key = date.fromisoformat(str(d)).isoformat()
            o,c,h,l = map(number, prices[:4])
            if key in days or not 0 < l <= min(o,c) <= max(o,c) <= h:
                raise ValueError('日线价格或日期异常')
            days[key] = h == l
        return days


# The calibration ranks Shanghai/Shenzhen shares by consecutive daily returns.
RANK_METHOD = 'hs_daily_compound_v2'
ELASTIC_METHOD = 'eligible_daily_compound_v1'


def eligible_name(name):
    return not risk_warning(name) and '退' not in name and not name.upper().startswith(('N','C'))


def high_pool(chain, daily, today, wind, one_price_days):
    from .emotion_v2 import VERSION
    if len(chain) != 20 or not wind:
        raise ValueError('需要前 20 个交易日和昨日风向标')
    groups = []
    books = [daily(day) for day in reversed(chain)]
    for length in (10, 20):
        window = books[-length:]
        common = set.intersection(*(set(book) for book in window))
        ranks = []
        for code in common:
            if not code.startswith(('00','30','60','68')):
                continue
            rows = [book[code] for book in window]
            if all(r[1] is not None and eligible_name(r[0]) for r in rows):
                ranks.append((prod(1 + r[1]/100 for r in rows), code))
        if len(ranks) < 20:
            raise ValueError(f'{length} 日有效候选不足 20 只')
        groups.append([code for _, code in sorted(ranks, reverse=True)[:20]])
    yesterday = books[-1]
    def seasoned(code):
        # Historical tape can carry today's name after the N/C prefix has gone.
        # An older quote also distinguishes a previously suspended stock from a new issue.
        if any(code in book for book in books[:-5]):
            return True
        bars = one_price_days(code)
        if chain[0] not in bars:
            raise ValueError(f'{code} 昨日风向标上市日期未核齐')
        return min(bars) <= chain[5]

    codes = sorted(c for c in set(wind).union(*groups)
                   if c in yesterday and eligible_name(yesterday[c][0]) and seasoned(c))
    changes = {c:today[c][1] for c in codes if c in today and today[c][2]>0
               and today[c][1] is not None and eligible_name(today[c][0])}
    n = len(changes)
    return dict(cohort_version=VERSION, rank_method=RANK_METHOD, previous=chain[0], starts=[chain[9],chain[19]], wind=sorted(wind),
                top10=groups[0], top20=groups[1], codes=codes, changes=changes, n=n,
                median=median(changes.values()) if n else None,
                down5=sum(v<=-5 for v in changes.values()), up5=sum(v>=5 for v in changes.values()))


def elastic_members(book, seasoned):
    current = {c:r[1] for c,r in book.items() if c.startswith(('30','688','689'))
               and r[2]>0 and eligible_name(r[0])
               and seasoned(c)}
    if not current or None in current.values():
        raise ValueError('20cm 收盘行情未齐')
    return current


def elastic_metrics(members):
    today, prior = members(0), members(1)
    sample = [today[c] for c,v in prior.items() if v>=10 and c in today]
    window = [members(offset) for offset in reversed(range(5))]
    common = set.intersection(*(set(book) for book in window))
    if not common:
        raise ValueError('20cm 五日区间行情未齐')
    moves = [round(100 * (prod(1 + book[c]/100 for book in window) - 1), 10) for c in common]
    running = {c for c,v in today.items() if v>=19.5}
    up, height, consecutive = len(running), 0, 0
    while running:
        height += 1
        earlier = members(height)
        running = {c for c in running if c in earlier and earlier[c]>=19.5}
        if height==1:
            consecutive = len(running)
    return dict(total=len(today), limit_up=up, height=height, consecutive=consecutive,
                up50_5d=sum(v>=50 for v in moves), max_5d=max(moves),
                down10=sum(v<=-10 for v in today.values()), n=len(sample),
                yesterday=mean(sample) if sample else None)


def archive_elastic(store, history, day):
    dates = [day]
    with store.connect() as db:
        def session(offset):
            while len(dates)<=offset:
                prev, _ = store.neighbors(db, dates[-1])
                if not prev:
                    raise ValueError('20cm 交易日历不足')
                dates.append(prev)
            return dates[offset]

        @lru_cache(maxsize=None)
        def daily(offset):
            target = session(offset)
            return history.daily(target, store.get(db,'facts',target,{}), store.get(db,'universe',target,{}))

        @lru_cache(maxsize=None)
        def members(offset):
            cutoff = session(offset+5)
            previous = daily(offset+5)
            def seasoned(code):
                if code in previous:
                    return True
                # Dated names can reflect a later rename. A pre-window bar distinguishes a
                # resumed stock from a new listing even when the old snapshot omits N/C.
                bars = history.one_price_days(code)
                if not bars or session(offset) not in bars:
                    raise ValueError(f'{code} 上市初期行情未核齐')
                return min(bars)<=cutoff
            return elastic_members(daily(offset), seasoned)

        metrics = elastic_metrics(members)
        body = dict(day=day, previous=session(1), five_day_start=session(4), strength_v2=metrics,
                    elastic_method=ELASTIC_METHOD,
                    hs_yuan=sum(r[2] for c,r in daily(0).items() if c.startswith(('00','30','60','68'))))
        db.execute('UPDATE turnover_closes SET hs_yuan=? WHERE day=? AND hs_yuan IS NULL',
                   (body['hs_yuan'],day))
        # Replace just the new observation; keep independent micro-cap and one-price archives.
        db.execute("""INSERT INTO elastic_20cm_closes VALUES(?,?) ON CONFLICT(day) DO UPDATE SET
            body=json_set(body,'$.previous',json_extract(excluded.body,'$.previous'),
                               '$.elastic_method',json_extract(excluded.body,'$.elastic_method'),
                               '$.strength_v2',json_extract(excluded.body,'$.strength_v2'),
                               '$.five_day_start',json_extract(excluded.body,'$.five_day_start'),
                               '$.hs_yuan',json_extract(excluded.body,'$.hs_yuan'))""",(day,packed(body)))


def capacity_turnover(yesterday, today, codes=None):
    ranked = sorted((c for c,r in yesterday.items() if c.startswith(('00','30','60','68')) and r[2]>0),
                    key=lambda c:(-yesterday[c][2],c))[:20]
    if len(ranked)!=20 or codes and set(codes)!=set(ranked):
        return None
    if any(c not in today or today[c][2]<=0 or today[c][1] is None for c in ranked):
        return None
    return dict(codes=ranked, today_yuan=sum(today[c][2] for c in ranked),
                amount_cohort_change=round(mean(today[c][1] for c in ranked),12))


def collect(store, history, day, *, force=False, cohort_only=False):
    with store.connect() as db:
        chain = []
        previous = day
        for _ in range(20):
            previous, _ = store.neighbors(db, previous)
            if not previous:
                raise ValueError('前 20 个交易日历未齐')
            chain.append(previous)
        fact = store.get(db,'facts',day,{})
        saved = db.execute('SELECT body FROM elastic_20cm_closes WHERE day=?',(day,)).fetchone()
        e = json.loads(saved[0]) if saved else {}
        capacity_row = db.execute('SELECT body FROM capacity_closes WHERE day=?',(day,)).fetchone()
        cap = json.loads(capacity_row[0]) if capacity_row else {}
        need_amount = capacity_row and (force or cap.get('today_yuan') is None)
        from .emotion_v2 import VERSION
        saved_high = db.execute('SELECT body FROM top_gainers_closes WHERE day=?',(day,)).fetchone()
        ranks = json.loads(saved_high[0]) if saved_high and not force else {}
        wind = store.get(db,'facts',chain[0],{}).get('leaders_wind')
        has_high = (ranks.get('cohort_version') == VERSION and ranks.get('rank_method') == RANK_METHOD
                    and ranks.get('previous') == chain[0]
                    and bool(ranks.get('wind')) and (not wind or ranks['wind'] == sorted(wind)))

    def daily(target):
        with store.connect() as conn:
            facts = store.get(conn, 'facts', target, {})
            quotes = store.get(conn, 'universe', target, {})
        return history.daily(target, facts, quotes)

    def archive_high():
        if has_high:
            return
        frozen_wind = wind or history.wind_close(chain[0])
        high = high_pool(chain, daily, daily(day), frozen_wind, history.one_price_days)
        with store.connect() as db:
            db.execute('INSERT OR REPLACE INTO top_gainers_closes VALUES(?,?)',(day,packed(high)))

    if cohort_only:
        archive_high()
        return
    errors = []
    for name, run in [('抱团', archive_high),
                      ('弹性与成交', lambda: collect_style_closes(store,history,day,chain[0],fact,e,cap,need_amount,daily,force))]:
        try:
            run()
        except (OSError,ValueError,KeyError,TypeError,SourceError) as exc:
            errors.append(f'{name} {exc}')
    if errors:
        raise ValueError('，'.join(errors))


def collect_style_closes(store,history,day,prev,fact,e,cap,need_amount,daily,force):
    saved_micro = e.get('micro') or {}
    direct = saved_micro if saved_micro.get('code') == '803010' else None
    if force or not direct:
        direct = index_close(history.source, day) or direct
    if direct and direct != saved_micro:
        with store.connect() as db:
            db.execute("""INSERT INTO elastic_20cm_closes VALUES(?,?) ON CONFLICT(day) DO UPDATE SET
                body=json_set(body,'$.micro',json_extract(excluded.body,'$.micro'))""",
                (day, packed(dict(day=day, micro=direct))))
    if force or e.get('elastic_method') != ELASTIC_METHOD or not e.get('strength_v2') or 'hs_yuan' not in e:
        archive_elastic(store, history, day)
    if need_amount:
        metrics = capacity_turnover(daily(prev),daily(day),cap.get('codes'))
        if metrics:
            with store.connect() as db:
                db.execute('UPDATE capacity_closes SET body=json_patch(body,?) WHERE day=?',
                           (packed(metrics),day))
    if not direct and (force or not verified_micro(saved_micro)):
        micro = history.micro_history.close(day, fact.get('strength', []), daily(day))
        if micro is not None:
            with store.connect() as db:
                db.execute("UPDATE elastic_20cm_closes SET body=json_set(body,'$.micro',json(?)) WHERE day=?",
                           (packed(micro),day))
    if not force and e.get('one_word') is not None:
        return
    archive_one_word(store,history,day,fact)


def archive_one_word(store,history,day,fact):
    # A verified closing limit-up and identical daily high/low establishes a one-price limit.
    stocks = closing_pool(fact, member_lists(store.path.parent,day,day).get(day))
    if stocks is None:
        return
    flags = [book.get(day) for book in history.workers.map(history.one_price_days, sorted(stocks))]
    if None not in flags:
        with store.connect() as db:
            db.execute("UPDATE elastic_20cm_closes SET body=json_set(body,'$.one_word',?) WHERE day=?",
                       (sum(flags), day))


def backfill(root, start=None, end=None, force=False, elastic_only=False, cohort_only=False):
    store = ReviewStore(root)
    with store.connect() as db:
        end = end or db.execute('SELECT MAX(day) FROM facts').fetchone()[0]
        if not end:
            return []
        if not start:
            first = six_months_before(end)
            start = db.execute('''SELECT min(day) FROM
                (SELECT day FROM sessions WHERE day < ? ORDER BY day DESC LIMIT 20)''',(first,)).fetchone()[0] or first
        days = [d for d, in db.execute('SELECT day FROM facts WHERE day BETWEEN ? AND ? ORDER BY day',(start,end))]
        if elastic_only and not force:
            saved = {d for d, in db.execute("SELECT day FROM elastic_20cm_closes WHERE json_extract(body,'$.elastic_method')=? AND json_type(body,'$.strength_v2')='object'",(ELASTIC_METHOD,))}
            days = [d for d in days if d not in saved]
    errors = []
    with closing(PreviewSource()) as source, CloseHistory(source) as history:
        for i,day in enumerate(days,1):
            try:
                if elastic_only:
                    archive_elastic(store,history,day)
                else:
                    collect(store,history,day,force=force,cohort_only=cohort_only)
            except Exception as exc:
                errors.append((day,str(exc)))
                print(day,exc,flush=True)
            if i%10==0:
                print(f'{i}/{len(days)}',flush=True)
    from .official_scores import compute_scores
    compute_scores(store, refresh=days)
    return errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('--start')
    parser.add_argument('--end')
    parser.add_argument('--force',action='store_true')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--elastic-only',action='store_true')
    mode.add_argument('--cohort-only',action='store_true')
    args = parser.parse_args()
    raise SystemExit(bool(backfill(args.root,args.start,args.end,args.force,args.elastic_only,args.cohort_only)))
