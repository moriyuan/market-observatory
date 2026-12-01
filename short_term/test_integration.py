from xml.etree import ElementTree

from fastapi.testclient import TestClient

from .api import Dashboard
from .app import create_app
from .live_broadcast import BroadcastService
from .terminal import RefreshEngine


def test_standalone_dashboard(tmp_path, monkeypatch):
    monkeypatch.setenv('SHORT_TERM_DATA_DIR', str(tmp_path))
    # Keep upstream calls out of this startup / navigation / persistence test.
    def wait_for_shutdown(self):
        self.stop.wait()

    monkeypatch.setattr(Dashboard, 'track', wait_for_shutdown)
    monkeypatch.setattr(RefreshEngine, 'schedule', wait_for_shutdown)
    monkeypatch.setattr(BroadcastService, 'schedule', wait_for_shutdown)
    with TestClient(create_app(), base_url='http://localhost') as client:
        page = client.get('/')
        assert page.url.path == '/api/short-term/'
        assert page.status_code == 200 and '短线观察台' in page.text
        assert '__REFRESH_TOKEN__' not in page.text
        auction = client.get('/api/short-term/auction?demo=true&view=result')
        assert auction.status_code == 200
        for response, expected in (
            (page, [('盘中全景', '', 'page'), ('竞价观察', './auction', None), ('复盘', './review', None)]),
            (auction, [('盘中全景', './', None), ('竞价观察', '', 'page'), ('复盘', './review', None)]),
            (client.get('/api/short-term/review'), [('盘中全景', './', None), ('竞价观察', './auction', None), ('复盘', '', 'page')]),
        ):
            start = response.text.index('<nav class="observatory-nav"')
            end = response.text.index('</nav>', start) + len('</nav>')
            nav = ElementTree.fromstring(response.text[start:end])
            assert [(a.text, a.get('href'), a.get('aria-current')) for a in nav] == expected
        assert client.get('/api/short-term/live').json()['data']['noData']
        assert client.get('/api/short-term/status').json()['automatic']['interval_seconds'] == 60
        for resource in ('cores', 'storage', 'broadcast'):
            assert client.get('/api/short-term/' + resource).status_code == 200
        assert client.post('/api/short-term/cores', json={'action':'remove','codes':['600001']}).status_code == 403
        assert client.get('/', headers={'Host':'invalid.example'}).status_code == 400
        assert (tmp_path / 'refresh-history.sqlite3').is_file()
        assert not (tmp_path / 'market.sqlite3').exists()
