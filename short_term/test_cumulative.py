from datetime import datetime, timedelta
from contextlib import closing
import sqlite3

from . import terminal
from .wind_core import WindStore


def test_old_snapshot_remains_readable_after_restart(tmp_path, monkeypatch):
    today = terminal.now()
    past = today - timedelta(days=240)
    day = past.date().isoformat()
    db = tmp_path / 'history.sqlite3'
    monkeypatch.setattr(terminal, 'now', lambda: past)
    view = {'date': day, 'stocks': []}
    terminal.SnapshotArchive(db).save(day, 'scheduled', past.isoformat(), {}, view, {})
    monkeypatch.setattr(terminal, 'now', lambda: today)
    archive = terminal.SnapshotArchive(db)
    assert archive.latest_day(today.date().isoformat()) == day
    assert archive.restore(day) == (view, {})
    assert archive.stats()['retention'] == 'cumulative'
    assert archive.restore('invalid') == (None, {})


def test_new_core_list_preserves_previous_seasons(tmp_path):
    path = tmp_path / 'wind.sqlite3'
    store = WindStore(path)
    today = terminal.now().date()
    for day in (today-timedelta(days=240), today):
        store.accept('wind', dict(day=day.isoformat(), rows=[dict(code='600001', name='样本')],
                                  total=1, verified=True, complete=True))
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT COUNT(DISTINCT day) FROM snapshots').fetchone() == (2,)
