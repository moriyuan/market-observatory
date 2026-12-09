"""Independent 19-point calibration model. Each side distinguishes zero from unknown."""
from fractions import Fraction
from statistics import mean

from . import review_points as v1
from .micro_close import verified_micro

VERSION = 'emotion-19-v2'
RULES_REVISION = 2
MAX_SCORE = 19
KEYS = (*v1.KEYS[:3], 'gainers', *v1.KEYS[4:], 'elastic')
WEIGHTS = (2,2,2,2,1,1,1,2,2,2,2)
RULES = list(v1.RULES)
RULES[1] = (RULES[1][0], RULES[1][1]+'；非 ST 涨停 <30 且全市场下跌 >3800 也得 1 分',RULES[1][2])
RULES[2] = ('封板率','涨停与炸板合计至少 10 只，<65% 得 1 分，<58% 得 2 分',
            '当日涨停 ≥60 只时，83.01% 至 87% 得 1 分，>87% 得 2 分，其余得 0 分')
RULES[3] = ('高位人气与抱团标杆（昨日三份名单并集）','中位数 ≤−3.5% 或大跌占比 ≥40% 得 1；≤−5% 或占比 ≥55% 得 2',
            '中位数 ≥2.5% 或大涨占比 ≥35% 得 1；≥4% 或占比 ≥45% 得 2。大涨、大跌以 5% 计')
RULES[5] = ('涨停成交额占比','<1.5%，或 <2% 且低于前五日平均占比的 40%','>5.2%，或 >3% 且达到前五日平均占比的 2.5 倍')
RULES[4] = ('大面个数','≥15 只','大面为零且涨停 ≥60 只')
RULES[7] = ('昨日强势股与连板晋级','昨涨停或昨连板均涨 ≤−0.8% 加 1；晋级率 <20% 且昨涨停 ≤1%，或两组分别 ≤−1.5% 和 ≤−2% 再加 1',
            '昨涨停 ≥3.6% 或昨连板 ≥5.3% 加 1；晋级率 ≥55% 且两组分别 ≥1% 和 ≥1.5%，或两组分别 ≥4.5% 和 ≥6.5% 再加 1。两侧同中时昨涨停 <1% 取冰，否则取潮')
RULES[8] = ('昨日成交前二十（20 只齐全）','均涨 <−3% 或 <−2% 且至少 16 跌得 1；<−5% 或 <−3.5% 且至少 17 跌得 2',
            '均涨 >3% 或 >2% 且至少 16 涨得 1；>5% 或 >3.5% 且至少 17 涨得 2')
RULES[9] = ('十日强势题材','前三全部下跌且均涨 <−1.8% 得 1 分，<−3% 得 2 分','前三全部上涨且均涨 >1.8% 得 1 分，>3% 得 2 分')
RULES += [('20cm 弹性风格（剔除 ST、N/C）',
           '2 分：大跌 ≥50 且涨停 ≤5；或最高 ≤1 板、大跌 ≥30 且昨强今均 ≤−3.5%。\n'
           '1 分：大跌 ≥25 且涨停 ≤5；或涨停 ≤2、最高 ≤1 板且昨强今均 ≤−2%；或大跌 ≥15 且昨强今均 ≤−2.5%。',
           '2 分：涨停 ≥20 且大跌 ≤5；或涨停 ≥12、大跌 ≤15、最高 ≥2 板且（昨强今均 ≥3% 或五日强股 ≥5）；或涨停 ≥10、最高 ≥3 板且大跌 ≤5。\n'
           '1 分：涨停 ≥12 且大跌 ≤10；或涨停 ≥10、大跌 ≤15 且（最高 ≥2 板、昨强今均 ≥2%、五日强股 ≥5，三者满足一项）。')]
STYLES = {'连板':'yesterday', '高位抱团':'gainers', '强势题材':'theme',
          '大容量中军':'capacity', '20cm 弹性':'elastic'}


def compare(value, test):
    return None if value is None else test(value)


def both(a, b):
    if a is False or b is False:
        return False
    return None if a is None or b is None else True


def tier(high, low):
    return 2 if high else int(low)


def fmt(v, digits=2):
    return '缺' if v is None else f'{v:.{digits}f}%'


