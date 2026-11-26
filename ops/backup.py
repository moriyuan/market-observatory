"""Online backups of the standalone dashboard. Run from the dedicated systemd unit."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

DATA = Path('/var/lib/short-term-dashboard')
STATE = Path('/var/lib/short-term-backup')
CACHE = Path('/var/cache/short-term-backup')
REPO = str(STATE / 'repo')
REQUIRED = {'broadcast-original.sqlite3', 'wind-core.sqlite3', 'core-quotes.sqlite3', 'refresh-history.sqlite3'}


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024**2), b''):
            h.update(block)
    return h.hexdigest()


def check_db(path):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        if db.execute('PRAGMA quick_check').fetchall() != [('ok',)]:
            raise RuntimeError(f'{path.name}: integrity check failed')


def verify(directory):
    manifest = json.loads((directory / 'manifest.json').read_text())
    names = {p.name for p in directory.glob('*.sqlite3')}
    if not REQUIRED <= names or names != set(manifest['files']):
        raise ValueError('Incomplete restore')
    for name in sorted(names):
        path = directory / name
        if path.is_symlink() or digest(path) != manifest['files'][name]:
            raise ValueError(f'Checksum mismatch: {name}')
        check_db(path)
    print('Verified databases:', ', '.join(sorted(names)), flush=True)


def backup():
    paths = sorted(DATA.glob('*.sqlite3'))
    if not REQUIRED <= {p.name for p in paths} or any(p.is_symlink() for p in paths):
        raise RuntimeError('Missing or unexpected source database')
    size = sum(p.stat().st_size for p in DATA.iterdir() if p.name.endswith(('.sqlite3', '-wal')))
    for mount in [CACHE] + ([Path('/mnt/c')] if Path('/mnt/c').is_mount() else []):
        if shutil.disk_usage(mount).free < 2 * size + 5 * 1024**3:
            raise OSError('Insufficient space for a safe backup')
    # Remove only incomplete staging directories left by an interrupted backup.
    for stale in CACHE.glob('snapshot-*'):
        if stale.is_dir() and not stale.is_symlink():
            shutil.rmtree(stale)
    with tempfile.TemporaryDirectory(prefix='snapshot-', dir=CACHE) as tmp:
        directory = Path(tmp)
        started = datetime.now(timezone.utc)
        files = {}
        for src in paths:
            target = directory / src.name
            with closing(sqlite3.connect(src.as_uri() + '?mode=ro', uri=True, timeout=3)) as live:
                with closing(sqlite3.connect(target)) as copy:
                    live.backup(copy, pages=256, sleep=0.1)
                    copy.execute('PRAGMA journal_mode=DELETE')
            check_db(target)
            files[src.name] = digest(target)
        manifest = dict(started=started.isoformat(), finished=datetime.now(timezone.utc).isoformat(), files=files)
        (directory / 'manifest.json').write_text(json.dumps(manifest, indent=2))
        archive = 'dashboard-' + started.strftime('%Y%m%dT%H%M%SZ')
        subprocess.run(['borg', 'create', '--compression', 'lz4', REPO + '::' + archive,
                        'manifest.json', *files], cwd=directory, check=True)
    subprocess.run(['borg','prune','--glob-archives','dashboard-*','--keep-hourly','24',
                    '--keep-daily','14','--keep-weekly','8','--keep-monthly','12', REPO], check=True)
    last = STATE / 'last-check'
    if not last.exists() or time.time() - last.stat().st_mtime >= 7*86400:
        subprocess.run(['borg','check','--archives-only','--last','1',REPO], check=True)
        subprocess.run(['borg','compact',REPO], check=True)
        last.touch()
    status = STATE / 'last-success.tmp'
    status.write_text(json.dumps(dict(archive=archive, **manifest)))
    status.replace(STATE / 'last-success.json')
    print('Backup completed:', archive, flush=True)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == 'verify':
        verify(Path(sys.argv[2]).resolve())
    elif len(sys.argv) == 1:
        backup()
    else:
        raise SystemExit('usage: backup.py [verify RESTORED_DIRECTORY]')
