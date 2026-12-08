"""Official close score, ten dimensions and 16 points per side."""
from statistics import mean

VERSION = "emotion-16-v1"
MAX_SCORE = 16
KEYS = ("breadth","limits","seal_rate","wind","drawdown","amount","height","yesterday","capacity","theme")

RULES = [
    ("市场广度", "下跌 4,201～4,800 只得 1 分，> 4,800 只得 2 分",
     "上涨 4,200～4,800 只得 1 分，> 4,800 只得 2 分"),
    ("涨跌停（非 ST）", "跌停 > 40 家得 1 分，> 60 家或多于涨停得 2 分。跌停 > 20 家时，≥ 前均 2 倍得 1 分，≥ 4 倍得 2 分。取最高档",
     "涨停 > 110 家得 1 分。涨停 > 140 家，或 > 110 家且跌停为 0，得 2 分"),
    ("封板率", "< 70% 得 1 分，< 60% 共 2 分", "> 80% 得 1 分，> 90% 共 2 分"),
    ("风向标均涨", "均涨 < −1.5% 得 1 分，< −3% 共 2 分",
     "均涨 > +2.5% 得 1 分，> +5% 共 2 分"),
    ("大面个数", "≥ 15 只", "恰好 0 只"),
    ("涨停成交额", "< 300 亿元，或 < 500 亿元且 < 前均的 40%",
     "> 1,000 亿元，或 > 500 亿元且 ≥ 前均 2.5 倍"),
    ("最高连板", "< 4 板", "> 7 板"),
    ("昨日强势股", "昨涨停或昨连板均涨 ≤ −1%", "昨涨停均涨 ≥ +3.6% 或昨连板均涨 ≥ +5.3%"),
    ("容量股", "均涨 < −3% 得 1 分，< −5% 共 2 分",
     "均涨 > +3% 得 1 分，> +5% 共 2 分"),
    ("十日强势题材", "当日均涨 < −2% 得 1 分，< −4% 共 2 分",
     "当日均涨 > +3% 得 1 分，> +5% 共 2 分"),
]


def either(*conditions):
    if any(conditions):
        return True
    return None if None in conditions else False


def points(d, past):
    rows = []

    def add(value, ice, hot):
        rows.append([value, None if ice is None else int(ice), None if hot is None else int(hot)])

    def check(k, test):
        return None if d.get(k) is None else test(d[k])

    def prior(k):
        xs = [p.get(k) for p in past]
        if len(xs) == 5 and None not in xs and sum(xs) > 0:
            return sum(xs)
        return None

    def multiple(k, numerator, denominator=1):
        total = prior(k)
        if total is None:
            return None
        return d[k] * 5 * denominator >= total * numerator

    def fmt(k, unit=""):
        return "缺" if d.get(k) is None else str(d[k]) + unit

    def pct(k):
        return "缺" if d.get(k) is None else f"{d[k]:+.2f}%"

    def ratio(k):
        total = prior(k)
        return "前均缺" if total is None or d.get(k) is None else f"{5*d[k]/total:.2f} 倍"

    add(f"跌 {fmt('down')} / 涨 {fmt('up')}",
        check("down", lambda n: (n > 4200) + (n > 4800)),
        check("up", lambda n: (n >= 4200) + (n > 4800)))
    counts = f"跌停 {fmt('ld')}（{ratio('ld')}） / 涨停 {fmt('lu')}"
    if d.get("st_down") is not None and d.get("st_up") is not None:
        counts += f" · 已剔除跌停 {d['st_down']} / 涨停 {d['st_up']}"
        if d.get("pool_diff"):
            counts += " · 分项统计总数与旧复盘不符，采用开盘啦非 ST 数"
    def ice_limits(n):
        two = either(n > 60, n > 0 and check("lu", lambda u: n > u),
                     n > 20 and multiple("ld", 4))
        if two:
            return 2
        if two is None:
            return None  # Can't establish the highest applicable tier.
        return n > 40 or (n > 20 and multiple("ld", 2))

    def hot_limits(n):
        if n > 140:
            return 2
        if n > 110:
            return check("ld", lambda v: 2 if v == 0 else 1)
        return 0

    add(counts, check("ld", ice_limits), check("lu", hot_limits))
    # Sealed and broken counts must refer to the same original universe.
    lu, broken = d.get("seal_lu"), d.get("broken")
    if lu is None or broken is None or lu+broken<10:
        add("样本不足",None,None)
    else:
        r = 100*lu/(lu+broken)
        add(f"{r:.2f}%", (r < 70) + (r < 60), (r>80)+(r>90))
    wind = d.get("wind")
    if wind is None:
        add("样本不足", None, None)
    else:
        add(f"{wind:+.4f}%", (wind < -1.5) + (wind < -3), (wind > 2.5) + (wind > 5))
    add(fmt("dd"," 只"),check("dd", lambda n:n>=15),check("dd", lambda n:n==0))
    amount = d.get("amount")
    if amount is None:
        add("未核齐",None,None)
    else:
        base = prior("amount")
        note = "前均缺" if base is None else f"前均 {base/5e8:.2f} 亿 · 占前均 {500*amount/base:.2f}%"
        # base is the five-day sum. Compare against 40% of its mean in integer yuan.
        below_40pct = None if base is None else amount * 25 < base * 2
        add(f"{amount/1e8:.2f} 亿 · {note}",
            amount<300*10**8 or (amount<500*10**8 and below_40pct),
            amount>1000*10**8 or (amount>500*10**8 and multiple("amount",5,2)))
    add(fmt("height"," 板"),check("height", lambda n:n<4),check("height", lambda n:n>7))
    add(f"昨涨停 {pct('y1')} / 昨连板 {pct('y2')}",
        either(check("y1",lambda v:v<=-1),check("y2",lambda v:v<=-1)),
        either(check("y1",lambda v:v>=3.6),check("y2",lambda v:v>=5.3)))
    c = d.get("cap")
    if not c or c["n"] != 20:
        add("样本不齐",None,None)
    else:
        avg = round(c["avg"],12)
        add(f"{avg:+.4f}% · {c['pos']} 涨 {c['neg']} 跌",
            (avg < -3) + (avg < -5), (avg > 3) + (avg > 5))
    theme = d.get("theme") or {}
    top = theme.get("top", [])
    if len(top)!=3 or any(r.get("change") is None for r in top):
        add("区间榜或当日涨幅未核齐",None,None)
    else:
        avg = round(mean(r["change"] for r in top),12)
        lines = [f"当日均涨 {avg:+.4f}%"]
        lines.extend(f"{i}. {r['name']} {r['change']:+.3f}%（强度 {r['strength']:g}）"
                     for i,r in enumerate(top,1))
        add("\n".join(lines),(avg<-2)+(avg<-4),(avg>3)+(avg>5))
    return rows
