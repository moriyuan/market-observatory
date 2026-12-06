"""Minute dashboard routes and collection lifecycle."""
import asyncio
import hashlib
import secrets
import threading
from datetime import date

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, StreamingResponse

from .sources.base import SourceError
from .terminal import RefreshEngine, SnapshotArchive, build_page, encode, now
import json
import os
from pathlib import Path
from .full_pool_quotes import FullPoolQuotes
from .live_broadcast import BroadcastService
from .wind_core import WindService, WindStore
from .sector_compare import SectorCompare
from .index_compare import IndexCompare
from .pulse_service import PulseMonitor


class Dashboard:
    def __init__(self, root):
        root.mkdir(exist_ok=True, parents=True)
        from .review_store import ReviewStore
        self.review = ReviewStore(root)
        from .review_node_quotes import NodeQuotes
        self.node_quotes = NodeQuotes(self.review)
        self.archive = SnapshotArchive(root / 'refresh-history.sqlite3')
        self.engine = RefreshEngine(self.archive, {})
        self.sectors = SectorCompare(self.engine)
        self.indices = IndexCompare(self.engine)
        self.broadcast = BroadcastService(root / 'broadcast-original.sqlite3',verified_day=lambda: self.engine.verified_day)
        self.registry = WindStore(root / 'wind-core.sqlite3', root / 'recent-cores.sqlite3')
        self.recent = WindService(self.registry)
        self.quotes = FullPoolQuotes(root / 'core-quotes.sqlite3', self.registry)
        self.quotes.main_busy = lambda: self.engine.state()['job']['state'] == 'running'
        self.quotes.source.transport.main_busy = self.quotes.main_busy
        self.quotes.source.transport.gate = self.engine.source.transport
        self.recent.gate = self.engine.source.transport
        self.engine.source.fetch_ten_day_leaders = self.recent.ranking
        self.token = secrets.token_urlsafe(24)
        self.streams = threading.BoundedSemaphore(12)
        self.stop = threading.Event()
        self.pulse = PulseMonitor(self, root / 'pulse-events.sqlite3')
        jobs = (self.engine.schedule, self.broadcast.schedule, self.track, self.pulse.run)
        self.threads = [threading.Thread(target=job, daemon=True) for job in jobs]
        for thread in self.threads:
            thread.start()

    def view(self):
        return self.engine.data()['data']

    def track(self):
        while not self.stop.is_set():
            view = self.view()
            for service in (self.recent, self.quotes):
                try:
                    service.tick(view)
                except Exception as exc:
                    self.registry.put('scheduler_error', dict(at=now().isoformat(), error=type(exc).__name__))
            self.stop.wait(5)

    def close(self):
        self.stop.set()
        for service in (self.recent, self.broadcast, self.engine):
            service.stop.set()
        for thread in self.threads:
            thread.join(timeout=10)
        for service in (self.pulse, self.indices, self.sectors, self.broadcast, self.quotes, self.recent, self.engine):
            service.close()


def dashboard(request: Request):
    service = getattr(request.app.state, 'short_term', None)
    if service is None:
        raise HTTPException(503, '观察台采集服务未启动')
    return service


def authenticated_write(request: Request, app=Depends(dashboard)):
    if not secrets.compare_digest(request.headers.get('X-Preview-Token', '').encode(), app.token.encode()):
        raise HTTPException(403, '页面凭据已更新', headers={'X-Observatory-Token-Expired':'1'})
    return app


router = APIRouter(prefix='/api/short-term')


@router.get('/write-session')
def write_session(request: Request, app=Depends(dashboard)):
    # A same-origin script renews the same CSRF token initially delivered in the page.
    if request.headers.get('X-Observatory-Handshake') != '1' or request.headers.get('Sec-Fetch-Site') == 'cross-site':
        raise HTTPException(403, '需要来自当前观察台页面的请求')
    return Response(encode({'token':app.token}), media_type='application/json',
                    headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})


@router.get('/auction', response_class=HTMLResponse)
def opening_auction(request: Request, day: date | None = None, demo: bool = False):
    from .auction_page import payload, render
    data = payload((day or now().date()).isoformat(), demo, request.app.state.data_dir)
    return HTMLResponse(render(data), headers={'Cache-Control': 'no-store'})


@router.post('/auction/rules/replay')
def replay_auction_rules(request: Request, day: date, body: dict = Body(...), demo: bool = False):
    from .auction import validated_rules
    from .auction_page import replay
    try:
        if body.keys() - {'rules', 'compare_to'}:
            raise ValueError('未知试算字段')
        rules = validated_rules(body.get('rules'))
        compare_to = validated_rules(body['compare_to']) if 'compare_to' in body else None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return replay(day.isoformat(), demo, request.app.state.data_dir, rules, compare_to)


