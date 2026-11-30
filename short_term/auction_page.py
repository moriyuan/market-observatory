import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from collections import defaultdict
from .auction import TZ, read_runs, scan, valid_number
from .navigation import with_navigation


def final_snapshot(root, day):
    path = Path(root)/'auction'/'final'/f'{day}.json'
    if not path.is_file():
        return None
    raw = json.loads(path.read_text(encoding='utf-8-sig'))
    return classify_final(raw, day)


def classify_final(raw, day):
    if raw['date'] != day or raw.get('kind') != 'opening_match' or raw.get('unit') != 'CNY yuan':
        raise ValueError('最终撮合日期、类型或单位不符')
    if not isinstance(raw['rows'],list) or not raw['rows']:
        raise ValueError('最终截面无样本')
    rows, codes = [], set()
    for source in raw['rows']:
        code = source['code']
        if (not re.fullmatch(r'[0-9]{6}',code) or code in codes or
                not valid_number(source['amount']) or source['amount']<0 or not valid_number(source['change'])):
            raise ValueError('最终截面有无效或重复股票')
        codes.add(code)
        row = {k:source.get(k) for k in ('code','name','industry','amount','change','previous_amount',
               'yesterday_height','last_seal','regime','twenty_day_percentile','prior_height',
               'path_start','minute_medians','path_verified','auction_median_20')}
        p = row['twenty_day_percentile']
        tags = source.get('boards')
        row['boards'] = [tag.strip() for tag in tags if isinstance(tag,str) and tag.strip()] if isinstance(tags,list) else []
        if isinstance(row['industry'],str) and row['industry'].strip():
            row['boards'].append(row['industry'].strip())
        net = source.get('auction_net_yuan')
        row['auction_net_yuan'] = net if valid_number(net) else None
        price, limit = source.get('open_price'), source.get('limit_up_price')
        if valid_number(price) and price > 0 and valid_number(limit) and limit > 0:
            row['opened_limit_up'] = price == limit
        else:
            flag = source.get('opened_limit_up')
            row['opened_limit_up'] = flag if isinstance(flag,bool) else None
        seal = row['last_seal']
        if not isinstance(seal,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?',seal):
            row['last_seal'] = None
        elif len(seal)==5:
            row['last_seal'] += ':00'
        row['position']=('低位' if p<=30 else '高位' if p>=70 else '中位') if valid_number(p) and 0<=p<=100 else '未知'
        row.update(shapes=[],evidence='')
        rows.append(row)
    for r in rows:
        prev,amount,g = r['previous_amount'],r['amount'],r['change']
        funded = valid_number(prev) and prev>0
        peers = []
        if r['regime'] and valid_number(r['yesterday_height']) and r['yesterday_height']>0 and r['last_seal']:
            peers=[s for s in rows if s['regime']==r['regime'] and s['yesterday_height']==r['yesterday_height']
                   and s['last_seal'] and s['last_seal']<r['last_seal'] and g>s['change']]
        if peers and funded and g>0 and amount*100>prev*5:
            r['shapes'].append('同梯队晚封反超')
            r['evidence']='早封对照：'+'、'.join(f"{s['name']} {s['last_seal']} / {s['change']:+.2f}%" for s in peers)
        if r['yesterday_height']==0 and valid_number(r['prior_height']) and r['prior_height']>=1 and funded and g>0 and amount*100>prev*2:
            r['shapes'].append('断板红开')
            r['evidence'] += f"断前{r['prior_height']}板，占昨日全天成交 {amount/prev:.2%}。"
        windows=r['minute_medians']
        hist=r['auction_median_20']
        if (r['yesterday_height']==0 and r['position']=='低位' and r['regime']=='10%' and g>=4
                and r['path_verified'] is True and valid_number(r['path_start']) and g-r['path_start']>=2
                and isinstance(windows,list) and len(windows)==3 and all(valid_number(x) for x in windows)
                and windows[0]<windows[1]<windows[2] and amount>=30_000_000 and valid_number(hist) and hist>0 and amount>=1.5*hist):
            r['shapes'].append('低位带量抬价')
            r['evidence'] += f"09:20 为 {r['path_start']:+.1f}%，后三窗 {' / '.join(f'{v:+.1f}%' for v in windows)}，竞价额为自身常态 {amount/hist:.2f} 倍。"
    return dict(date=day,rows=rows,scope=raw.get('scope') or '已核验样本',
                paths=sum(r['path_verified'] is True for r in rows),
                previous_total=raw.get('previous_total'),median_total=raw.get('median_total'))


def example_inputs(day):
    start=datetime.fromisoformat(day+'T09:15:00').replace(tzinfo=TZ)
    names=['荷洲商贸','青岑电气','桐原材料','临港智造','云川科技','江原百货','南栖材料','岑海设备']
    sectors=['零售','电力设备','基础材料','机械','机械','零售','基础材料','电力设备']
    opens=[6.4,2.1,1.8,5.6,10,0,-1.2,-2]
    themes=[['数字经济','消费升级'],['数字经济','新能源','智能电网'],
            ['数字经济','新材料','循环经济'],['数字经济','机器人','工业互联网'],
            ['数字经济','机器人'],['数字经济','消费升级'],['数字经济','新材料'],
            ['新能源','智能电网','工业互联网']]
    net_amounts=[1150,580,-250,1850,1700,710,0,-350]
    totals=[3600,1800,1500,4200,2400,900,600,800]
    yesterday=[60000,45000,60000,70000,60000,40000,30000,25000]
    percentiles=[55,54,85,18,83,47,20,15]
    final=[]
    for i,name in enumerate(names):
        final.append(dict(code=str(900101+i),name=name,industry=sectors[i],twenty_day_percentile=percentiles[i],
                          change=opens[i],amount=totals[i]*10000,previous_amount=yesterday[i]*10000,
                          boards=[sectors[i],*themes[i]],auction_net_yuan=net_amounts[i]*10000,
                          opened_limit_up=i==4,regime='10%',yesterday_height=2 if i<2 else 0,
                          last_seal={0:'14:32',1:'09:36'}.get(i),prior_height=3 if i==2 else 0,
                          path_verified=i<6,path_start=-0.8 if i==3 else None,
                          minute_medians=[1.2,2.6,4.1] if i==3 else None,
                          auction_median_20=20_000_000 if i==3 else None))
    frames=[]
    for i in range(204):
        values=[5000 if i<50 else 8500 if i<90 else 6800 if i<130 else 6700,
                4600,4000,3200,2800,1000 if i<70 else 2200,
                1500+min(10,max(0,i-170))*210,2500 if i<192 else 6200]
        rows={r['code']:dict(code=r['code'],name=r['name'],amount=values[j]*10000,boards=r['boards'])
              for j,r in enumerate(final) if not (j==7 and i<110 or j==4 and i>=200)}
        frames.append((start+timedelta(seconds=3*i),'sample',i+1,rows))
    snapshot = dict(date=day,rows=final,kind='opening_match',unit='CNY yuan',
                    previous_total=126000000,median_total=132000000,scope='合成样本 8 只')
    return frames,classify_final(snapshot,day)


def example(day):
    frames, final = example_inputs(day)
    return scan(frames), final


def board_ranking(bids, final):
    """Rank one observed bid book; use final constituents independently for breadth."""
    contributors = defaultdict(list)
    members = defaultdict(set)
    finals = {r['code']:r for r in (final or {}).get('rows', [])}
    for code, row in bids.items():
        for tag in set(row['boards']):
            members[tag].add(code)
            if row['amount'] > 0:
                contributors[tag].append((code,row['amount']))
    for row in finals.values():
        for tag in set(row['boards']):
            members[tag].add(row['code'])
    totals = {tag:sum(v for _,v in entries) for tag,entries in contributors.items()}
    boards = []
    for tag in sorted(totals,key=lambda tag:(-totals[tag],tag))[:10]:
        leaders = sorted(contributors[tag],key=lambda entry:(-entry[1],entry[0]))[:5]
        rows = [finals[c] for c in members[tag] if c in finals]
        net = sorted((r for r in rows if r['auction_net_yuan'] is not None and r['auction_net_yuan']>0),
                     key=lambda r:(-r['auction_net_yuan'],r['code']))
        boards.append(dict(name=tag,amount=totals[tag],leaders=leaders,member_count=len(members[tag]),
                           limit_known=sum(r['opened_limit_up'] is not None for r in rows),
                           limits=sorted(r['code'] for r in rows if r['opened_limit_up'] is True),
                           net_known=sum(r['auction_net_yuan'] is not None for r in rows),
                           net=[r['code'] for r in net[:5]]))
    return boards


def recording(day, demo, data_root):
    if demo:
        frames, final = example_inputs(day)
        return frames, 0, final
    root = Path(os.environ.get('SECTOR_AUCTION_RUNS', Path(data_root)/'auction'/'runs'))
    frames, rejected = read_runs(root, day)
    return frames, rejected, None


def payload(day, demo, data_root):
    frames, rejected, final = recording(day, demo, data_root)
    result = scan(frames)
    error = None
    if not demo:
        try:
            final=final_snapshot(data_root,day)
        except (ValueError, OSError, KeyError, TypeError, AttributeError):
            final,error=None,'最终撮合文件校验失败'
    boards=board_ranking(result.pop('opening_bids'),final)
    return dict(**result,day=day,demo=demo,rejected=rejected,final=final,final_error=error,boards=boards)


def rule_comparison(prior, current):
    def indexed(events):
        return {(e['code'], e['run'], e['cycle'], e['kind']): e for e in events}

    old, new = indexed(prior), indexed(current)
    old_codes = {e['code'] for e in prior}
    new_codes = {e['code'] for e in current}
    changes = []
    for key in old.keys() | new.keys():
        before, after = old.get(key), new.get(key)
        if before != after:
            changes.append(dict(before=before, after=after))
    changes.sort(key=lambda item: ((item['after'] or item['before'])['observed_at'],
                                   (item['after'] or item['before'])['code'],
                                   (item['after'] or item['before'])['kind']), reverse=True)
    return dict(before_events=len(prior), after_events=len(current),
                before_stocks=len(old_codes), after_stocks=len(new_codes),
                added=sorted(new_codes-old_codes), removed=sorted(old_codes-new_codes),
                changes=changes)


def replay(day, demo, data_root, rules, compare_to):
    frames, rejected, _ = recording(day, demo, data_root)
    result = scan(frames, rules)
    result.pop('opening_bids')
    comparison = None
    if compare_to is not None:
        baseline = result if rules == compare_to else scan(frames, compare_to)
        comparison = rule_comparison(baseline['events'], result['events'])
    return dict(process={**result, 'rejected': rejected}, comparison=comparison)


def default_view(day, at):
    local=at.astimezone(TZ)
    if day==local.date().isoformat() and (local.hour,local.minute)<(9,25):
        return 'process'
    return 'result'


def render(data):
    source=Path(__file__).with_name('auction.html').read_text(encoding='utf8')
    source=with_navigation(source, 'auction')
    data={**data,'default_view':default_view(data['day'],datetime.now(TZ))}
    encoded=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<',r'\u003c')
    script = Path(__file__).with_name('auction_rules.js').read_text(encoding='utf8')
    return source.replace('/* AUCTION_RULE_EDITOR */', script).replace('AUCTION_PAYLOAD',encoded)
