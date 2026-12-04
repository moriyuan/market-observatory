"""One background monitor per dashboard. Consumers read immutable results only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import logging
import sqlite3
import time
import zlib

from . import pulse_sources as sources
from .full_pool_quotes import PriorityTransport
from .index_compare import INDICES
from .pulse_events import assess, crop, publish, reconcile, summary
from .pulse_rules import minute, prices, screen, session, window
from .retention import cutoff_day
from .ten_day_source import PreviewSource
from .terminal import now


def pack(value):
    return zlib.compress(json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode())


class PulseStore:
    def __init__(self,path):
        self.path=path
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS days(day TEXT PRIMARY KEY, indices BLOB, events BLOB)")

    def load(self,day):
        with closing(sqlite3.connect(self.path)) as db:
            row=db.execute("SELECT events,indices FROM days WHERE day=?",(day,)).fetchone()
            old=[json.loads(zlib.decompress(i)) for i, in db.execute("SELECT indices FROM days WHERE day<? ORDER BY day DESC LIMIT 15",(day,))]
        events,indices=[json.loads(zlib.decompress(v)) for v in row] if row else ([],{})
        return events,indices,old

    def save(self,day,indices,events):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO days VALUES (?,?,?)",(day,pack(indices),pack(events)))

    def prune(self,cutoff):
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("DELETE FROM days WHERE day<?",(cutoff,))


def extent(event):
    return max(window(s['start'])[1] for s in event['signals'].values())


def reuse(events, origin, code, kind, value):
    """One full-day response can close gaps in several event windows."""
    for e in events:
        if e['id']!=origin:
            ids=e['catalog'] if kind=='board' else e['stocks']
            if code not in ids:continue
        left,right=e['start']-48,extent(e)
        pairs=value.items() if kind=='board' else value['points']
        pts=crop(pairs,left,right)
        if not pts:continue
        store=e['boards'] if kind=='board' else e['stocks']
        old=store.get(code,{})
        last=max(dict(old.get('points',[])),default=0)
        through=max(dict(pts))
        if through<last or (e['id']!=origin and (through<=last or through<e['start'])):continue
        if kind=='board':
            b=store.setdefault(code,{})
            b.update(points=pts)
            b.pop('error',None)
        else:
            store[code]=dict(value,points=pts,amount=crop(value['amount'],left,right),
                             seal=e.get('seals',{}).get(code))
        e['evidence_at']=now().isoformat(timespec="seconds")


class PulseMonitor:
    BOARD_LIMIT=6
    STOCK_LIMIT=12

    def __init__(self,app,path):
        self.app=app
        self.store=PulseStore(path)
        engine=app.engine
        self.source=PreviewSource(transport=PriorityTransport(engine.source.transport,
                                   lambda:engine.job['state']=='running'))
        self.source.transport.stop=app.stop
        self.worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="pulse-evidence")
        self.jobs={}
        self.day=self.cutoff=self.round=self.batch=None
        self.output={}
        self.status='等待行情'
        self.key=None

    def close(self):
        self.worker.shutdown(wait=True,cancel_futures=True)
        self.source.close()

    def run(self):
        while not self.app.stop.is_set():
            try:
                self.tick(now())
            except Exception as exc:
                self.key=None
                self.status='监测暂缓，保留已核实记录'
                logging.warning("Pulse monitor: %s",type(exc).__name__)
                self.app.stop.wait(10)
            self.app.stop.wait(1.5)

    def reset(self,day):
        for task in self.jobs.values():task.cancel()
        self.jobs.clear()
        self.events,self.points,self.history=self.store.load(day)
        self.frames=sources.restore_frames(self.app.archive.path,day)
        self.rosters=[]
        self.key=self.round=self.batch=None
        self.day=day
        self.status="等待指数"
        self.emit(save=False)

    def emit(self,save=True):
        cards=[publish(e) for e in sorted(self.events,key=lambda e:-e['start'])]
        if save:self.store.save(self.day,self.points,self.events)
        self.output=dict(day=self.day,details={c['id']:c for c in cards},
                         events=[summary(c) for c in cards],revision=time.time_ns()//1000000)

    def public(self,day,key=None,revision=None):
        data=self.output
        if data.get('day')!=day:
            return dict(day=day,events=[],revision=0,status="等待该日行情")
        if revision==data['revision']:
            return dict(day=day,status=self.status,revision=revision)
        return dict(day=day,events=data["events"],revision=data["revision"],status=self.status,
                    detail=data["details"].get(key))

    def collect(self,slot):
        changed=False
        for key,task in list(self.jobs.items()):
            if not task.done():continue
            del self.jobs[key]
            kind,id_,code=key
            if task.exception() is not None:
                if kind=='board':
                    row=self.event(id_)["boards"][code]
                    row['error']='分时获取失败'
                    changed=True
                continue
            value=task.result()
            if kind=='directory':
                self.rosters=[(t,r) for t,r in self.rosters if slot-t<=30]
                self.rosters.append((slot,{b["code"]:b for b in value}))
                continue
            reuse(self.events,id_,code,kind,value)
            changed=True
        return changed

    def event(self,id_):
        return next(e for e in self.events if e['id']==id_)

    def tick(self,clock):
        engine=self.app.engine
        cutoff=cutoff_day(clock)
        if self.cutoff!=cutoff:self.store.prune(cutoff);self.cutoff=cutoff
        with engine.lock:
            view=engine.latest
            verified=engine.verified_day
            busy=engine.job["state"]=="running"
        day=view['date']
        if day<cutoff:
            self.output={}
            return
        if day!=self.day:self.reset(day)
        t=clock.hour*60+clock.minute
        if clock.date().isoformat()!=day or day!=verified or t<570:
            self.status="非交易时段或交易日待核实"
            return
        changed=self.collect(t)
        feed=view.get('sectionStatus',{}).get('boards',{})
        stamp=feed.get('received_at') or ''
        if feed.get('ok') and stamp[:10]==day and session(minute(stamp[11:16])) and view['boards']:
            self.frames[minute(stamp[11:16])]=view['boards']
        active=bool(session(t))
        # Allow a few minutes after each session for delayed final data.
        acquiring=active or 690<t<=693 or 896<t<=902
        packet=self.app.indices.read(day,list(INDICES)) if acquiring or not self.points else None
        indices={s:prices(i.get('raw'),day,t) for s,i in packet['items'].items()} if packet else {}
        last={s:max(p) for s,p in indices.items() if p}
        self.status='监测中' if active else '非连续交易时段'
        if active and (len(last)<2 or min(last.values())<t-1):self.status='指数分时待更新'
        if active and max(self.frames,default=0)<t-1:self.status='全榜快照待更新'
        key=(t,stamp,tuple((s,tuple(p.items())) for s,p in indices.items()))
        if key!=self.key:
            self.key=key
            for s,p in indices.items():
                previous=dict(self.points.get(s,[]))
                if p and max(p)>=max(previous,default=0) and p!=previous:
                    reconcile(self.events,[r[s] for r in self.history if s in r],s,p,clock)
                    self.points[s]=list(p.items())
                    changed=True
            for e in self.events:
                e['closed']=t>=extent(e)
                if not e.get("scan") or t<=extent(e)+1:
                    scan=screen(self.frames,e['start'],t,max(s["start"] for s in e["signals"].values()))
                    if scan["valid"]>=e.get("scan",{}).get("valid",0):
                        candidates=scan.pop('candidates')
                        catalog={c['code']:c for c in candidates}
                        for code,c in e['catalog'].items():catalog.setdefault(code,c)
                        e.update(scan={**scan,'count':len(catalog)},catalog=catalog)
                        changed=True
            if len(last)==2:
                self.frames={m:b for m,b in self.frames.items() if m>=t-30}
        if changed:self.emit()
        if self.jobs or busy or self.app.stop.is_set():return
        if active and self.batch!=t//3:
            self.batch=t//3
            self.jobs[('directory','','')]=self.worker.submit(sources.directory,self.source,day)
            return
        # A single global budget, independent of the number of browser windows.
        if self.round==t or not acquiring:return
        candidates=[e for e in self.events if e['catalog'] and
                    (not e['closed'] or e.get('finals',0)<3)]
        if not candidates:return
        e=max(candidates,key=lambda e:(not e['closed'],e['start']))
        self.round=t
        e['rounds']+=1
        if e['closed']:e['finals']=e.get('finals',0)+1
        self.enrich(e,view,t)
        self.emit()

    def board(self,code,day,t):
        if self.app.stop.is_set():raise ValueError('stopped')
        self.source.transport.set_deadline(time.monotonic()+4)
        raw=self.source.fetch_sector_trend(code,day)["raw"]
        p=prices(raw,day,t)
        if not p:raise ValueError("missing timestamp")
        return p

    def stock(self,row,day,t):
        if self.app.stop.wait(.25):raise ValueError('stopped')
        return sources.quote(row,day,t)

    def enrich(self,e,view,t):
        start,end=e['start'],min(t,extent(e))
        day=e['day']
        tracked=[]
        for kind in ('wind','ten','twenty'):
            packet=self.app.registry.get('source:'+kind) or {}
            if packet.get('day')==day:
                tracked+=packet['rows']
        pool={r['code'] for r in view['stocks']}
        observed=view.get('ladderAsOf') or ''
        if view.get("ladderComplete") and observed[:10]==day and minute(observed[11:16])<=end:
            for code,stamp in e.get('seals',{}).items():
                if code not in pool and stamp<observed[11:19]:
                    e.setdefault("left_pool",{}).setdefault(code,observed[11:19])
        for r in view['stocks']:
            if r.get('limit_time') and minute(r['limit_time'])<=end:
                tracked.append(r)
                seal=e.setdefault('seals',{}).setdefault(r['code'],r['limit_time'])
                if r['code'] in e['stocks']:e['stocks'][r['code']]['seal']=seal
        pools=sources.members(self.rosters,tracked,start,end)
        e['directory']=len(self.rosters[-1][1]) if self.rosters else 0
        sector=self.app.sectors
        with sector.lock:
            cached={k:v.get("raw") for k,v in sector.cache.items()} if sector.day==day else {}
        for code in e['catalog']:
            raw=view["trends"].get(code) or cached.get(code)
            if raw:
                p=prices(raw,day,end)
                current=e['boards'].get(code,{})
                if p and max(p)>=max(dict(current.get('points',[])),default=0):
                    e['boards'].setdefault(code,{})['points']=crop(p.items(),start-48,end)
        # Mix top-ranked refreshes with new candidates. No polling of the entire universe.
        selected={}
        for sym in e['signals']:
            checked=assess(e,sym)["boards"]
            groups=[[r for r in checked if r['group']==label] for label in ('early','near','late')]
            groups[1].sort(key=lambda r:-r.get('peak',0))
            for i in range(4):
                for group in groups:
                    if i<len(group):selected[group[i]['code']]=None
        known=e['boards']
        new=[c for c in e['catalog'] if c not in known]
        refresh=[c for c in dict.fromkeys([*selected,*known]) if c in known
                 and max(dict(known[c].get('points',[])),default=0)<end]
        reserve=self.BOARD_LIMIT if e['closed'] else 2
        requests=list(dict.fromkeys([*refresh[:reserve],*new,*refresh[reserve:]]))[:self.BOARD_LIMIT]
        for c in requests:
            known.setdefault(c,{})
            self.jobs[('board',e['id'],c)]=self.worker.submit(self.board,c,day,t)
        # Each verified group gets a chance before a second name from the same group.
        order=list(dict.fromkeys([*list(selected)[:4],*requests,*selected]))
        queue=[]
        for c in order:
            b=known[c]
            members=pools.get(e['catalog'][c]['name'],[])
            seen=b.setdefault('samples',[])
            b["matched"]=len(set(seen)|{r["code"] for r in members})
            # Continue verifying early candidates; also rotate new names into the sample.
            rank={r['code']:r for r in members}
            if len(seen)<8:
                fresh=[r for r in members if r['code'] not in seen][:min(3,8-len(seen))]
            else:fresh=[]
            older=[rank[k] for k in seen if k in rank and
                   max(dict(e["stocks"].get(k,{}).get('points',[])),default=0)<end]
            queue.append((b,older+fresh if e['closed'] else older[:1]+fresh+older[1:]))
            if len(queue)>=6:break
        count=0
        for i in range(8):
            for b,rows in queue:
                if i>=len(rows):continue
                row=rows[i];code=row['code']
                k=('stock',e['id'],code)
                if k not in self.jobs and max(dict(e['stocks'].get(code,{}).get('points',[])),default=0)<end:
                    if count>=self.STOCK_LIMIT:continue
                    self.jobs[k]=self.worker.submit(self.stock,row,day,t)
                    count+=1
                if code not in b["samples"]:b["samples"].append(code)
