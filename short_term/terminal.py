import copy
import hashlib
import json
import math
import secrets
import sqlite3
import threading
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
from .sources.kaipanla import KaipanlaSource, code_value
from .sources.base import SourceError
from .clock import TZ
from .navigation import appearance_head, with_navigation
from .listing_market import listing_market
from .ten_day_source import PreviewSource
from .retention import cutoff_day
REFRESH_SECONDS = 60
LIMIT_GROUPS = range(1, 6)
POOL_FEEDS = {f'pool_{group}' for group in LIMIT_GROUPS}


def now():
    return datetime.now(TZ)


def stamp():
    return now().isoformat(timespec='milliseconds')


def encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'), sort_keys=True).encode()


def slim(data):
    return {k: v for k, v in data.items() if k != 'raw'}


def ladder_snapshot(feeds, previous_stocks):
    """Publish only this round's dated rows; completeness is a separate decision."""
    old_quotes = {s['code']: s.get('quote') or {} for s in previous_stocks}
    stocks, conflicts, missing, times = {}, set(), [], []
    for group in LIMIT_GROUPS:
        feed = feeds[f'pool_{group}']
        if not feed['ok']:
            missing.append('5板及以上' if group == 5 else f'{group}板')
            continue
        times.append(feed['received_at'])
        for row in feed['data']:
            code = row['code']
            if code in stocks:
                conflicts.add(code)
                continue
            old = old_quotes.get(code, {})
            q = {k:old.get(k) for k in ('reason', 'high', 'low', 'turnover')}
            q.update(source_time=None, detail_source_time=old.get('detail_source_time') or old.get('source_time'),
                     observed_at=feed['received_at'], price_basis='current_limit_pool')
            for key, index in (('price',21), ('change',22), ('amount',11)):
                try:
                    value = float(row['raw'][index])
                    valid = math.isfinite(value) and not (key == 'price' and value <= 0 or key == 'amount' and value < 0)
                    q[key] = value if valid else None
                except (ValueError, TypeError, IndexError, OverflowError):
                    q[key] = None
            stocks[code] = {**slim(row), 'quote':q}
    for code in conflicts:
        del stocks[code]
    issues = []
    if missing:
        issues.append('未取得' + '、'.join(missing) + '分组')
    if conflicts:
        issues.append(f'{len(conflicts)} 只股票跨组重复，已暂缓列入')
    emotion = feeds['emotion']['data'] if feeds['emotion']['ok'] else {}
    rise = feeds['riseFall']['data'] if feeds['riseFall']['ok'] else {}
    count = len(stocks)
    if emotion.get('limit_up') != count or rise.get('limit_up') != count:
        issues.append(f"名单 {count} 只，情绪统计 {emotion.get('limit_up', '—')} 只，涨跌统计 {rise.get('limit_up', '—')} 只")
    if max((s['boards'] for s in stocks.values()), default=0) != emotion.get('highest'):
        issues.append('最高板待核对')
    snapshot = {'ladderComplete':not issues, 'ladderIssues':issues}
    if times:
        snapshot.update(stocks=sorted(stocks.values(),key=lambda s:(s['limit_timestamp'],s['code'])),
                        ladderAsOf=max(times), ladderState='partial' if issues else 'complete')
    else:
        snapshot['ladderState'] = 'retained'
    return snapshot


def active_time(current):
    clock = current.strftime('%H:%M')
    return current.weekday() < 5 and ('09:30' <= clock <= '11:30' or '13:00' <= clock <= '15:00')


def has_market_data(view):
    # Successfully sampled empty lists are valid readings (e.g. zero drawdowns).
    statuses = view.get('sectionStatus') or {}
    return (any(view.get(name) for name in ('market', 'emotion', 'riseFall', 'stocks', 'boards', 'drawdowns', 'tenDay'))
            or any(statuses.get(name, {}).get('ok') or statuses.get(name, {}).get('last_success_at')
                   for name in ('boards', 'drawdowns')))


