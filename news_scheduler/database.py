import sqlite3
from contextlib import closing
from urllib.parse import urlsplit
from .config import ROOT, DB, FEEDS

STEPS = [ROOT / 'schema.sql', ROOT / 'migrations/002_indexes.sql']

def connect(path=DB):
    c = sqlite3.connect(path)
    c.execute("PRAGMA foreign_keys=ON")
    return c

def migrate(c, steps=STEPS):
    version = c.execute('PRAGMA user_version').fetchone()[0]
    if not 0 <= version <= len(steps):
        raise ValueError('Unsupported schema version')
    for step in steps[version:]:
        try:
            c.executescript(step.read_text(encoding='utf-8-sig'))
        except sqlite3.Error:
            c.rollback()
            raise

def init(path=DB):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as c, c:
        version = c.execute("PRAGMA user_version").fetchone()[0]
        if 0 < version < len(STEPS):
            backup = path.with_suffix(f".v{version}.bak")
            if not backup.exists():
                with closing(sqlite3.connect(backup)) as dest:
                    c.backup(dest)
        migrate(c)
        for name, url in FEEDS.items():
            c.execute("""INSERT INTO sources(name,feed_url,allowed_hosts,enabled)
                         VALUES(?,?,?,0) ON CONFLICT(feed_url) DO NOTHING""",
                      (name,url,urlsplit(url).hostname))