def elastic_points(data):
    e = (data or {}).get('strength_v2') or {}
    fields = ('limit_up','height','consecutive','up50_5d','max_5d','down10','n')
    if any(e.get(k) is None for k in fields):
        return ['缺少新版 20cm 收盘指标',None,None]
    up, height, consecutive, strong, peak, down, n = (e[k] for k in fields)
    y = e.get('yesterday')
    reading = (f'20cm 涨停（≥19.5%）{up} 只 · 最高 {height} 板 · 连板 {consecutive} 只\n'
               f'五日强股（≥50%）{strong} 只 · 五日最高 {fmt(peak)} · 大跌（≤−10%）{down} 只\n'
               f'昨涨 ≥10% 今均涨 {fmt(y)}（{n} 只）')
    if n<5 or y is None:
        return [reading+' · 有效报价至少需要 5 只',None,None]
    y = round(y,12)
    ice2 = (down>=50 and up<=5) or (height<=1 and down>=30 and y<=-3.5)
    ice1 = (down>=25 and up<=5) or (up<=2 and height<=1 and y<=-2) or (down>=15 and y<=-2.5)
    hot2 = ((up>=20 and down<=5) or (up>=12 and down<=15 and height>=2 and (y>=3 or strong>=5))
            or (up>=10 and height>=3 and down<=5))
    hot1 = (up>=12 and down<=10) or (up>=10 and down<=15 and (height>=2 or y>=2 or strong>=5))
    return [reading,tier(ice2,ice1),tier(hot2,hot1)]


def turnover_share_points(day, history):
    def percentage(row):
        amount, market = row.get('amount'), row.get('market_yuan')
        if amount is not None and market and market > 0:
            return Fraction(100 * amount, market)

    value = percentage(day)
    if value is None:
        return ['缺涨停成交额或全 A 成交额', None, None]
    past = [percentage(row) for row in history]
    base = mean(past) if len(past)==5 and None not in past and sum(past)>0 else None
    ice = value < Fraction('1.5') or (value < 2 and compare(base, lambda b: value < b*2/5))
    hot = value > Fraction('5.2') or (value > 3 and compare(base, lambda b: value >= b*5/2))
    return [f'占全 A {fmt(float(value))} · 前五日均占比 {fmt(float(base) if base else None)}',
            None if ice is None else int(ice), None if hot is None else int(hot)]


def points(d, history):
    rows = v1.points(d,history)
    counts = rows[1]
    if counts[1] == 0:
        extra = both(compare(d.get('lu'),lambda x:x<30), compare(d.get('down'),lambda x:x>3800))
        counts[1] = None if extra is None else int(extra)
    sealed, broken = d.get('seal_lu'), d.get('broken')
    if sealed is not None and broken is not None and sealed+broken>=10:
        rate = Fraction(100*sealed, sealed+broken)
        rows[2] = [fmt(float(rate)), tier(rate<58,rate<65), tier(rate>87,rate>=Fraction('83.01'))]
    if sealed is not None:
        rows[2][0] += f' · 当日涨停 {sealed} 只'
        if sealed < 60:
            rows[2][2] = 0
    rows[5] = turnover_share_points(d, history)
    zero = compare(d.get('dd'),lambda n:n==0)
    hot = both(zero,compare(d.get('seal_lu'),lambda n:n>=60))
    rows[4][2] = int(hot) if hot is not None else None
    rows[4][0] += f" · 涨停 {d.get('seal_lu') if d.get('seal_lu') is not None else '缺'}"
    a,b,p = (d.get(k) for k in ('y1','y2','promotion'))
    ice = hot = None
    if any(v is not None for v in (a,b,p)):
        ice = int(bool(compare(a,lambda x:x<=-.8) or compare(b,lambda x:x<=-.8)))
        ice += int(bool((compare(p,lambda x:x<20) and (a is None or a<=1))
                        or (compare(a,lambda x:x<=-1.5) and compare(b,lambda x:x<=-2))))
        hot = int(bool(compare(a,lambda x:x>=3.6) or compare(b,lambda x:x>=5.3)))
        hot += int(bool((compare(p,lambda x:x>=55) and (a is None or a>=1) and (b is None or b>=1.5))
                        or (compare(a,lambda x:x>=4.5) and compare(b,lambda x:x>=6.5))))
        if ice and hot:
            ice, hot = (ice,0) if (a or 0)<1 else (0,hot)
    rows[7] = [f'昨涨停 {fmt(a)} · 昨连板 {fmt(b)} · 晋级率 {fmt(p)}',ice,hot]
    c = d.get('cap') or {}
    if c.get('n')==20:
        avg,neg,pos = round(c['avg'],12),c['neg'],c['pos']
        rows[8][1:] = [tier(avg<-5 or avg<-3.5 and neg>=17,avg<-3 or avg<-2 and neg>=16),
                       tier(avg>5 or avg>3.5 and pos>=17,avg>3 or avg>2 and pos>=16)]
    themes = (d.get('theme') or {}).get('top',[])
    if (len(themes)==3 and len({t.get('code') or t['name'] for t in themes})==3
            and all(t.get('change') is not None for t in themes)):
        changes = [t['change'] for t in themes]
        avg = round(mean(changes),12)
        rows[9] = [f'均涨 {fmt(avg)}\n' + '\n'.join(f"{t['name']} {t['change']:+.3f}%" for t in themes),
                   int(max(changes)<0) * tier(avg<-3,avg<-1.8),
                   int(min(changes)>0) * tier(avg>3,avg>1.8)]
    else:
        rows[9] = ['前三题材或当日涨幅未核齐',None,None]
    g = d.get('gainers') or {}
    n = g.get('n',0)
    if g.get('cohort_version') == VERSION and n>=15:
        mid,lo,hi = g['median'],g['down5'],g['up5']
        rows[3] = [f'中位数 {fmt(mid)} · 跌幅≥5% {lo}/{n} · 涨幅≥5% {hi}/{n}',
                     tier(mid<=-5 or lo*100>=55*n,mid<=-3.5 or lo*100>=40*n),
                     tier(mid>=4 or hi*100>=45*n,mid>=2.5 or hi*100>=35*n)]
    else:
        rows[3] = [f'有效 {n} 只，至少需要 15 只' if g.get('cohort_version') == VERSION else '缺少已核实的昨日合并名单或今日行情',None,None]
    rows.append(elastic_points(d.get('elastic')))
    return rows


