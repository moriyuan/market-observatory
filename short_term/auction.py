"""Read recorded opening auctions and replay limit-up bid changes in time order."""
from collections import defaultdict, deque, OrderedDict
from datetime import datetime, time, timedelta, timezone
import json
import math
import re
import threading

TZ = timezone(timedelta(hours=8))
RULES = dict(single_yuan=10_000_000, single_pct=20, window_yuan=20_000_000,
             window_pct=50, strong_yuan=30_000_000, strong_pct=50,
             entry_yuan=20_000_000, min_bid_yuan=0, cooldown_seconds=30, drop_pct=20)


def validated_rules(values):
    if not isinstance(values, dict) or values.keys() != RULES.keys():
        raise ValueError('规则字段不完整或包含未知字段')
    for key, value in values.items():
        if type(value) not in (int, float) or not 0 <= value <= 2**53-1:
            raise ValueError('门槛必须填写有效的非负数字')
    if not 0 < values['drop_pct'] < 100:
        raise ValueError('峰值回落百分比须大于 0 且小于 100')
    if values['cooldown_seconds'] != int(values['cooldown_seconds']):
        raise ValueError('冷却时间须为整数秒')
    return dict(values)


def valid_number(x):
    return type(x) in (float, int) and math.isfinite(x)


def local_time(value):
    ts = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if ts.tzinfo is None:
        raise ValueError('missing timezone')
    return ts.astimezone(TZ)


def stock_rows(snapshot, day):
    raw = snapshot['records']
    if (snapshot.get('complete_for_response') is not True or
            snapshot.get('trade_date') != day or not isinstance(raw, list) or not raw or
            snapshot.get('row_count', len(raw)) != len(raw) or
            snapshot.get('amount_unit', 'CNY yuan') != 'CNY yuan'):
        raise ValueError('incomplete frame')
    rows = {}
    for item in raw:
        code, amount = item['code'], item['limit_up_bid_amount_yuan']
        if (not re.fullmatch(r'[0-9]{6}', code) or code in rows or
                not valid_number(amount) or amount < 0 or item.get('trade_date', day) != day):
            raise ValueError('invalid row')
        tags = item.get('all_boards', item.get('boards', []))
        rows[code] = dict(code=code, name=str(item.get('name') or code), amount=amount,
                          boards=list(dict.fromkeys(x for x in tags if isinstance(x, str) and x.strip())) if isinstance(tags,list) else [])
    return rows


_row_cache = OrderedDict()
_row_lock = threading.Lock()
_row_cost = 0


def recorded_rows(path, day):
    """Retain normalized rows only. A replaced or corrected vendor file gets a new key."""
    global _row_cost
    stat = path.stat()
    key = (path,day,stat.st_size,stat.st_mtime_ns,stat.st_ino)
    with _row_lock:
        cached = _row_cache.get(key)
        if cached is not None:
            _row_cache.move_to_end(key)
            return cached[0]
    rows = stock_rows(json.loads(path.read_text(encoding='utf-8-sig'))['snapshot'],day)
    weight = max(1,len(rows))
    with _row_lock:
        if key not in _row_cache and weight <= 40_000:
            _row_cache[key] = rows,weight
            _row_cost += weight
            while _row_cost > 40_000 or len(_row_cache) > 240:
                _, (_, cost) = _row_cache.popitem(last=False)
                _row_cost -= cost
    return rows


def read_runs(root, day):
    frames, rejected = [], 0
    if not root.is_dir():
        return frames, rejected
    # Run names use the UTC start instant. Filter on the recorded trading date.
    for directory in sorted(root.iterdir()):
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',directory.name) and directory.name!=day:
            continue
        cycles = directory / 'cycles.ndjson'
        if not cycles.is_file():
            continue
        report = directory / 'report.json'
        if report.is_file():
            try:
                start_day = json.loads(report.read_text(encoding='utf-8-sig')).get('start_date')
                if start_day and start_day != day:
                    continue
            except (OSError, ValueError, AttributeError):
                pass  # An active recorder may still be writing its summary.
        rows, prior_seq = None, None
        try:
            with cycles.open(encoding='utf-8-sig') as f:
                for line in f:
                    try:
                        cycle = json.loads(line)
                        ts = local_time(cycle['requested_at'])
                        if ts.date().isoformat() != day:
                            rows = None
                            continue
                        seq = cycle['cycle']
                        if (type(seq) is not int or seq < 1 or cycle.get('state') != 'current_date_response'
                                or cycle.get('source_date_matches') is False or cycle.get('source_date', day) != day):
                            raise ValueError('bad cycle')
                        received = local_time(cycle['received_at'])
                        if received < ts or received.date() != ts.date() or (received-ts).total_seconds()>5:
                            raise ValueError('invalid receipt time')
                        if ts.time()<time(9,25)<=received.time():
                            raise ValueError('undated book received across opening match')
                        file = directory / 'snapshots' / f'{seq:06d}.json'
                        if file.is_file():
                            rows = recorded_rows(file,day)
                        elif cycle.get('changed') is not False or rows is None or seq != prior_seq + 1:
                            raise ValueError('missing snapshot')
                        frames.append((ts, directory.name, seq, rows))
                        prior_seq = seq
                    except (KeyError, AttributeError, ValueError, TypeError, OSError):
                        rejected += 1
                        rows = None
        except OSError:
            rejected += 1
    return frames, rejected


