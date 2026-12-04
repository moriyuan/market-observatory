"""Minute-only impulse rules. All moves below are percentage points vs previous close."""
from datetime import datetime
from math import isfinite
from statistics import median

from .clock import TZ

LIMITS = {"sh000001": (.20, .25), "sz399006": (.35, .40)}


def minute(hm):
    h, m = map(int, hm.split(":")[:2])
    if not 0 <= m < 60:
        raise ValueError("invalid minute")
    return h * 60 + m


def session(m):
    if 570 <= m <= 690:
        return (570, 690)
    if 780 <= m <= 896:
        return (780, 896)
    return None


def prices(raw, day, end):
    """Cap provisional labels at the source clock as well as the snapshot clock."""
    if not raw or (raw.get("day") and str(raw["day"]).replace("-", "") != day.replace("-", "")):
        return {}
    stamp = raw.get("source_time")
    if not stamp and raw.get("time"):
        stamp = datetime.fromtimestamp(int(raw["time"]), TZ).isoformat()
    if not stamp or stamp[:10] != day:
        return {}
    end = min(end, minute(stamp[11:16]))
    base = float(raw["preclose_px"])
    if not isfinite(base) or base <= 0:
        return {}
    points = {}
    for row in raw.get("trend", []):
        try:
            m, price = minute(row[0]), float(row[1])
            if m <= end and session(m) and price > 0 and isfinite(price):
                points[m] = round(100 * (price/base-1), 5)
        except (TypeError, IndexError, ValueError, AttributeError):
            continue
    return points


def changes(p, m, n):
    if not session(m) or session(m-n) != session(m):
        return []
    if any(i not in p for i in range(m-n, m+1)):
        return []
    return [round(p[i]-p[i-1], 5) for i in range(m-n+1, m+1)]


def onset(p, m, single, multi):
    """Oldest valid low, at most three completed minutes. Plateau is not a start."""
    for n in (3, 2, 1):
        ds = changes(p, m, n)
        if not ds or ds[0] < .01 or ds[-1] <= 0 or min(p[i] for i in range(m-n+1,m+1)) <= p[m-n]:
            continue
        gain = round(sum(ds),5)
        if gain >= (single if n==1 else multi):
            return m-n+1, gain, n
    return None


def waves(p, symbol):
    events, event, last = [], None, None
    for m in sorted(p):
        if last is not None and (m!=last+1 or session(m)!=session(last)):
            event=None
        last=m
        if event:
            gain=p[m]-p[event["start"]-1]
            if gain > peak:
                peak, top = gain, m
            # Avoid a second alert on a long, unbroken rally.
            if m-top>=5 and (gain<=peak/2 or m-event["start"]>10):
                event=None
            continue
        hit = onset(p,m,*LIMITS[symbol])
        if hit:
            start,gain,n=hit
            event=dict(start=start,confirmed=m,first=round(gain,3),single=n==1)
            events.append(event)
            peak,top=gain,m
    return events


def abnormality(days, m, n, gain):
    values=[]
    for pairs in days:
        p=dict(pairs)
        for t in range(m-10,m+11):
            ds=changes(p,t,n)
            if ds and session(t)==session(m):
                values.append(abs(sum(ds)))
    if len(days)<5 or len(values)<50:
        return None
    return round(100*sum(v<=gain for v in values)/len(values))


def window(start):
    low,high=session(start)
    return max(low,start-10),min(high,start+10)


def screen(frames,start,end,other=None):
    """Rank snapshots nominate candidates only. Never use arrival time as onset."""
    left,right=window(start)
    if other is not None:right=max(right,window(other)[1])
    rows={}
    for t,frame in sorted(frames.items()):
        if not left<=t<=min(end,right):
            continue
        for b in frame:
            row=rows.setdefault(b['code'],dict(name=b['name'],points={}))
            row['rank']=b['rank']
            v=b.get('change')
            if isinstance(v,(int,float)) and isfinite(v):
                row['points'][t]=v
    valid=0
    candidates=[]
    for code,b in rows.items():
        p=b['points']
        has_pair=False
        first=None
        peak=early=late=0
        for t in p:
            for n in (1,3,5):
                if t-n not in p or any(k not in p for k in range(t-n+1,t)):
                    continue
                has_pair=True
                gain=p[t]-p[t-n]
                peak=max(peak,gain)
                if gain>=.12:
                    if first is None:
                        first=t
                    if t<start and start-1 in p:
                        early=max(early,min(gain,p[start-1]-p[t-n]))
                    if t-n>=start+1 and start-1 in p and start+1 in p and p[start+1]-p[start-1]<.15:
                        late=max(late,gain)
        valid+=int(has_pair)
        if first is not None:
            # Favor scarce out-of-sync legs on broad rallies. These times are
            # based on receipt, so they only affect which series to request.
            for ref in {start,other or start}:
                for k in sorted(p):
                    hit=onset(p,k,.18,.15)
                    if not hit:continue
                    onset_time,gain,_=hit
                    if onset_time<ref-1 and (ref-1 not in p or p[ref-1]-p[onset_time-1]<gain*.5):
                        continue
                    if onset_time<ref-1:early+=2
                    if onset_time>ref+1:late+=2
                    break
            candidates.append(dict(code=code,name=b["name"],rank=b["rank"],peak=round(peak,3),
                                   early=early,late=late,first=first))
    # Interleave strong, early, and high-ranked moves so a weakly ranked pioneer isn't lost.
    groups=[sorted(candidates,key=lambda b:-b['peak']),
            sorted((b for b in candidates if b['early']),key=lambda b:-b['early']),
            sorted((b for b in candidates if b['late']),key=lambda b:-b['late']),
            sorted(candidates,key=lambda b:b['rank']),
            sorted(candidates,key=lambda b:(b['first'],-b['peak']))]
    ordered={}
    for i in range(len(candidates)):
        for group in groups:
            if i<len(group):
                b=group[i]
                ordered[b['code']]={k:b[k] for k in ('code','name','peak','rank')}
    return dict(total=len(rows),valid=valid,candidates=list(ordered.values()),
                minutes=sum(left<=t<=min(right,end) for t in frames))