@router.get('/auction/status')
def auction_status(request: Request, response: Response, day: date | None = None):
    from .auction_recorder import archive_status
    clock = now()
    response.headers['Cache-Control'] = 'no-store'
    return archive_status(request.app.state.data_dir,(day or clock.date()).isoformat(),clock)


@router.get('/auction/data')
def auction_result_data(request: Request, response: Response, day: date):
    from .auction_page import payload
    response.headers['Cache-Control'] = 'no-store'
    return payload(day.isoformat(),False,request.app.state.data_dir)


@router.get('/auction/paths')
def auction_paths(request: Request, response: Response, day: date):
    from .auction_paths import read_path_observation
    response.headers['Cache-Control'] = 'no-store'
    return read_path_observation(request.app.state.data_dir, day.isoformat())


def archived_panorama(folder, day):
    from datetime import datetime
    from .clock import TZ

    record = json.loads((folder / (day + '.json')).read_text(encoding='utf-8'))
    if record['day'] != day:
        raise HTTPException(409, '历史全景日期不符')
    detail = folder / (day + '.detail.json')
    extra = json.loads(detail.read_text(encoding='utf-8')) if detail.exists() else {}
    stocks = []
    for row in record['stocks']:
        stamp = datetime.fromisoformat(day+'T'+row['time']).replace(tzinfo=TZ)
        stocks.append(dict(code=row['code'], name=row['name'], theme=row['theme'],
            boards=extra.get('tiers', {}).get(row['code'], row['boards']),
            limit_time=row['time'], limit_timestamp=int(stamp.timestamp()),
            quote={k:row.get(k) for k in ('price','amount','change','reason')}))
    market = record['market']
    return dict(date=day, capturedAt=day+'T15:00:00+08:00', source='盘后回补',
        history=True, hasMarketData=True, noData=False, sectionStatus={},
        market=dict(SZJS=market['up'], XDJS=market['down']),
        emotion=record['emotion'], riseFall=record['rise'], boards=record['boards'],
        stocks=stocks, ladderComplete=len(stocks)==market['limit_up'] and all(x['boards'] for x in stocks),
        drawdowns=[dict(code=c,name=n,drawdown=a,change=b) for c,n,a,b in record['draw'] or []],
        trends={x['code']:x for x in record['lines']+record['indices']},
        indexSource=record['indices'][0]['source'], messages=record['messages'],
        tenDay=extra.get('tenDay'))


@router.get('/', response_class=HTMLResponse)
def page(app=Depends(dashboard), day: date | None = None, live: bool = False):
    folder = app.review.path.parent / 'panorama'
    days = sorted(p.stem for p in folder.glob('????-??-??.json'))
    selected = day.isoformat() if day else None
    if selected and selected not in days:
        raise HTTPException(404, '该日期没有历史全景')
    view = app.view()
    if not selected and not live and days and now().weekday() >= 5 and not view.get('stocks'):
        selected = days[-1]
    if selected:
        view = archived_panorama(folder, selected)
    html = build_page(dict(view, historyDays=days)).replace(b'__REFRESH_TOKEN__', app.token.encode())
    if days:
        html = html.replace(b'</nav>', '<a href="./history">历史全景</a></nav>'.encode(), 1)
    return HTMLResponse(html,
                        headers={'Cache-Control': 'no-store'})


@router.get('/history', response_class=HTMLResponse)
def panorama_history(request: Request, day: date | None = None):
    from .navigation import with_navigation

    folder = request.app.state.data_dir / 'panorama'
    days = sorted(p.stem for p in folder.glob('????-??-??.json'))
    selected = day.isoformat() if day else (days[-1] if days else None)
    if selected not in days:
        raise HTTPException(404, '该日期没有历史全景')
    record = json.loads((folder / (selected + '.json')).read_text(encoding='utf-8'))
    if record['day'] != selected:
        raise HTTPException(409, '历史全景日期不符')
    data = json.dumps(dict(days=days, record=record), ensure_ascii=False).replace('<', r'\u003c')
    template = Path(__file__).with_name('panorama.html').read_text(encoding='utf-8')
    return HTMLResponse(with_navigation(template, 'history').replace('__PANORAMA__', data),
                        headers={'Cache-Control': 'no-store'})


@router.get('/status')
def status(app=Depends(dashboard)):
    return app.engine.state()


@router.get('/live')
def live(app=Depends(dashboard)):
    return app.engine.data()


@router.post('/sector-trends')
def sector_trends(day: date, codes: list[str] = Body(..., min_length=1, max_length=3),
                  app=Depends(authenticated_write)):
    try:
        return app.sectors.read(day.isoformat(), codes)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/index-trends')
