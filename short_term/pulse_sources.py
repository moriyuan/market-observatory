"""Read-only inputs. Theme labels nominate stocks; they do not prove full membership."""
from contextlib import closing
from datetime import datetime
import json
from math import isfinite
import re
import sqlite3
import time
import zlib

import requests

from .index_compare import URL
from .pulse_rules import minute, session, prices
from .terminal import now


def restore_frames(path, day):
    # Read only the board blobs, one per successful sample minute.
    frames={}
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        for (manifest,) in db.execute("SELECT manifest FROM frames WHERE day=? ORDER BY id DESC",(day,)):
            feed=json.loads(manifest).get('boards',{})
            stamp=feed.get('received_at') or ''
            if not feed.get('ok') or stamp[:10]!=day:
                continue
            t=minute(stamp[11:16])
            if t in frames or not session(t):
                continue
            row=db.execute("SELECT body FROM blobs WHERE sha=?",(feed['body_hash'],)).fetchone()
            if row:
                rows=json.loads(zlib.decompress(row[0]))
                frames[t]=[{k:b[k] for k in ('code','rank','name','change')} for b in rows]
    return frames


def stock_symbol(code):
    if not re.fullmatch(r'[0-9]{6}',code):
        raise ValueError('无效证券代码')
    if code.startswith(('60','68')):
        return 'sh'+code
    if code.startswith(('00','30')):
        return 'sz'+code
    if code.startswith(('92','83','87','43')):
        return 'bj'+code
    raise ValueError('未知市场')


def parse_stock(packet, row, day, end, clock):
    symbol=stock_symbol(row['code'])
    data=packet['data'][symbol]
    q=data['qt'][symbol]
    stamp=datetime.strptime(q[30],'%Y%m%d%H%M%S').replace(tzinfo=clock.tzinfo)
    if (packet['code']!=0 or q[2]!=row['code'] or q[1].replace(' ','')!=row['name'].replace(' ','')
            or str(data['data']['date'])!=day.replace('-','') or stamp.date().isoformat()!=day
            or stamp.date()!=clock.date() or (stamp-clock).total_seconds()>10):
        raise ValueError('个股身份或日期不符')
    through=min(minute(stamp.strftime('%H:%M')),end)
    amounts={}
    trend=[]
    for line in data['data']['data']:
        f=line.split()
        if len(f)<2 or not re.fullmatch(r'[0-9]{2}[0-5][0-9]',f[0]):
            continue
        hm=f[0][:2]+':'+f[0][2:]
        t=minute(hm)
        if t>through or not session(t):
            continue
        trend.append([hm,f[1]])
        if len(f)>3:
            try:
                n=float(f[3])
                if isfinite(n) and n>=0: amounts[t]=n
            except ValueError:
                pass
    p=prices(dict(trend=trend,source_time=stamp.isoformat(),preclose_px=q[4]),day,through)
    amount={t:v-amounts[t-1] for t,v in amounts.items()
            if t-1 in amounts and v>=amounts[t-1] and session(t-1)==session(t)}
    return dict(code=row['code'],name=row['name'],points=list(p.items()),amount=list(amount.items()))


def quote(row,day,end):
    r=requests.get(URL,params={'code':stock_symbol(row['code'])},timeout=(2,3))
    r.raise_for_status()
    return parse_stock(r.json(),row,day,end,now())


def directory(source, day):
    source.transport.set_deadline(time.monotonic()+9)
    return source.fetch_interval_leaders(day,1,directory=True)['directory']


def themes(row):
    tags=row.get('tags') or ''
    if isinstance(tags,list):tags='、'.join(map(str,tags))
    return {s.strip() for s in re.split('[、,，;/|]',str(row.get('theme',''))+'、'+str(tags)) if s.strip()}


def members(rosters,tracked,start,end):
    # Ranking changes without exchange timestamps are for preselection ONLY.
    # During backfill use current day tags but never use later price changes to rank.
    eligible=[(m,r) for m,r in rosters if m<=end]
    latest=eligible[-1][1] if eligible else rosters[-1][1] if rosters else {}
    earlier=[(m,r) for m,r in eligible if start-10<=m<start]
    old=min(earlier,key=lambda pair:abs(pair[0]-(start-3)))[1] if earlier else {}
    pools={}
    for row in [*latest.values(),*tracked]:
        code=row['code']
        prev=old.get(code,{}).get('return_1d')
        current=latest.get(code,{}).get('return_1d')
        speed=(current-prev) if prev is not None and current is not None and eligible else 0
        for name in themes(row):
            pools.setdefault(name,{})[code]=dict(code=code,name=row['name'],
                speed=speed, tracked='return_1d' not in row, seal=row.get('limit_time'))
    return {k:sorted(v.values(),key=lambda r:(-r['speed'],not r['tracked'],r['code']))
            for k,v in pools.items()}
