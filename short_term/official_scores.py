"""Materialize the official close scores and their 16-point comparison from dated observations."""
import argparse
import json
from pathlib import Path
from statistics import mean

from . import emotion_v2, limit_turnover, non_st_limits, theme_strength
from .review_points import KEYS, MAX_SCORE, RULES, VERSION, points
from .review_store import ReviewStore, packed
from .sources.kaipanla import _HIS, code_value, number, source_date


def yesterday(prev, quotes, tier, minimum):
    if not prev.get("complete"):
        return None
    changes = [quotes[s["code"]]["change"] for s in prev.get("stocks", [])
               if (s.get("boards") or 0) >= tier and quotes.get(s["code"], {}).get("change") is not None]
    return round(sum(changes)/len(changes), 2) if len(changes) >= minimum else None


def close_quotes(source, day, wind):
    p = source._post(_HIS, dict(c="StockLineData", a="GetInterviewsByDateStock",
        DStart=day, DEnd=day, Index=0, st=6000, Type=2, Order=1, apiv="w41", VerSion="5.20.0.8"))
    for k in ("Day","Date","DStart","DEnd"):
        if k in p:
            source_date(p[k],day)
    quotes = {code_value(r[0]):(number(r[8]),number(r[3])) for r in p["List"]}
    refs = [(quotes[c][1],v) for c,v in wind.items() if c in quotes]
    if not 4600 < len(quotes) == len(p["List"]) < 6000 or len(refs)<3 or any(abs(a-b)>.101 for a,b in refs):
        raise ValueError("单日行情日期或覆盖未核齐")
    return quotes


def save_market_turnover(store, day, quotes):
    amounts = [amount for code, (amount, _) in quotes.items()
               if code.startswith(("60", "68", "00", "30", "92", "43", "83", "87", "88"))]
    if len(amounts) < 10 or any(amount < 0 or int(amount) != amount for amount in amounts):
        raise ValueError("A 股成交额未核齐")
    highest = sorted(map(int, amounts), reverse=True)
    if highest[9] <= 0:
        raise ValueError("当日成交额前十不足十只")
    hs_yuan = sum(int(amount) for code,(amount,_) in quotes.items() if code.startswith(("60","68","00","30")))
    with store.connect() as db:
        db.execute("""INSERT INTO turnover_closes(day,market_yuan,top10_yuan,stock_count,hs_yuan)
            VALUES(?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET
            market_yuan=excluded.market_yuan,top10_yuan=excluded.top10_yuan,stock_count=excluded.stock_count,hs_yuan=excluded.hs_yuan""",
            (day, sum(highest), sum(highest[:10]), len(highest), hs_yuan))


def score_basis(previous, prior_boards, current_codes, quotes, total, natural):
    """Use provider-marked board heights and keep both RiseFallAnalysis counts."""
    if not (type(total) is int and type(natural) is int and 0 <= natural <= total):
        raise ValueError("涨停数与自然涨停数未核齐")
    boards = prior_boards or {}

    def average(level, minimum):
        changes = [quotes[code][1] for code, height in boards.items()
                   if (height or 0) >= level and code in quotes
                   and quotes[code][0] > 0 and quotes[code][1] is not None]
        return mean(changes) if len(changes) >= minimum else None

    ladder = {code for code, height in boards.items() if (height or 0) >= 2}
    promotion = None
    if len(ladder) >= 3 and current_codes is not None:
        promotion = 100 * len(ladder & current_codes) / len(ladder)
    return dict(previous=previous, y1=average(1, 5), y2=average(2, 3), promotion=promotion,
                limit_up=total, natural_limit_up=natural)


