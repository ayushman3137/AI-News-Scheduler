import logging
import sqlite3
import sys
import time
from contextlib import closing
from logging.handlers import RotatingFileHandler
from importlib.metadata import distribution
from pathlib import Path
import keyring
from .config import CFG, ROOT, DB, FEEDS
from .database import STEPS

def logger(folder=ROOT/'logs'):
    folder.mkdir(parents=True,exist_ok=True)
    log = logging.getLogger("news_scheduler")
    log.setLevel(logging.INFO)
    log.propagate = False
    if not log.handlers:
        handler = RotatingFileHandler(folder/'scheduler.log', maxBytes=CFG['log_bytes'],
                                      backupCount=CFG['log_backups'],encoding='utf-8')
        fmt = logging.Formatter('%(asctime)sZ %(levelname)s %(message)s')
        fmt.converter = time.gmtime
        handler.setFormatter(fmt)
        log.addHandler(handler)
    return log

def check_db(path):
    if not path.is_file():
        raise FileNotFoundError('Run init first')
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True)) as c:
        c.execute('PRAGMA foreign_keys=ON')
        objects = {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
        required = set('sources runs checks stories articles outbox items eligible_item recent article_story outbox_retry'.split())
        if not required <= objects or c.execute('PRAGMA user_version').fetchone()!=(len(STEPS),):
            raise RuntimeError('Schema mismatch')
        if c.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or c.execute('PRAGMA foreign_key_check').fetchall():
            raise RuntimeError('Database corruption')
        if not set(FEEDS.values()) <= {r[0] for r in c.execute("SELECT feed_url FROM sources")}:
            raise RuntimeError('Missing feeds')
        try:
            c.execute('BEGIN IMMEDIATE')
            c.execute('UPDATE sources SET enabled=enabled WHERE id=(SELECT min(id) FROM sources)')
        finally:
            c.rollback()
        return c.execute("SELECT count(*),sum(enabled) FROM sources").fetchone()

def doctor():
    if sys.version_info[:2] != (3,13) or sys.prefix == sys.base_prefix:
        raise RuntimeError('Use Python 3.13 venv')
    for name in (ROOT/'requirements.txt').read_text(encoding='utf-8-sig').splitlines():
        pkg = distribution(name.split("==")[0])
        if not Path(pkg.locate_file('')).resolve().is_relative_to(Path(sys.prefix).resolve()):
            raise RuntimeError('Nonlocal dependency')
        print(name,pkg.version)
    print(sys.version.split()[0],sys.prefix,'SQLite',sqlite3.sqlite_version)
    print('Schema v2 integrity, FK and rollback write OK. Sources/enabled:',check_db(DB))
    print(CFG['timezone'],keyring.get_keyring().name,'Gmail handoff enabled' if CFG['delivery_enabled'] else 'delivery OFF')