def index_trends(day: date, symbols: list[str] = Body(..., min_length=1, max_length=2),
                 app=Depends(authenticated_write)):
    try:
        return app.indices.read(day.isoformat(), symbols)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get('/market-pulses')
def market_pulses(day: date, event: str | None = None, rev: int | None = None, app=Depends(dashboard)):
    return Response(encode(app.pulse.public(day.isoformat(),event,rev)),media_type="application/json",
                    headers={"Cache-Control":"no-store"})


@router.get('/storage')
def storage(app=Depends(dashboard)):
    last_backup = None
    marker = os.environ.get('SHORT_TERM_BACKUP_STATUS')
    if marker:
        try:
            last_backup = json.loads(Path(marker).read_text())['finished']
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return {**app.archive.stats(), 'maintenance': {'state': 'cumulative', 'retention_days': None},
            'last_backup_utc': last_backup}


@router.get('/cores')
def cores(request: Request,app=Depends(dashboard)):
    body=encode(app.recent.payload(app.view(),app.quotes))
    tag='"'+app.engine.instance+':'+hashlib.sha256(body).hexdigest()+'"'
    headers={'Cache-Control':'private, no-cache','ETag':tag}
    if request.headers.get('if-none-match')==tag:
        return Response(status_code=304,headers=headers)
    return Response(body,media_type='application/json',headers=headers)


@router.get('/cores/search')
def search(q: str, app=Depends(dashboard)):
    if not 1 <= len(q.strip()) <= 60:
        raise HTTPException(400, '请输入名称或代码')
    try:
        return {'rows': app.recent.search(q.strip(), app.view()['date'])}
    except (ValueError, SourceError):
        raise HTTPException(400, '证券身份暂未核验')


@router.get('/broadcast')
def broadcast(request: Request,day: date | None = None, app=Depends(dashboard)):
    app.broadcast.touch()
    selected=(day or now().date()).isoformat()
    tag=f'"{app.broadcast.instance}:{selected}:{app.broadcast.revision}"'
    if request.headers.get('if-none-match')==tag:
        return Response(status_code=304,headers={'Cache-Control':'private, no-cache','ETag':tag})
    data=app.broadcast.payload(selected)
    tag=f'"{data["instance"]}:{selected}:{data["revision"]}"'
    return Response(encode(data),media_type='application/json',headers={'Cache-Control':'private, no-cache','ETag':tag})


@router.get('/broadcast/events')
async def events(request: Request, day: date | None = None, cursor: str | None = None, app=Depends(dashboard)):
    if not app.streams.acquire(blocking=False):
        raise HTTPException(503, '直播订阅已满')
    app.broadcast.touch()
    async def stream():
        previous = request.headers.get('last-event-id') or cursor
        try:
            for _ in range(30):
                if app.stop.is_set():
                    break
                selected = (day or now().date()).isoformat()
                if previous != f'{app.broadcast.instance}:{selected}:{app.broadcast.revision}':
                    data = await asyncio.to_thread(app.broadcast.payload, selected)
                    previous = f'{data["instance"]}:{selected}:{data["revision"]}'
                    yield f'id: {previous}\nevent: broadcast\ndata: '.encode() + encode(data) + b'\n\n'
                else:
                    yield b': heartbeat\n\n'
                await asyncio.sleep(1)
        finally:
            app.streams.release()
    return StreamingResponse(stream(), media_type='text/event-stream',
                             headers={'Cache-Control':'no-store', 'X-Accel-Buffering':'no'})


@router.post('/refresh')
def refresh(response: Response, body: dict = Body(...), app=Depends(authenticated_write)):
    app.broadcast.request()
    app.recent.tick(app.view(), force=True)
    try:
        result = app.engine.request(body.get('selected'))
    except (TypeError, ValueError, SourceError):
        raise HTTPException(400, '股票代码无效')
    response.status_code = 202 if result['job']['state'] == 'running' else 200
    return result


@router.post('/cores')
def modify(body: dict, app=Depends(authenticated_write)):
    try:
        result = app.registry.mutate(body.get('action'), body.get('codes'), body.get('note',''), body.get('category',''))
        if body.get('action') in ('add','restore'):
            for code in result['changed']:
                app.recent.request_detail(code)
            app.quotes.tick(app.view())
        return result
    except (TypeError, ValueError, SourceError):
        raise HTTPException(400, '核心池变更无效')


@router.post('/cores/detail')
def detail(body: dict, app=Depends(authenticated_write)):
    try:
        return app.recent.request_detail(body.get('code'))
    except (TypeError, ValueError, SourceError):
        raise HTTPException(400, '股票代码无效')


@router.post('/tracking/select')
def select(body: dict, app=Depends(authenticated_write)):
    try:
        return app.quotes.prefer(body.get('code'), app.view())
    except (TypeError, ValueError, SourceError):
        raise HTTPException(400, '股票代码无效')
