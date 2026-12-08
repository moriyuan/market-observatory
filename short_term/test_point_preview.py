import pytest
from .point_preview import points
from .limit_turnover import totals, save


@pytest.mark.parametrize("down,up,ice,hot", [
    (4200, 300, 0, 0), (4201, 300, 1, 0), (4800, 300, 1, 0), (4801, 300, 2, 0),
    (300, 4199, 0, 0), (300, 4200, 0, 1), (300, 4800, 0, 1), (300, 4801, 0, 2),
    (None, 4801, None, 2), (5001, None, 2, None),
])
def test_market_breadth(down, up, ice, hot):
    assert points(dict(down=down, up=up), [])[0][1:] == [ice, hot]


@pytest.mark.parametrize("rate,ice,hot",[
    (50,2,0),(59,2,0),(60,1,0),(65,1,0),(69,1,0),(70,0,0),
    (80,0,0),(90,0,1),(91,0,2)])
def test_seal(rate,ice,hot):
    assert points(dict(seal_lu=rate,broken=100-rate),[])[2][1:] == [ice,hot]


def test_non_st_limits():
    from .non_st_limits import parse
    from .sources.base import SourceError
    day = "2026-12-04"
    packet = dict(date=day, info=dict(ZT="39", STZT="2", SJZT="37", DT="63", STDT="5", SJDT="58"))
    assert parse(packet, day) == [39, 2, 37, 63, 5, 58]
    with pytest.raises(SourceError):
        parse(packet, "2026-12-03")
    packet["info"]["STDT"] = "4"
    with pytest.raises(ValueError):
        parse(packet, day)
    d = dict(lu=72, ld=21, seal_lu=80, broken=19)
    rows = points(d, [dict(lu=24, ld=7, seal_lu=40)]*5)
    assert rows[1][1:] == [1, 0]
    assert rows[2][1:] == [0, 1]
    assert points(dict(seal_lu=126,broken=12),[])[1][1:] == [None,None]


@pytest.mark.parametrize("amount,base,ice,hot",[
    (299,None,1,0),(300,None,None,0),(500,100,0,0),(1000,500,0,0),
    (300,750,0,0),(300,751,1,0),(399,1000,1,0),(400,1000,0,0),
    (499,1500,1,0),(500,1500,0,0),(500,None,0,0),
    (1001,None,0,1),(750,300,0,1),(749,300,0,0),(750,None,0,None)])
def test_amount(amount,base,ice,hot):
    past = [dict(amount=base*10**8)]*5 if base else []
    assert points(dict(amount=amount*10**8),past)[5][1:]==[ice,hot]


@pytest.mark.parametrize("lu,ld,prev_u,prev_d,ice,hot",[
    (70,20,10,1,0,0),(72,21,24,7,1,0),(125,40,55,22,0,1),
    (126,41,20,10,2,1),(8,9,10,10,2,0),(8,8,10,10,0,0),
    (90,41,20,50,1,0),(90,60,20,50,1,0),(90,61,20,50,2,0),
    (90,23,20,12,0,0),(90,24,20,12,1,0),(90,24,20,6,2,0),
    (110,0,10,2,0,0),(111,0,80,3,0,2),(111,1,80,3,0,1),
    (140,1,80,3,0,1),(141,1,80,3,0,2),(141,142,80,3,2,2)])
def test_counts(lu,ld,prev_u,prev_d,ice,hot):
    assert points(dict(lu=lu,ld=ld),[dict(lu=prev_u,ld=prev_d)]*5)[1][1:]==[ice,hot]


def test_missing_counts_or_history():
    assert points(dict(lu=111),[])[1][1:] == [None,None]
    assert points(dict(lu=141,ld=61),[])[1][1:] == [2,2]
    assert points(dict(lu=34,ld=35),[])[1][1:] == [2,0]
    assert points(dict(lu=80,ld=35),[])[1][1:] == [None,0]
    assert points(dict(lu=100,ld=24),[dict(ld=n) for n in (2,4,6,8,10)])[1][1] == 2


@pytest.mark.parametrize("wind,ice,hot", [
    (None,None,None), (-3.0001,2,0), (-3,1,0), (-1.5001,1,0), (-1.5,0,0),
    (0,0,0), (2.5,0,0), (2.5001,0,1), (5,0,1), (5.0001,0,2),
])
def test_wind(wind, ice, hot):
    assert points(dict(wind=wind), [])[3][1:] == [ice, hot]


def test_partial_and_edges():
    r=points(dict(up=4200,down=4500,height=7,y1=-1,wind=3.9,dd=15,
                  cap=dict(n=20,avg=3.7,pos=12,neg=8)),[])
    assert [a[1:] for a in r]==[[1,1],[None,None],[None,None],[0,1],[1,0],
                                 [None,None],[0,0],[1,None],[0,1],[None,None]]
    r=points(dict(height=3,y1=-1,y2=5.3,wind=-3,amount=750*10**8),[dict(amount=1)]*4)
    assert r[3][1:]==[1,0] and r[5][1:]==[0,None]
    assert r[6][1:]==[1,0] and r[7][1:]==[1,1]


def test_storage(tmp_path):
    save(tmp_path,"2026-12-04",{"a":123,"b":456},"test")
    with pytest.raises(ValueError):
        save(tmp_path,"2026-12-04",{"a":0},"test")
    assert totals(tmp_path)=={"2026-12-04":579}


@pytest.mark.parametrize("v,cold,hot",[
    (-5,2,0),(-4.001,2,0),(-4,1,0),(-2.001,1,0),(-2,0,0),(3,0,0),(5,0,1),(5.001,0,2)])
def test_theme(v,cold,hot):
    top=[dict(name=str(i),strength=i,change=v+i) for i in [-1,0,1]]
    assert points(dict(theme=dict(top=top)),[])[9][1:] == [cold,hot]
    assert points(dict(theme=dict(top=top[:2])),[])[9][1:] == [None,None]


@pytest.mark.parametrize("v,count,cold,hot",[
    (-3,12,0,0),(-3.001,11,1,0),(-5,11,1,0),(-5.001,10,2,0),
    (3,12,0,0),(3.001,11,0,1),(5,11,0,1),(5.001,10,0,2)])
def test_capacity(v,count,cold,hot):
    p=count if v>0 else 20-count
    r=points(dict(cap=dict(n=20,avg=v,pos=p,neg=20-p),dd=0),[])
    assert r[8][1:]==[cold,hot] and r[4][1:]==[0,1]
    assert points({},[])[4][1:]==[None,None]


def test_interval_selection_and_date_check():
    from .theme_strength import select_top
    raw=[[str(801000+i),"题材",-i/10]+[0]*8+[i] for i in range(100)]
    zero={r[0]:0 for r in raw}
    closes=[zero]*9+[{r[0]:r[2] for r in raw}]
    top,matched=select_top(raw,closes)
    assert matched==10 and top[0]["strength"]==99 and top[0]["change"]==-9.9
    with pytest.raises(ValueError):
        select_top(raw,[zero]*10)