def summarize(items, d, past, previous, previous_min=(0,0)):
    by_key = dict(zip(KEYS,items))
    lamps = [by_key[key][1:] for key in STYLES.values()]
    totals, streaks, streak_min = [], [], []
    for side in (1,2):
        known = [r[side] for r in items if r[side] is not None]
        total = sum(known) if known else None
        totals.append(total)
        upper = sum(r[side] if r[side] is not None else w for r,w in zip(items,WEIGHTS))
        last = previous[side-1]
        streaks.append(0 if upper<8 else last+1 if total is not None and total>=8 and last is not None else None)
        streak_min.append(previous_min[side-1]+1 if total is not None and total>=8 else 0)
    def ratio(k):
        vals = [p.get(k) for p in past]
        if len(vals)==5 and all(v is not None for v in vals) and sum(vals)>0 and d.get(k) is not None:
            return d[k]/mean(vals)
    vol, capacity_ratio = ratio('market'), ratio('capacity_amount')
    ice,hot = (sum(s[i] == 2 for s in lamps) for i in (0,1))
    ice_max = sum(s[0] in (2,None) for s in lamps)
    leaning_ice = sum(s[0] in (1,2) for s in lamps)
    tags = []
    if 1<=ice<=ice_max<=2 and hot>=1: tags.append('局部切风格')
    cap = d.get('cap') or {}
    cap_change = cap.get('avg') if cap.get('n')==20 else None
    record = (d.get('elastic') or {}).get('micro')
    micro = {k:record[k] for k in ('change','source','n','code') if k in record} if verified_micro(record) else {}
    sealed, broken = d.get('seal_lu'), d.get('broken')
    weak_seal = sealed is not None and broken is not None and sealed+broken>=10 and 100*sealed<70*(sealed+broken)
    weak_ladder = compare(d.get('promotion'),lambda v:v<=25) or weak_seal or (by_key['yesterday'][1] or 0)>=1
    drain_candidate = bool(weak_ladder and (d.get('down') or 0)>=3500 and cap_change is not None
                           and (cap_change>4 or (cap_change>2.5 and (cap.get('pos') or 0)>=16)))
    if drain_candidate and compare(micro.get('change'),lambda x:x < -2):
        tags.append('大票抽血小票')
    if streaks[0]==1 and vol is not None and vol>=1.15: tags.append('首日放量退潮')
    thin = vol is not None and vol<=.85
    if ice>=3 and leaning_ice>=4 and (streak_min[0]>=2 or thin or (totals[0] or 0)>=13): tags.append('全风格极致出清')
    startup = both(compare(streaks[1],lambda n:n==1), both(compare(vol,lambda v:v>=1.15),
                                                          compare(d.get('height'),lambda h:h<=5)))
    if streak_min[1]>=2:
        startup = False
    if startup:
        tags.append('放量启动高潮')
    one_word = (d.get('elastic') or {}).get('one_word')
    if (totals[1] or 0)>=8 and startup is False and (thin or streak_min[1]>=2 or compare(d.get('limit_gap'),lambda n:n>=25)):
        tags.append('一致透支高潮')
    return dict(items=items, lamps=lamps, totals=totals, streaks=streaks, streak_min=streak_min,
                tags=tags, volume_ratio=vol, capacity_ratio=capacity_ratio, micro=micro,
                drain_pending=drain_candidate and not micro, one_word=one_word,limit_gap=d.get('limit_gap'))
