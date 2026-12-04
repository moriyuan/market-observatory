"""Build stable event cards and reproducible evidence from time-bounded inputs."""
from .index_compare import INDICES
from .pulse_rules import abnormality, leaders, movement, session, waves, window


def reconcile(events, histories, symbol, p, clock, replay=False):
    if not p:
        return
    t=clock.hour*60+clock.minute
    day=clock.date().isoformat()
    matched=set()
    for signal in waves(p,symbol):
        start=signal['start']
        def nearby(e):
            old=e['signals'].get(symbol)
            return session(start)==session(e['start']) and (
                abs((old or e)['start']-start)<=3 or
                old is not None and abs(old['confirmed']-signal['confirmed'])<=2)
        candidates=[e for e in events if e["id"] not in matched and nearby(e)]
        if candidates:
            event=min(candidates,key=lambda e:(symbol not in e['signals'],abs(start-e['start'])))
        else:
            event=dict(id=f"{day}-{symbol}-{start}",day=day,start=start,
                       at=clock.isoformat(timespec="seconds"),replay=replay or t-signal['confirmed']>1,
                       signals={},boards={},stocks={},catalog={},rounds=0)
            events.append(event)
        matched.add(event["id"])
        original=event['signals'].get(symbol)
        first=original['original'] if original else dict(signal)
        low,high=window(start)
        end=min(high,max(p),t)
        observed=[i for i in range(start,end+1) if i in p]
        if not observed:continue
        peak=max(p[i] for i in observed)-p[start-1]
        current=p[observed[-1]]-p[start-1]
        signal.update(name=INDICES[symbol],original=first,revised=first!=signal,
            through=observed[-1],move=round(current,3),peak=round(peak,3),
            state='回吐过半' if current<peak*.5 else '待持续' if observed[-1]==start else '持续',
            percentile=abnormality(histories,signal['confirmed'],signal['confirmed']-start+1,signal['first']),
            points=[(i,p[i]) for i in range(low,high+1) if i in p])
        event['signals'][symbol]=signal
        event['start']=min(s['start'] for s in event['signals'].values())
    for e in events:
        old=e['signals'].get(symbol)
        if old and e['id'] not in matched and old['confirmed']<=max(p):
            old.update(revised=True,state='新行情未复现')


def crop(p, left, end):
    return [(i,v) for i,v in p if left<=i<=end]


def sample_minute(rows,start,end):
    # A single faster quote should not erase a cohort's earlier valid comparison.
    through=[]
    for row in rows:
        p=dict(row['points'])
        t=start-1
        while t<=end and t in p:
            t+=1
        if t>start:through.append(t-1)
    through.sort(reverse=True)
    if not through:return -1
    ready=[m for m in through if m>start] or through
    return ready[min(2,len(ready)-1)]


def focus_boards(boards, start):
    """Choose representatives from the same window without changing the full list."""
    ranked = sorted((b for b in boards if b["group"] in ("early", "near", "late")
                     and b.get("common") is not None),
                    key=lambda b: (-b["common"], b["time"], b["code"]))
    def rising_at_start(b):
        p = dict(b["points"])
        return start in p and start-1 in p and p[start] > p[start-1]

    # min keeps strength order for boards that started in the same minute.
    first = min((b for b in ranked if b["group"] == "early" and rising_at_start(b)),
                key=lambda b: b["time"], default=None)
    follower = next((b for b in ranked if b["group"] == "late" and b["common"] > 0), None)
    chosen = {}
    if first:
        chosen[first["code"]] = "early"
    if follower:
        chosen[follower["code"]] = "late"
    for b in ranked:
        if len(chosen) == 5:
            break
        chosen.setdefault(b["code"], "rank")
    return chosen


def assess(event, symbol):
    sig=event['signals'][symbol]
    start=sig['start']
    left,right=window(start)
    through=sig['through']
    boards=[]
    seen=set()
    groups={}
    index=dict(sig["points"])
    timed=all(i in index for i in range(max(start-3,session(start)[0]),sig['confirmed']+1))
    for code,c in event['catalog'].items():
        b=event['boards'].get(code,{})
        p=dict(b.get('points',[]))
        reason="本波未核验" if event.get("finals",0)>=3 else "待补分时"
        leg=movement(p,start,through) if p else dict(group="pending",reason=b.get('error',reason))
        row=dict(code=code,name=c['name'],rank=c['rank'],**leg)
        if not timed or sig['state']=='新行情未复现':
            row.update(group='pending',reason='指数起点待复核')
        if p and max(p)<sig['confirmed']:
            row.update(group='pending',reason='尚无确认分钟')
        row["samples"]=len(b.get('samples',[]))
        row["matched"]=b.get('matched',0)
        row['points']=crop(p.items(),left,through)
        if row["group"] in ("early","near","late"):
            end=row["through"]
            rows=[event['stocks'][s] for s in b.get('samples',[]) if s in event['stocks']]
            # Use the latest shared sample minute, not a stale stock beside a new sector move.
            stock_end=sample_minute(rows,row['time'],end)
            if stock_end>=row['time'] and stock_end in p:
                row['stock_end']=stock_end
                row.update(leaders(rows,p,row['time'],stock_end))
                for r in row["rows"]:
                    item=event['stocks'][r['code']]
                    r['points']=crop(item['points'],left,stock_end)
                    r['left_pool']=event.get('left_pool',{}).get(r['code'])
                    groups.setdefault(r['code'],[]).append(row['name'])
                seen.update(r['code'] for r in rows if all(i in dict(r['points']) for i in range(row['time']-1,stock_end+1)))
            # Fixed common baseline for strength comparison, independent of each onset.
            if start-1 in p and through in p:
                row["common"]=round(p[through]-p[start-1],3)
            elif start-1 in p:
                row["partial"]=round(p[end]-p[start-1],3)
            b.setdefault('first',{}).setdefault(symbol,[row["time"],row["group"]])
        first=b.get("first",{}).get(symbol)
        if first and first!=[row.get("time"),row["group"]]:row['original']=first
        boards.append(row)
    for row in boards:
        for r in row.get("rows",[]):
            r['shared']=[n for n in groups[r['code']] if n!=row['name']]
    boards.sort(key=lambda b:(b.get('time',9999),'common' not in b,
                              not b.get('rows'),-b.get('common',0),b['rank']))
    focus=focus_boards(boards,start)
    for row in boards:
        if row['code'] in focus:row['focus']=focus[row['code']]
    top=next((r for r in boards if r.get('focus')=='early'),None)
    near=[r for r in boards if r.get('focus') and r['group']=='near']
    late=next((r for r in boards if r.get('focus')=='late'),None)
    return dict(boards=boards,checked=sum(r["group"]!="pending" for r in boards),unique=len(seen),
                early=top['name'] if top else None,
                late=late['name'] if late else None,
                near=max(near,key=lambda r:r['common'])['name'] if near else None,
                pioneer=(top['rows'][0]['name'] if top and top.get('rows') and top['rows'][0]['followers'] else None))


def publish(e):
    result={k:e[k] for k in ('id','day','at','start','replay','rounds')}
    result.update(scan=e.get('scan',{}),directory=e.get("directory",0),
                  closed=e.get('closed',False),evidence_at=e.get('evidence_at'),signals={})
    for sym,signal in e['signals'].items():
        result['signals'][sym]={**signal,**assess(e,sym)}
    return result


def summary(result):
    return dict(result, signals={s:{k:v for k,v in d.items() if k not in ('boards','points')}
                                for s,d in result['signals'].items()})
