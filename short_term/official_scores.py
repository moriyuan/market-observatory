"""Materialize the official ten-dimension close scores from dated observations."""
import argparse
import json
from pathlib import Path
from statistics import mean

from . import limit_turnover, non_st_limits, theme_strength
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
    with store.connect() as db:
        db.execute("""INSERT INTO turnover_closes VALUES(?,?,?,?) ON CONFLICT(day) DO UPDATE SET
            market_yuan=excluded.market_yuan,top10_yuan=excluded.top10_yuan,stock_count=excluded.stock_count""",
            (day, sum(highest), sum(highest[:10]), len(highest)))


def collect_score_inputs(store, source, day):
    root = store.path.parent
    errors = []
    with store.connect() as db:
        fact = store.get(db, "facts", day, {})
        prev, _ = store.neighbors(db, day)
        prior = store.get(db, "facts", prev, {}) if prev else {}
        cap = db.execute("SELECT 1 FROM capacity_closes WHERE day=?", (day,)).fetchone()
        has_turnover = db.execute("SELECT 1 FROM turnover_closes WHERE day=?", (day,)).fetchone()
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
                    neg=sum(v<0 for v in changes), codes=names, previous=prev)
        with store.connect() as db:
            db.execute("INSERT OR REPLACE INTO capacity_closes VALUES(?,?)",(day,packed(item)))
    def prior_returns():
        names = [r for r in prior.get("stocks",[]) if q.get(r["code"],{}).get("change") is None]
        if not names or not prior.get("complete"):
            return
        b = today()
        with store.connect() as db:
            u = store.get(db,"universe",day,{})
            rows = u.setdefault("rows",{})
            for r in names:
                c = r["code"]
                if c in b and b[c][0]>0 and rows.get(c,{}).get("change") is None:
                    rows.setdefault(c,dict(code=c,name=r.get("name")))["change"] = b[c][1]
            store.put(db,"universe",day,u)
    def market_turnover():
        if not has_turnover:
            save_market_turnover(store, day, today())
    def amount():
        if day not in limit_turnover.totals(root):
            limit_turnover.save(root,day,*limit_turnover.collect(source,day,fact))
    for title, run in (("容量",capacity),("昨日强势股",prior_returns),("成交额",amount),
                       ("市场成交额",market_turnover),
                       ("非ST",lambda: non_st_limits.backfill(root,day,day)),
                       ("题材",lambda: theme_strength.backfill(root,day,day))):
        try:
            run()
        except Exception as exc:
            errors.append(f"{day} {title}: {exc}")
    return errors


def compute_scores(store, *, refresh=()):
    root = store.path.parent
    amounts,limits,themes = limit_turnover.totals(root),non_st_limits.archive(root),theme_strength.archive(root)
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        # Freeze original payloads before replacing them, including published scores.
        db.execute("""INSERT OR IGNORE INTO legacy_scores SELECT * FROM scores
                   WHERE COALESCE(json_extract(body,'$.version'),'')!=?""",(VERSION,))
        # A deployment may import scores without the underlying facts. Such dates have
        # no official 16-point score; the import is still available in legacy_scores.
        db.execute("""DELETE FROM scores WHERE day NOT IN (SELECT day FROM facts)
                   AND COALESCE(json_extract(body,'$.version'),'')!=?""",(VERSION,))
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
            SELECT f.day FROM facts f LEFT JOIN scores s USING(day)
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
                store.put(db,"scores",day,score)
            db.execute("DELETE FROM score_pending WHERE day=?",(day,))


if __name__ == "__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    args=parser.parse_args()
    store=ReviewStore(args.root)
    with store.connect() as db:
        days=[d for d, in db.execute("SELECT day FROM facts")]
    compute_scores(store,refresh=days)