class SnapshotArchive:
    def __init__(self, path):
        self.path = Path(path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript('''PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS blobs (
                    sha TEXT PRIMARY KEY, codec TEXT NOT NULL, raw_bytes INTEGER NOT NULL, body BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS frames (
                    id INTEGER PRIMARY KEY, day TEXT NOT NULL, trigger TEXT NOT NULL,
                    started_at TEXT NOT NULL, finished_at TEXT NOT NULL,
                    view_hash TEXT NOT NULL REFERENCES blobs(sha), manifest TEXT NOT NULL, summary TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS frames_day ON frames(day,id);
            ''')

    @staticmethod
    def _blob(db, data):
        raw = encode(data)
        digest = hashlib.sha256(raw).hexdigest()
        db.execute('INSERT OR IGNORE INTO blobs VALUES(?,?,?,?)',
                   (digest, 'zlib-json-v1', len(raw), zlib.compress(raw, 6)))
        return digest

    def save(self, day, trigger, started_at, feeds, view, metrics):
        if not cutoff_day(now()) <= day <= now().date().isoformat():
            raise ValueError('实时采集快照的来源日期无效或过旧')
        # One atomic transaction per completed round. Partial UI updates stay in memory.
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            manifest = {}
            for name, feed in feeds.items():
                metadata = {k: v for k, v in feed.items() if k != 'data'}
                metadata['body_hash'] = self._blob(db, feed['data']) if feed.get('data') is not None else None
                manifest[name] = metadata
            view_hash = self._blob(db, view)
            summary = {'emotion': view.get('emotion'), 'riseFall': view.get('riseFall'),
                       'ladderComplete': view.get('ladderComplete'), 'metrics': metrics}
            cursor = db.execute('INSERT INTO frames(day,trigger,started_at,finished_at,view_hash,manifest,summary) '
                'VALUES(?,?,?,?,?,?,?)', (day, trigger, started_at, stamp(), view_hash,
                                         encode(manifest).decode(), encode(summary).decode()))
            return cursor.lastrowid

    def restore(self, day):
        try:
            parsed = date.fromisoformat(day)
        except (TypeError, ValueError):
            return None, {}
        if parsed.isoformat() != day or parsed > now().date():
            return None, {}
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            rows = db.execute('SELECT view_hash,manifest FROM frames WHERE day=? ORDER BY id DESC', (day,))
            def body(digest):
                blob = db.execute('SELECT codec,body FROM blobs WHERE sha=?', (digest,)).fetchone()
                if not blob or blob[0] != 'zlib-json-v1':
                    raise ValueError('Unsupported snapshot codec')
                raw = zlib.decompress(blob[1])
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise ValueError('Snapshot hash mismatch')
                return json.loads(raw)
            for row in rows:
                try:
                    feeds = json.loads(row[1])
                    for feed in feeds.values():
                        feed['data'] = body(feed['body_hash']) if feed['body_hash'] else None
                    view = body(row[0])
                    if not isinstance(view, dict) or view.get('date') != day:
                        continue
                    return view, feeds
                except (ValueError, TypeError, KeyError, AttributeError, zlib.error):
                    continue
            return None, {}

    def latest_day(self, cutoff):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            return db.execute('SELECT MAX(day) FROM frames WHERE day<=?', (cutoff,)).fetchone()[0]

    def stats(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            count, original, compressed = db.execute('SELECT COUNT(*),COALESCE(SUM(raw_bytes),0),'
                                                     'COALESCE(SUM(length(body)),0) FROM blobs').fetchone()
            frames = db.execute('SELECT COUNT(*) FROM frames').fetchone()[0]
        return {'frames': frames, 'unique_bodies': count, 'raw_bytes': original, 'compressed_bytes': compressed,
                'database_bytes': self.path.stat().st_size,
                'wal_bytes': Path(str(self.path) + '-wal').stat().st_size if Path(str(self.path) + '-wal').exists() else 0,
                'retention': 'cumulative', 'codec': 'zlib-json-v1'}


class RefreshEngine:
    def __init__(self, archive, seed, source=None):
        self.archive = archive
        self.source = source or PreviewSource(timeout=4)
        if hasattr(self.source, 'transport'):
            self.source.transport.retries = 1
        self.lock = threading.RLock()
        self.workers = ThreadPoolExecutor(max_workers=3, thread_name_prefix='preview-feed')
        self.runner = ThreadPoolExecutor(max_workers=1, thread_name_prefix='preview-refresh')
        today = now().date().isoformat()
        restored, latest_empty, feeds = None, None, {}
        candidate = archive.latest_day(today)
        while candidate:
            try:
                restored, recovered_feeds = archive.restore(candidate)
                if restored and has_market_data(restored):
                    if candidate == today:
                        feeds = recovered_feeds
                    break
                if restored and latest_empty is None:
                    latest_empty = restored
                restored = None
            except (ValueError, TypeError, KeyError, zlib.error):
                pass
            candidate = archive.latest_day((date.fromisoformat(candidate)-timedelta(days=1)).isoformat())
        valid_seed = cutoff_day(now()) <= seed.get('date', '') <= today
        self.latest = restored or (copy.deepcopy(seed) if valid_seed and has_market_data(seed) else latest_empty) or {
            'date': today, 'capturedAt': '', 'source': '暂无已归档行情，待获取',
            'noData': True, 'market': {}, 'emotion': {}, 'riseFall': {}, 'boards': [],
            'stocks': [], 'drawdowns': [], 'trends': {}, 'sectionStatus': {}, 'ladderComplete': False}
        self.feeds = feeds
        self.latest['hasMarketData'] = has_market_data(self.latest)
        if not self.latest['hasMarketData']:
            self.latest['noData'] = True
        self.instance = secrets.token_hex(12)
        self.revision = 1
        self.job = {'state': 'idle', 'completed': 0, 'total': 0, 'errors': []}
        self.last_started = -float('inf')
        self.selected = None
        self.verified_day = None if self.latest.get('noData') else self.latest.get('date')
        self.stop = threading.Event()
        self.last_slot = None
        self.day_probe = None
        self.last_probe = (None, -float('inf'))

    def close(self):
        self.stop.set()
        if hasattr(self.source, 'transport'):
            self.source.transport.stop = self.stop
        self.runner.shutdown(wait=True)
        self.workers.shutdown(wait=True)
        self.source.close()

    def state(self):
        with self.lock:
            current = now()
            day = current.date().isoformat()
            clock = current.strftime('%H:%M')
            phase = ('休市' if current.weekday() >= 5 else '盘前' if clock < '09:30'
                     else '盘中' if active_time(current) else '午休' if clock < '13:00' else '已收盘')
            if current.weekday()<5 and clock>='09:30' and self.verified_day != day:
                phase = '交易日待核验'
            result = {'instance': self.instance, 'revision': self.revision, 'job': copy.deepcopy(self.job),
                      'server_day': day, 'server_time': current.isoformat(), 'market_phase': phase,
                      'cooldown_seconds': max(0, round(10 - (time.monotonic() - self.last_started), 1)),
                      'automatic': {'interval_seconds': REFRESH_SECONDS, 'active': active_time(current)
                          and self.verified_day == day,
                          'pause_reason': '非交易时段' if not active_time(current) else '待核验交易日' if self.verified_day != day else None,
                          'scope': '交易时段每1分钟更新；新交易日自动核验，午休和收盘后暂停'}}
            if self.job['state'] == 'running':
                result['job']['elapsed_ms'] = round((time.monotonic() - self.last_started) * 1000)
            return result

    def data(self):
        with self.lock:
            revision, view = self.revision, copy.deepcopy(self.latest)
        # Classify the returned copy so previously recorded snapshots work without a migration.
        for stock in view.get('stocks', []):
            stock['listing_market'] = listing_market(stock.get('code'), view.get('date'))
        return {'instance': self.instance, 'revision': revision, 'data': view}

    def request(self, selected=None, trigger='manual'):
        if selected is not None:
            code_value(selected)
        with self.lock:
            if self.job['state'] == 'running':
                return {**self.state(), 'joined_existing_job': True}
            if time.monotonic() - self.last_started < 10:
                return {**self.state(), 'reused_recent_result': True}
            self.selected = selected
            self.last_started = time.monotonic()
            self.job = {'id': secrets.token_hex(6), 'state': 'running', 'phase': '获取概况与板块',
                        'started_at': stamp(), 'completed': 0, 'total': 5, 'errors': [],
                        'first_data_ms': None, 'core_ms': None, 'elapsed_ms': 0}
            self.runner.submit(self._run, trigger)
            return self.state()

    def _measure(self, name, fn, deadline):
        transport = getattr(self.source, 'transport', None)
        if transport:
            transport.set_deadline(deadline)
        start = time.monotonic()
        try:
            if start >= deadline:
                raise SourceError('已达到本轮 20 秒时间预算')
            data = fn()
            if name.startswith('quote_'):
                source_time = datetime.fromisoformat(data['source_time'])
                current = now()
                if (source_time-current).total_seconds() > 10:
                    raise SourceError('盘口时间超前')
                reference = current
                if '11:30' <= current.strftime('%H:%M') < '13:00':
                    reference = current.replace(hour=11, minute=30, second=0, microsecond=0)
                elif current.hour >= 15:
                    reference = current.replace(hour=15, minute=0, second=0, microsecond=0)
                # A legitimate post-close publication is not a future quote.
                if (reference-source_time).total_seconds() > 180:
                    raise SourceError('盘口价格时间过旧')
            received = data.get('observed_at') if name=='tenDay' and isinstance(data,dict) else None
            checked = stamp()
            return name, {'ok': True, 'data': data, 'checked_at': checked, 'received_at': received or checked,
                          'source_time': data.get('source_time') if isinstance(data, dict) else None,
                          'seconds': round(time.monotonic()-start, 3), 'cached': False}
        except Exception as exc:
            checked = stamp()
            return name, {'ok': False, 'data': None, 'checked_at': checked, 'received_at': checked,
                          'error': str(exc)[:240], 'seconds': round(time.monotonic()-start, 3), 'cached': False}
        finally:
            if transport:
                transport.set_deadline(None)

    def _view(self, feeds, previous, day, ladder=None):
        view = copy.deepcopy(previous) if previous.get('date') == day else {
            'date': day, 'market': {}, 'emotion': {}, 'riseFall': {}, 'boards': [], 'stocks': [],
            'drawdowns': [], 'trends': {}, 'source': '开盘啦公开接口'}
        mapping = {'emotion': 'emotion', 'market': 'market', 'riseFall': 'riseFall',
                   'boards': 'boards', 'drawdowns': 'drawdowns', 'tenDay': 'tenDay'}
        for name, key in mapping.items():
            feed = feeds.get(name, {})
            if not feed.get('ok'):
                continue
            data = feed['data']
            if name == 'market':
                data = data['values']
            elif name == 'drawdowns':
                data = data['rows']
            elif name == 'boards':
                data = [slim(r) for r in data]
            elif name == 'tenDay':
                data = copy.deepcopy(slim(data))
            else:
                data = slim(data)
            view[key] = data
        old_ten_quotes = {r['code']: r.get('quote') or {} for r in (previous.get('tenDay') or {}).get('rows', [])}
        if view.get('tenDay'):
            for row in view['tenDay'].get('rows', []):
                feed = feeds.get('quote_'+row['code'], {})
                if feed.get('ok'):
                    q = feed['data']
                    row['quote'] = {**slim(q), 'high': q['raw']['real'].get('high_px'),
                        'low': q['raw']['real'].get('low_px'), 'turnover': q['raw']['real'].get('turnover_ratio')}
                elif row['code'] in old_ten_quotes and previous.get('date') == day:
                    row['quote'] = old_ten_quotes[row['code']]
            ten_feed = feeds.get('tenDay', {})
            if ten_feed.get('ok'):
                view['tenDay']['observed_at'] = ten_feed['received_at']
        view.update(copy.deepcopy(ladder) if ladder is not None else
                    {'ladderState':'pending', 'ladderComplete':False, 'ladderIssues':[]})
        if not view.get('ladderAsOf'):
            view['ladderAsOf'] = max((s.get('quote', {}).get('observed_at') or '' for s in view['stocks']), default='') or None
        for row in view.get('stocks', []):
            feed = feeds.get('quote_'+row['code'], {})
            if feed.get('ok'):
                q = feed['data']
                # Prices remain consistent with the full ladder snapshot; details have their own timestamp.
                row['quote'].update(reason=q.get('reason'), high=q['raw']['real'].get('high_px'),
                    low=q['raw']['real'].get('low_px'), turnover=q['raw']['real'].get('turnover_ratio'),
                    detail_source_time=q['source_time'])
        trends = {name[6:]: f['data']['raw'] for name, f in feeds.items() if name.startswith('trend_') and f.get('ok')}
        view.setdefault('trends', {}).update(trends)
        statuses = view.setdefault('sectionStatus', {})
        for name in tuple(statuses):
            if name.startswith('pool_') and name not in POOL_FEEDS:
                del statuses[name]
        for name, feed in feeds.items():
            previous_status = statuses.get(name, {})
            item = {k:v for k,v in feed.items() if k != 'data'}
            if not feed.get('ok') and not item.get('last_success_at'):
                item['last_success_at'] = previous_status.get('last_success_at') or (
                    previous_status.get('received_at') if previous_status.get('ok') else None)
                item['source_time'] = previous_status.get('source_time')
            statuses[name] = item
        view['hasMarketData'] = has_market_data(view)
        if view['hasMarketData']:
            view['source'] = '开盘啦公开接口'
        view['capturedAt'] = stamp()
        view['mode'] = 'progressive_refresh'
        if all(isinstance(view.get(section, {}).get(key), (int, float)) for section, key in
               (('market', 'SZJS'), ('emotion', 'highest'), ('riseFall', 'break_rate'))):
            view.pop('noData', None)
        else:
            view['noData'] = True
        return view

    def _run(self, trigger):
        start = self.last_started
        deadline = start + 20
        day = now().date().isoformat()
        with self.lock:
            previous = copy.deepcopy(self.latest)
            old_feeds = copy.deepcopy(self.feeds) if previous.get('date') == day else {}
        feeds, futures = {}, {}
        ladder = None
        def submit(name, fn):
            futures[self.workers.submit(self._measure, name, fn, deadline)] = name
        source = self.source
        try:
            for name, fn in [('emotion', lambda: source.fetch_emotion(day)),
                             ('market', lambda: source.fetch_market_mood(day)),
                             ('riseFall', lambda: source.fetch_rise_fall(day)),
                             ('boards', lambda: source.fetch_strength_board(day, include_raw=True)),
                             ('drawdowns', lambda: source.fetch_drawdowns(day))]:
                submit(name, fn)
            for group in LIMIT_GROUPS:
                submit(f'pool_{group}', lambda group=group: source.fetch_limit_group(day, group))
            with self.lock:
                self.job['total'] += len(LIMIT_GROUPS)
            while futures:
                finished, _ = wait(futures, return_when=FIRST_COMPLETED)
                for future in finished:
                    name = futures.pop(future)
                    _, result = future.result()
                    if not result['ok'] and old_feeds.get(name, {}).get('data') is not None:
                        result.update(data=old_feeds[name]['data'], cached=True,
                                      last_success_at=old_feeds[name].get('last_success_at'),
                                      source_time=old_feeds[name].get('source_time'))
                    elif result['ok']:
                        result['last_success_at'] = result['received_at']
                    feeds[name] = result
                    with self.lock:
                        self.job['completed'] += 1
                        if not result['ok']:
                            self.job['errors'].append(f'{name}: {result["error"]}')
                        elif self.job['first_data_ms'] is None:
                            self.job['first_data_ms'] = round((time.monotonic()-start)*1000)
                    if name == 'tenDay' and result['ok']:
                        known = set(feeds) | set(futures.values())
                        for row in result['data']['rows']:
                            code = row['code']
                            if 'quote_'+code not in known:
                                submit('quote_'+code, lambda code=code: source.fetch_quote(code, day))
                                with self.lock:
                                    self.job['total'] += 1
                if ladder is None and 'emotion' in feeds and 'riseFall' in feeds and POOL_FEEDS.issubset(feeds):
                    ladder = ladder_snapshot(feeds, previous.get('stocks', []) if previous.get('date') == day else [])
                    rows = ladder.get('stocks', [])
                    with self.lock:
                        self.job['errors'].extend(ladder['ladderIssues'])
                    # Complete current prices already come from the bulk pool. Only core details need individual requests.
                    codes = [r['code'] for r in sorted(rows, key=lambda r: (-r['boards'],r['limit_timestamp']))[:4]]
                    if self.selected and self.selected in {r['code'] for r in rows} and self.selected not in codes:
                        codes.append(self.selected)
                    for code in codes:
                        submit('quote_'+code, lambda code=code: source.fetch_quote(code, day))
                    if hasattr(source, 'fetch_ten_day_leaders'):
                        submit('tenDay', lambda: source.fetch_ten_day_leaders(day))
                        with self.lock:
                            self.job['total'] += 1
                    with self.lock:
                        self.job['total'] += len(codes)
                        self.job['phase'] = '补充核心盘口与分时'
                if 'boards' in feeds and feeds['boards']['ok'] and not any(n.startswith('trend_') for n in feeds) and not any(n.startswith('trend_') for n in futures.values()):
                    # Queue trends after prices, keeping the ladder on the critical path.
                    if ladder is not None:
                        for row in feeds['boards']['data'][:3]:
                            submit('trend_'+row['code'], lambda code=row['code']: source.fetch_sector_trend(code, day))
                        with self.lock:
                            self.job['total'] += min(3, len(feeds['boards']['data']))
                if now().date().isoformat() != day:
                    raise SourceError('采集跨日，本轮不发布')
                current_view = self._view(feeds, previous, day, ladder)
                core_ready = current_view['ladderComplete'] and all(feeds.get(n, {}).get('ok') for n in ('emotion','market','riseFall','boards'))
                if core_ready:
                    with self.lock:
                        if self.job['core_ms'] is None:
                            self.job['core_ms'] = round((time.monotonic()-start)*1000)
                with self.lock:
                    if current_view['hasMarketData'] or not has_market_data(previous):
                        self.latest = current_view
                        self.revision += 1
            elapsed = round((time.monotonic()-start)*1000)
            with self.lock:
                metrics = {k:self.job[k] for k in ('first_data_ms','core_ms')}
                metrics['total_ms'] = elapsed
                view = copy.deepcopy(current_view)
                view['refreshMetrics'] = metrics
            revision = self.archive.save(day, trigger, self.job['started_at'], feeds, view, metrics)
            with self.lock:
                self.feeds = feeds
                if self.latest['date'] == day:
                    self.latest = view
                    self.latest['archiveRevision'] = revision
                self.revision += 1
                self.job.update(state='degraded' if self.job['errors'] else 'complete',
                                phase='更新完成', elapsed_ms=elapsed, metrics=metrics, archive_revision=revision)
                if view['ladderComplete']:
                    self.verified_day = day
        except Exception as exc:
            # Unfinished worker requests retain their deadline. Do not allow the next job to overlap them.
            if futures:
                wait(futures)
            with self.lock:
                self.job.update(state='failed', phase='更新失败，保留已显示数据',
                                elapsed_ms=round((time.monotonic()-start)*1000))
                self.job['errors'].append(str(exc)[:240])

    def _verify_day(self, day):
        transport = getattr(self.source, 'transport', None)
        try:
            if transport:
                transport.set_deadline(time.monotonic()+4)
            # This adapter verifies the response date. Holidays/stale sessions fail closed.
            self.source.fetch_emotion(day)
            with self.lock:
                if now().date().isoformat() == day:
                    self.verified_day = day
        except Exception:
            pass
        finally:
            if transport:
                transport.set_deadline(None)

    def schedule_tick(self, current=None):
        current = current or now()
        if not active_time(current):
            return
        day = current.date().isoformat()
        with self.lock:
            if self.verified_day != day:
                last_day, attempted = self.last_probe
                if self.job['state'] != 'running' and (self.day_probe is None or self.day_probe.done()) and (last_day != day or time.monotonic()-attempted >= 300):
                    self.last_probe = (day, time.monotonic())
                    self.day_probe = self.runner.submit(self._verify_day, day)
                return
            slot = day + '/' + str((current.hour*3600+current.minute*60)//REFRESH_SECONDS)
            if slot == self.last_slot:
                return
            self.request(trigger='scheduled')
            # One attempt per minute, including joined jobs and recent manual results.
            self.last_slot = slot

    def schedule(self):
        while not self.stop.wait(1):
            self.schedule_tick()


def build_page(seed):
    template = (ROOT/'terminal-template.html').read_text(encoding='utf-8')
    template = with_navigation(template, 'overview')
    reading_start = template.index('      <section class="kt-reading">')
    reading_end = template.index('      <section class="kt-panel kt-trend-panel">', reading_start)
    template = template[:reading_start] + (ROOT/'broadcast-card.html').read_text(encoding='utf-8') + '\n' + template[reading_end:]
    reading_start = template.index('function renderReading(){')
    reading_end = template.index('function renderTrend(){', reading_start)
    template = template[:reading_start] + 'function renderReading(){}' + '\n' + template[reading_end:]
    template = template.replace('</style>', (ROOT/'broadcast-card.css').read_text(encoding='utf-8')+'\n</style>', 1)
    template = template.replace('<h3>日内核心前排</h3><span>高度 / 时间优先</span></header>',
        '<h3>日内核心前排</h3><span data-core-scope>合并观察池</span></header>'
        '<div class="rc-tabs"><button data-core-tab="today" aria-pressed="true">今日前排</button>'
        '<button data-core-tab="recent" aria-pressed="false">近期前排核心 <b data-recent-count>—</b></button></div>'
        '<div data-recent-pane hidden></div>')
    template = template.replace('<tr><th>个股</th><th>身位</th>', '<tr data-core-head><th>个股</th><th>身位</th>')
    template = template.replace('<div class="kt-table-scroll"><table class="kt-table"><thead><tr data-core-head>',
        '<div class="kt-table-scroll" tabindex="0" role="region" aria-label="日内核心前排，可滚动查看全部个股"><table class="kt-table"><thead><tr data-core-head>')
    template = template.replace('<div class="kt-tape" data-tape>',
        '<div class="kt-tape" data-tape tabindex="0" role="region" aria-label="今日涨停时间流，可滚动查看全部个股">')
    template = template.replace('按时间查看先后顺序', '列表内滚动查看全部')
    core_start = template.index('function renderCore(){')
    core_end = template.index('function renderLadder(){', core_start)
    template = template[:core_start] + template[core_end:]
    template = template.replace('function renderLadder(){',
        (ROOT/'ten-day-core.js').read_text(encoding='utf-8')+'\nfunction renderLadder(){')
    detail_start = template.index('function renderDetail(){')
    detail_end = template.index('function renderLoss(){', detail_start)
    template = template[:detail_start] + (ROOT/'tracking-card.js').read_text(encoding='utf-8') + '\n' + template[detail_end:]
    template = template.replace('<script>\n(()=>{', '<script>'+ (ROOT/'tracking-model.js').read_text(encoding='utf-8') + '</script>\n<script>\n(()=>{', 1)
    template = template.replace('</style>', (ROOT/'tracking-card.css').read_text(encoding='utf-8')+'\n</style>', 1)
    template = template.replace("state.stock=button.dataset.stock;renderCore();renderLadder();renderTape();renderDetail();remember();", "trackSelect(button.dataset.stock);")
    template = template.replace('const D=JSON.parse', 'let D=JSON.parse')
    template = template.replace('const sorted=D.stocks', 'let sorted=D.stocks')
    template = template.replace('const counts={};', 'let counts={};')
    template = template.replace('const carriers=Object.entries', 'let carriers=Object.entries')
    template = template.replace('盘口来源时间 ', '盘口补充时间 ')
    template = template.replace("q?.source_time?.slice(11,19)", "(q?.detail_source_time||q?.source_time)?.slice(11,19)")
    template = template.replace(' · 涨停原因来自供应商', ' · 价格/成交额来自本轮涨停池；补充盘口单独计时')
    template = template.replace('当前页面为单次真实快照，不自动更新。', '交易时段每1分钟自动更新，也可手动后台刷新。')
    template = template.replace('本次预览不自动刷新', '交易时段每1分钟更新')
    template = template.replace('所有价格和涨幅均来自真实盘口', '价格、涨幅、成交额来自本轮涨停池，核心盘口与原因另行补充')
    template = template.replace('metrics();renderLoss();render();', '''
root.addEventListener('kpl-recent-ranking',event=>{
  const ranking=event.detail;
  if(ranking&&ranking.end===D.date){
    D.tenDay=ranking;D.sectionStatus=D.sectionStatus||{};
    D.sectionStatus.tenDay={ok:true,received_at:ranking.observed_at};renderCore();renderDetail();
  }
});
root.addEventListener('kpl-refresh-data',event=>{
  if(D.date!==event.detail.date){
    state.theme='全市场';
    state.search='';
    $('[data-board-search]').value='';
    $('.kt-tape-markets input[value="全部"]').checked=true;
  }
  D=event.detail;
  sorted=D.stocks.slice().sort((a,b)=>a.limit_timestamp-b.limit_timestamp||a.code.localeCompare(b.code));
  counts={};D.stocks.forEach(r=>counts[r.theme]=(counts[r.theme]||0)+1);
  carriers=Object.entries(counts).sort((a,b)=>b[1]-a[1]);
  // REQ-036: selection belongs to the complete tracking queue, not only the limit pool.
  $('[data-asof]').textContent=D.date+' '+D.capturedAt.slice(11,19);
  $('[data-session]').textContent=(D.capturedAt.slice(11,16)>='15:00'?'已收盘':'交易中')+' · 北京时间';
  $('[data-quality]').textContent=(D.ladderComplete?'涨停名单完整核验':'梯队本轮尚未完整核验')+' · '+D.boards.length+' 个板块';
  $('[data-footer]').textContent=marketLabel(D.source)+' · 本轮观察 '+D.capturedAt.slice(11,19)+' · 交易时段每1分钟更新';
  const names={market:'市场概况',emotion:'情绪强度',riseFall:'涨跌停',boards:'板块',drawdowns:'大幅回撤',tenDay:'10日榜'};
  const clock=t=>t?t.slice(11,19):'未提供';
  const times=Object.entries(D.sectionStatus||{}).map(([n,s])=>
    (names[n]||n)+' '+(s.ok?'成功':'未更新')+' · 检查 '+clock(s.checked_at||s.received_at)+
    ' · 上次成功 '+clock(s.last_success_at||(s.ok?s.received_at:null))+' · 行情时刻 '+clock(s.source_time)
  ).join('；');
  $('[data-source-note]').textContent=poolCaption()+'。涨停股价格、涨幅和成交额对应名单采样时刻，补充盘口单独计时。'+times;
  metrics();renderLoss();render();
});
metrics();renderLoss();render();''')
    # Load layout after all card styles so a single grid owns shared boundaries.
    template = template.replace('</style>', (ROOT/'terminal-layout.css').read_text(encoding='utf-8')+'\n</style>', 1)
    template = template.replace('/* INTRADAY_CHART */', (ROOT/'intraday-chart.js').read_text(encoding='utf-8'))
    template = template.replace('/* SECTOR_PICKER */', (ROOT/'sector-picker.js').read_text(encoding='utf-8'))
    template = template.replace('/* MARKET_PULSE */', (ROOT/'market-pulse.js').read_text(encoding='utf-8'))
    template = template.replace('</style>', (ROOT/'sector-picker.css').read_text(encoding='utf-8')+'\n</style>', 1)
    template = template.replace('</style>', (ROOT/'market-pulse.css').read_text(encoding='utf-8')+'\n</style>', 1)
    template = template.replace('__TODAY_DATA__', encode(seed).decode().replace('<','\\u003c'))
    # The standalone service is allowed to use same-origin APIs; the conversation fragment remains network-free.
    template = template.replace('<button data-notes>', '<span class="kt-refresh-status" data-refresh-status role="status">准备就绪</span>'
        '<button data-refresh>手动实时更新</button><button data-notes>')
    bridge = (ROOT/'refresh-bridge.js').read_text(encoding='utf-8')
    recent_css = (ROOT/'recent-core.css').read_text(encoding='utf-8')
    recent_js = (ROOT/'wind-ui.js').read_text(encoding='utf-8')
    if seed.get('history'):
        bridge = recent_js = ''
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>短线观察台</title><style>body{margin:0;background:var(--ui-base,#0a0e10)}'
            '#kpl-today [data-refresh]{background:var(--ui-active,#274d43);border-color:var(--ui-edge,#4f7e70);--kt-ink:var(--ui-accent,#ddf7ed);min-width:112px}'
            '#kpl-today .kt-refresh-status{--kt-ink:var(--ui-muted,#bed3ca);max-width:230px;white-space:normal}'
            '#kpl-today .kt-core-panel .kt-table-scroll{max-height:580px}'
            '#kpl-today .kt-tape{max-height:clamp(320px,calc(100vh - 340px),1050px)}'
            '#kpl-today .kt-core-panel .kt-table-scroll,#kpl-today .kt-tape{overflow-y:auto;'
            'scrollbar-width:auto;scrollbar-color:var(--ui-edge,#789295) var(--ui-raised,#10181c);scrollbar-gutter:stable;overscroll-behavior-y:contain}'
            '#kpl-today .kt-core-panel .kt-table-scroll::-webkit-scrollbar,#kpl-today .kt-tape::-webkit-scrollbar{width:12px}'
            '#kpl-today .kt-core-panel .kt-table-scroll::-webkit-scrollbar-track,#kpl-today .kt-tape::-webkit-scrollbar-track{background:var(--ui-raised,#10181c)}'
            '#kpl-today .kt-core-panel .kt-table-scroll::-webkit-scrollbar-thumb,#kpl-today .kt-tape::-webkit-scrollbar-thumb{background:var(--ui-edge,#789295);border:2px solid var(--ui-raised,#10181c);border-radius:8px;min-height:36px}'
            '#kpl-today .kt-core-panel .kt-table-scroll:focus-visible,#kpl-today .kt-tape:focus-visible{outline:2px solid var(--ui-accent,#8cd9c8);outline-offset:-2px}'
            '#kpl-today .kt-core-panel .kt-table button .kt-core-labels{--kt-ink:var(--ui-warm,#edc17b);white-space:normal}'
            '#kpl-today .kt-core-panel .kt-table{font-size:14px}'
            '#kpl-today .kt-core-panel .kt-table th{font-size:12px}'
            '#kpl-today .kt-core-panel .kt-table button span{font-size:12px;max-width:125px;overflow:hidden;text-overflow:ellipsis}'
            '#kpl-today .kt-core-panel .kt-panel-note{font-size:12px;line-height:1.7}'
            '#kpl-today .kt-core-panel strong{font-weight:600}'
            '@media(max-width:650px){body{padding:0}}'+recent_css+'</style>'+appearance_head()+'</head><body>' + template
            + '<script>' + (ROOT/'broadcast-card.js').read_text(encoding='utf-8') + '</script><script>' + bridge + '</script><script>'+recent_js+'</script></body></html>').encode()