def collect_score_basis(store, source, day, prev, quotes):
    def board_levels(target):
        if not target:
            return None
        packet = source.fetch_resumption(target, allow_partial=True)
        if not packet['complete']:
            return None
        levels = {}
        for theme in packet['themes']:
            for stock in theme['stocks']:
                levels.setdefault(stock['code'], stock['boards'])
        return levels

    rise = source.fetch_rise_fall(day)
    prior = board_levels(prev)
    current = board_levels(day)
    basis = score_basis(prev, prior, set(current) if current is not None else None,
                        quotes() if prior else {}, rise['limit_up'], rise['natural_limit_up'])
    with store.connect() as db:
        saved = db.execute("SELECT body FROM score_basis_closes WHERE day=?", (day,)).fetchone()
        if saved:
            old = json.loads(saved[0])
            if old.get('previous') == prev:
                # A partial roster on retry cannot supersede a previously verified observation.
                if prior is None:
                    basis.update(y1=old.get('y1'), y2=old.get('y2'))
                if prior is None or current is None:
                    basis['promotion'] = old.get('promotion')
        db.execute("""INSERT INTO score_basis_closes VALUES(?,?) ON CONFLICT(day) DO UPDATE SET
                    body=excluded.body WHERE body!=excluded.body""", (day, packed(basis)))


def collect_score_inputs(store, source, day):
    root = store.path.parent
    errors = []
    with store.connect() as db:
        fact = store.get(db, "facts", day, {})
        prev, _ = store.neighbors(db, day)
        prior = store.get(db, "facts", prev, {}) if prev else {}
        cap = db.execute("SELECT 1 FROM capacity_closes WHERE day=?", (day,)).fetchone()
        has_turnover = db.execute("SELECT 1 FROM turnover_closes WHERE day=? AND hs_yuan IS NOT NULL", (day,)).fetchone()
        q = store.get(db,"universe",day,{}).get("rows",{})
    if not fact:
        return []
    quote_cache = {}
    def today():
        if day not in quote_cache:
            quote_cache[day] = close_quotes(source,day,fact.get("leaders_wind") or {})
        return quote_cache[day]
    def capacity():
        if cap:
            return
        a = close_quotes(source,prev,prior.get("leaders_wind") or {}) if prev else {}
        b = today()
        names = sorted((c for c in a if c.startswith(("00","30","60","68")) and a[c][0]>0),
                       key=lambda c:(-a[c][0],c))[:20]
        if len(names)!=20 or any(c not in b or b[c][0]<=0 or b[c][1]<=-100 for c in names):
            raise ValueError("昨日成交前二十或今日报价未核齐")
        changes = [b[c][1] for c in names]
        item = dict(n=20, avg=mean(changes), pos=sum(v>0 for v in changes),
                    neg=sum(v<0 for v in changes), codes=names, previous=prev,
                    today_yuan=sum(b[c][0] for c in names),amount_cohort_change=round(mean(changes),12))
        with store.connect() as db:
            db.execute("INSERT OR REPLACE INTO capacity_closes VALUES(?,?)",(day,packed(item)))
    def prior_returns():
        if not prev:
            return
        from .emotion_inputs import closing_pool
        members = limit_turnover.member_lists(root,prev,prev).get(prev)
        codes = closing_pool(prior,members)
        listed = {r['code']:r.get('name') for r in prior.get('stocks',[])}
        if codes is None and prior.get('complete') and prior.get('limit_up') is None:
            codes = listed
        missing = [c for c in codes or () if q.get(c,{}).get('change') is None]
        if not missing:
            return
        b = today()
        with store.connect() as db:
            u = store.get(db,"universe",day,{})
            rows = u.setdefault("rows",{})
            for c in missing:
                if c in b and b[c][0]>0 and rows.get(c,{}).get("change") is None:
                    rows.setdefault(c,dict(code=c,name=listed.get(c)))["change"] = b[c][1]
            store.put(db,"universe",day,u)
    def market_turnover():
        if not has_turnover:
            save_market_turnover(store, day, today())
    def amount():
        if day not in limit_turnover.totals(root):
            limit_turnover.save(root,day,*limit_turnover.collect(source,day,fact))
    for title, run in (("评分样本",lambda: collect_score_basis(store,source,day,prev,today)),("容量",capacity),("昨日强势股",prior_returns),("成交额",amount),
                       ("市场成交额",market_turnover),
                       ("非ST",lambda: non_st_limits.backfill(root,day,day)),
                       ("题材",lambda: theme_strength.backfill(root,day,day))):
        try:
            run()
        except Exception as exc:
            errors.append(f"{day} {title}: {exc}")
    return errors