def scan(frames, rules=None):
    cfg = RULES if rules is None else {**RULES, **rules}
    previous = None
    trails, first_seen, last_alert = defaultdict(deque), set(), {}
    opening, selected, tracked, last_valid, instruments = {}, [], {}, {}, {}
    events, states, seen_frames = [], [], set()
    watched = set()
    first_time, gaps = None, 0
    opening_bids, opening_bid_time = {}, None
    opening_frames = 0
    def emit(kind, level, code, before, after, base_time):
        delta = after - before if before is not None else None
        pct = delta / before * 100 if before else None
        events.append(dict(kind=kind, level=level, code=code, time=t, before=before,
                           after=after, delta=delta, pct=pct, base_time=base_time,
                           run=run, cycle=seq, observed_at=ts.isoformat(),
                           phase='09:20前' if t<'09:20:00' else '09:20后'))
        watched.add(code)

    def state(code, kind, amount):
        states.append(dict(code=code, kind=kind, time=t, amount=amount, run=run, cycle=seq))

    for ts, run, seq, rows in sorted(frames,key=lambda f:(f[0], f[1], f[2])):
        t = ts.strftime('%H:%M:%S')
        if not '09:15:00' <= t < '09:25:10' or (run,seq) in seen_frames or (previous and ts<=previous[0]):
            continue
        seen_frames.add((run, seq))
        before_match = ts.time() <= time(9,25)
        if before_match:
            opening_bids, opening_bid_time = rows, t
        if first_time is None:
            first_time = t
        continuous = (previous is not None and run==previous[1] and seq==previous[2]+1
                      and (ts-previous[0]).total_seconds() <= 5)
        if not continuous:
            trails.clear()
            if previous:
                gaps += 1
        before_rows = previous[3] if continuous else {}
        if previous:
            for code in sorted(watched):
                was_present = code in previous[3]
                if was_present and code not in rows:
                    state(code, '当帧缺席', None)
                elif code in rows and (not was_present or not continuous):
                    state(code, '重新观测', rows[code]['amount'])
        for absent in trails.keys()-rows.keys():
            del trails[absent]
        for code,row in rows.items():
            amount = row['amount']
            instruments[code] = row
            last_valid[code] = t
            if t <= '09:15:06':
                first_seen.add(code)
                watched.add(code)
            if code in tracked:
                peak = tracked[code]
                if amount >= peak['amount']:
                    if peak['active'] and before_match:
                        state(code, '恢复至跟踪峰值', amount)
                    if amount > peak['amount']:
                        peak.update(amount=amount,time=t)
                    peak['active'] = False
                elif before_match and not peak['active'] and amount*100 < peak['amount']*(100-cfg['drop_pct']):
                    emit('峰值回落', '回落', code, peak['amount'], amount, peak['time'])
                    peak['active'] = True
            fresh_entry = code not in first_seen and amount > 0 and amount >= cfg['entry_yuan']
            if fresh_entry:
                first_seen.add(code)
            trail = trails[code]
            while trail and (ts-trail[0][0]).total_seconds()>34:
                trail.popleft()
            old = before_rows.get(code,{}).get('amount')
            choices = []
            if continuous and before_match:
                if old and amount>old and amount>=cfg['min_bid_yuan']:
                    checks = [('单次加单',previous[0],old,cfg['single_yuan'],cfg['single_pct'])]
                    point = next((p for p in reversed(trail) if (ts-p[0]).total_seconds()>=30),None)
                    if point and point[1]>0:
                        checks.append(('窗口加单',*point,cfg['window_yuan'],cfg['window_pct']))
                    for kind,bt,base,min_amount,min_pct in checks:
                        delta = amount-base
                        if delta>0 and delta>=min_amount and delta*100>=min_pct*base:
                            strong = delta>=cfg['strong_yuan'] and delta*100>=cfg['strong_pct']*base
                            choices.append((3 if strong else 2, delta, kind, base, bt.strftime('%H:%M:%S')))
                elif not old and fresh_entry:
                    choices.append((1,0,'首次入池',None,None))
            if choices:
                level,_,kind,base,bt = max(choices,key=lambda c:c[:2])
                last = last_alert.get(code)
                if last is None or (ts-last[0]).total_seconds()>=cfg['cooldown_seconds'] or level>last[1]:
                    emit(kind, {1:'首次',2:'普通',3:'显著'}[level], code, base, amount, bt)
                    last_alert[code]=(ts,level)
                    if level==3 and t<'09:20:00':
                        tracked.setdefault(code,dict(amount=amount,time=t,active=False))
            trail.append((ts,amount))
        if rows and opening_frames<3 and t<='09:25:00':
            opening_frames+=1
            for c,r in rows.items():
                if r['amount']>0:
                    opening[c]=max(opening.get(c,0),r['amount'])
            if opening_frames==3:
                selected=sorted(opening,key=lambda c:(-opening[c],c))[:5]
                for c in selected:
                    tracked.setdefault(c,dict(amount=rows.get(c,{}).get('amount',0),time=t,active=False))
                    watched.add(c)
        previous=(ts,run,seq,rows)
    final=previous[3] if previous else {}
    stocks={c:{**r,'amount':final.get(c,{}).get('amount'),'last_amount':r['amount'],
               'last_time':last_valid[c],'opening':opening.get(c) if c in selected else None,
               'drop_active':tracked.get(c,{}).get('active',False)} for c,r in instruments.items()}
    return dict(frames=len(seen_frames),time=previous[0].strftime('%H:%M:%S') if previous else None,
                opening_bids=opening_bids, opening_bid_time=opening_bid_time,
                last_frame_at=previous[0].isoformat() if previous else None,
                first_time=first_time, partial_opening=bool(first_time and first_time>'09:15:03'),
                gaps=gaps, rules=dict(cfg),stocks=stocks,top=selected,states=states,
                events=list(reversed(events)))