def gate(p,m,floor):
    noise=[abs(p[i]-p[i-1]) for i in range(m-22,m-2)
           if i in p and i-1 in p and session(i-1)==session(m)]
    return max(floor, 2*median(noise)) if noise else floor


def movement(p,start,end,floor=.15):
    """Choose the first sustained leg still relevant to the benchmark turn."""
    left,right=window(start)
    right=min(end,right,max(p,default=-1))
    if right<start:
        return dict(group='pending', reason='分时未到启动分钟')
    first=max(session(start)[0],left-4)
    if first==780 and 780 not in p:  # KPL resumes at 13:01
        first=781
    if any(i not in p for i in range(first,right+1)):
        return dict(group='pending',reason='窗口缺分钟')
    faded=None
    for m in range(first+1,right+1):
        threshold=gate(p,m,floor)
        hit=onset(p,m,threshold,threshold)
        if not hit:
            continue
        t,gain,n=hit
        if n==1 and (m>=right or p[m+1]-p[m-1] < gain*.5):
            continue
        peak=max(p[k] for k in range(t,right+1))-p[t-1]
        move=p[right]-p[t-1]
        result=dict(time=t,move=round(move,3),peak=round(peak,3),through=right,
                    pullback=move<peak*.5)
        if t<start-1:
            pre=max(p[k] for k in range(t,start))-p[t-1]
            if p[start-1]-p[t-1] < pre*.5:
                faded=dict(result,group='faded')
                continue
        if t<=left or (t==first+1 and first>session(start)[0]+1):
            return dict(group='prior',reason='窗口前已走强',through=right)
        return dict(result,group='early' if t<start-1 else 'late' if t>start+1 else 'near')
    return faded or dict(group='quiet',reason='未达持续门槛',through=right)


def leaders(samples,board,start,end):
    """Stock leadership is conditional on the verified sample, never index contribution."""
    rows=[]
    valid=up=0
    for item in samples:
        p=dict(item["points"])
        if not changes(p,end,end-start+1):
            continue
        valid+=1
        up+=int(p[end]>p[start-1])
        code=item['code']
        floor=.36 if code.startswith(('30','68','92')) else .24
        leg=movement(p,start,end,floor)
        if leg['group'] not in ('early','near'):
            continue
        t=leg['time']
        seal=item.get('seal')
        if seal and minute(seal)<t:
            continue
        volume=dict(item['amount'])
        peak_end=min(end,t+2)
        traded=[volume.get(i) for i in range(t,peak_end+1)]
        if not traded or any(x is None or x<=0 for x in traded) or len(traded)<2:
            continue
        past=[volume[i] for i in range(t-5,t) if i in volume]
        ratio=(sum(traded)/len(traded))/(sum(past)/5) if len(past)==5 and sum(past)>0 else None
        excess=(p[end]-p[start-1])-(board[end]-board[start-1])
        followers=sum(1 for other in samples if other['code']!=code
                      and (ds:=changes(dict(other['points']),end,end-t))
                      and sum(ds)>0)
        if not changes(p,end,end-t+1):continue
        move=p[end]-p[t-1]
        peak=max(p[k] for k in range(t,end+1))-p[t-1]
        rows.append(dict(code=code,name=item['name'],time=t,move=round(move,3),peak=round(peak,3),
                         pullback=move<peak*.5,excess=round(excess,3),amount=round(sum(traded)),
                         ratio=round(ratio,2) if ratio is not None else None,followers=followers,
                         seal=seal if seal and t<=minute(seal)<=end else None,roles=[]))
    picked=[]
    if rows:
        def add(r,role):
            r['roles'].append(role)
            if r not in picked:
                picked.append(r)
        earliest=min(rows,key=lambda r:(r['time'],-r['excess']))
        ties=sum(r['time']==earliest['time'] for r in rows)
        add(earliest,'单股样本' if valid==1 else '并列最早' if ties>1 else '最早启动')
        volume=[r for r in rows if (r['ratio'] or 0)>=1.5 and r['excess']>0]
        if volume:
            add(max(volume,key=lambda r:r['amount']),'放量领涨' if valid>1 else '放量')
        sealed=[r for r in rows if r['seal']]
        if sealed:
            add(min(sealed,key=lambda r:r['seal']),'率先封板' if valid>1 else '封板')
        for r in sorted(rows,key=lambda r:(r['time'],-r['excess'])):
            if r not in picked and len(picked)<3:
                add(r,'并列最早' if r['time']==earliest['time'] else '前排')
    return dict(valid=valid,up=up,rows=picked)