def publish_scores(store, db, start, amounts, limits, themes):
    from .review_store import ReviewStore

    root = store.path.parent
    warm, end = db.execute('SELECT min(day),max(day) FROM facts').fetchone()
    def bodies(table):
        return {d:json.loads(b) for d,b in db.execute(f'SELECT day,body FROM {table} WHERE day BETWEEN ? AND ?',(warm,end))}
    caps, highs, elastics = (bodies(t) for t in ('capacity_closes','top_gainers_closes','elastic_20cm_closes'))
    markets = {day:(total,hs) for day,total,hs in db.execute('SELECT day,market_yuan,hs_yuan FROM turnover_closes')}
    edges = dict(db.execute('SELECT following,day FROM session_edges WHERE following BETWEEN ? AND ?',(warm,end)))
    dates = [d for d, in db.execute('SELECT day FROM sessions WHERE day BETWEEN ? AND ? ORDER BY day',(warm,end))]
    basis_rows = bodies('score_basis_closes')
    history, streaks = {}, {}
    prior = {}
    prior_day = None
    for day in dates:
        f = ReviewStore.get(db,'facts',day,{})
        prev = edges.get(day)
        before = prior if prior_day==prev else {}
        basis = basis_rows.get(day,{})
        prior_basis = basis if basis.get('previous')==prev else {}
        e = elastics.get(day,{})
        total_yuan, hs_yuan = markets.get(day, (None,None))
        d = dict(limits.get(day,{}),up=f.get('up'),down=f.get('down'),seal_lu=f.get('limit_up'),
                 broken=f.get('broken'),wind_members=f.get('leaders_wind'),dd=f.get('kpl_drawdown'),
                 height=f.get('highest'),amount=amounts.get(day),cap=caps.get(day),theme=themes.get(day),
                 y1=prior_basis.get('y1'),y2=prior_basis.get('y2'),promotion=prior_basis.get('promotion'),
                 limit_gap=basis['limit_up']-basis['natural_limit_up'] if basis else None,
                 gainers=highs.get(day) if highs.get(day,{}).get('previous')==prev and
                 (not before.get('leaders_wind') or highs.get(day,{}).get('wind')==sorted(before['leaders_wind'])) else None,
                 elastic=e,market=hs_yuan,market_yuan=total_yuan,
                 capacity_amount=caps.get(day,{}).get('today_yuan'))
        prev5, cursor = [], prev
        while cursor in history and len(prev5)<5:
            prev5.append(history[cursor])
            cursor = edges.get(cursor)
        items = emotion_v2.points(d,prev5)
        previous,minimum = streaks.get(prev,([None,None],[0,0]))
        row = emotion_v2.summarize(items,d,prev5,previous,minimum)
        streaks[day], history[day] = (row['streaks'],row['streak_min']),d
        if f and day >= start:
            subs = {}
            reasons = {}
            for i, side in enumerate(('ice','climax'),1):
                subs[side] = []
                for key, rule, item in zip(emotion_v2.KEYS,emotion_v2.RULES,items):
                    if item[i] is None:
                        reasons[key] = item[0]
                    else:
                        subs[side].append(dict(key=key,name=rule[0],score=item[i],reading=item[0],rule=rule[i]))
            score = dict(row, date=day, source='十一项收盘评分', version=emotion_v2.VERSION,
                         rules_revision=emotion_v2.RULES_REVISION,
                         max_score=emotion_v2.MAX_SCORE, ice=row['totals'][0], climax=row['totals'][1],
                         dimensions=list(zip(emotion_v2.KEYS,[r[0] for r in emotion_v2.RULES])),
                         subs=subs, missing_reasons=reasons)
            store.put(db,'scores',day,score)
        prior, prior_day = f,day


def compute_scores(store, *, refresh=()):
    root = store.path.parent
    amounts,limits,themes = limit_turnover.totals(root),non_st_limits.archive(root),theme_strength.archive(root)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""INSERT OR IGNORE INTO scores_v1 SELECT * FROM scores
                   WHERE json_extract(body,'$.version')=?""",(VERSION,))
        db.execute("""INSERT OR IGNORE INTO scores_21_archive SELECT * FROM scores
                   WHERE json_extract(body,'$.version')='emotion-21-v2'""")
        # Freeze original payloads before replacing them, including published scores.
        db.execute("""INSERT OR IGNORE INTO legacy_scores SELECT * FROM scores
                   WHERE COALESCE(json_extract(body,'$.version'),'') NOT IN (?,?,?)""",(VERSION,emotion_v2.VERSION,'emotion-21-v2'))
        # Imports without underlying facts remain available in the comparison tables.
        db.execute("DELETE FROM scores WHERE day NOT IN (SELECT day FROM facts)")
        if not db.execute("SELECT 1 FROM sync_state WHERE key='capacity_seed_v1'").fetchone():
            seed=root/"six-preview.json"
            if seed.is_file():
                db.executemany("INSERT OR IGNORE INTO capacity_closes VALUES(?,?)",
                    [(r["day"],packed(r["cap"])) for r in json.loads(seed.read_text(encoding="utf8")) if r.get("cap")])
                db.execute("INSERT INTO sync_state VALUES('capacity_seed_v1','1')")
        pending = set(refresh)
        # A corrected external count/turnover also changes the five-day baseline.
        for day in tuple(pending):
            pending.update(d for d, in db.execute(
                "SELECT day FROM sessions WHERE day>? ORDER BY day LIMIT 5",(day,)))
        pending.update(d for d, in db.execute("""SELECT day FROM score_pending UNION
            SELECT f.day FROM facts f LEFT JOIN scores_v1 s USING(day)
            WHERE coalesce(json_extract(s.body,'$.version'),'')!=?""",(VERSION,)))
        for day in sorted(pending):
            f = store.get(db,"facts",day,{})
            if f:
                chain=[]
                cursor=day
                for _ in range(5):
                    cursor,_ = store.neighbors(db,cursor)
                    if not cursor:
                        break
                    chain.append(cursor)
                prev = store.get(db,"facts",chain[0],{}) if chain else {}
                quotes = store.get(db,"universe",day,{}).get("rows",{})
                wind = f.get("leaders_wind") or {}
                cap=db.execute("SELECT body FROM capacity_closes WHERE day=?",(day,)).fetchone()
                d=dict(limits.get(day,{}), seal_lu=f.get("limit_up"), amount=amounts.get(day),
                       up=f.get("up"), down=f.get("down"), broken=f.get("broken"),
                       wind=round(mean(wind.values()),12) if len(wind)>=3 else None,
                       dd=f.get("kpl_drawdown"), height=f.get("highest"),
                       cap=json.loads(cap[0]) if cap else None, theme=themes.get(day),
                       y1=yesterday(prev,quotes,1,5), y2=yesterday(prev,quotes,2,3))
                d["pool_diff"]=(d.get("total_up"),d.get("total_down"))!=(d["seal_lu"],f.get("limit_down"))
                items=points(d,[dict(limits.get(t,{}),amount=amounts.get(t)) for t in chain])
                score=dict(date=day,version=VERSION,max_score=MAX_SCORE,source="十项收盘评分",
                           items=items,subs={},dimensions=list(zip(KEYS,[rule[0] for rule in RULES])))
                for i,key in enumerate(("ice","climax"),1):
                    subs=[dict(key=ident,name=rule[0],score=row[i],reading=row[0],rule=rule[i])
                          for ident,rule,row in zip(KEYS,RULES,items) if row[i] is not None]
                    score["subs"][key]=subs
                    score[key]=sum(x["score"] for x in subs) if subs else None
                store.put(db,"scores_v1",day,score)
            db.execute("DELETE FROM score_pending WHERE day=?",(day,))
        pending.update(d for d, in db.execute("""SELECT f.day FROM facts f LEFT JOIN scores s USING(day)
            WHERE coalesce(json_extract(s.body,'$.version'),'')!=?
               OR json_extract(s.body,'$.rules_revision') IS NOT ?""",
            (emotion_v2.VERSION, emotion_v2.RULES_REVISION)))
        if pending and db.execute('SELECT 1 FROM facts LIMIT 1').fetchone():
            # A historical correction can change streaks and badges beyond the rolling five-day window.
            publish_scores(store,db,min(pending),amounts,limits,themes)


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    args=parser.parse_args()
    store=ReviewStore(args.root)
    with store.connect() as db:
        days=[d for d, in db.execute("SELECT day FROM facts")]
    compute_scores(store,refresh=days)
