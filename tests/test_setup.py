import sqlite3
import shutil
from contextlib import closing
import logging
import pytest
import httpx
from news_scheduler import feeds
from news_scheduler.config import ROOT, load, FEEDS
from news_scheduler.database import init, connect, migrate, STEPS
from news_scheduler.health import check_db, logger

def test_upgrade(tmp_path):
    path = tmp_path/'news.sqlite3'
    with closing(connect(path)) as c, c:
        migrate(c, STEPS[:1])
        c.execute("INSERT INTO sources(name,feed_url,allowed_hosts) VALUES('custom','https://example.org','example.org')")
    init(path)
    init(path)
    assert check_db(path)==(len(FEEDS)+1,1)
    with closing(connect(path.with_suffix('.v1.bak'))) as old:
        assert old.execute('pragma user_version').fetchone()==(1,)
        assert old.execute('select name from sources').fetchone()==('custom',)

def test_rollback(tmp_path):
    step = tmp_path/'bad.sql'
    step.write_text('BEGIN; CREATE TABLE trial(i); INVALID;')
    with closing(connect(':memory:')) as c:
        with pytest.raises(sqlite3.Error):
            migrate(c,[step])
        assert not c.execute("select name from sqlite_master").fetchall()

def test_future():
    with closing(connect(':memory:')) as c:
        c.execute('pragma user_version=99')
        with pytest.raises(ValueError):
            migrate(c)

def test_absent(tmp_path):
    path = tmp_path/'absent'
    with pytest.raises(FileNotFoundError):
        check_db(path)
    assert not path.exists()

def test_broken_schema(tmp_path):
    path = tmp_path/'test.db'
    init(path)
    with closing(connect(path)) as c:
        c.execute("DROP TRIGGER eligible_item")
    with pytest.raises(RuntimeError):
        check_db(path)

def test_reject_live(tmp_path):
    shutil.copytree(ROOT/'config',tmp_path/'config')
    path=tmp_path/'config/settings.toml'
    path.write_text(path.read_text(encoding='utf-8-sig').replace('gmail-self','unknown').replace('= false','= true'))
    with pytest.raises(ValueError):
        load(path.parent)

def test_log_rotation(tmp_path):
    log=logger(tmp_path)
    handler=log.handlers[0]
    try:
        handler.maxBytes=70
        log.info('setup started')
        log.info('setup complete')
        assert (tmp_path/'scheduler.log.1').exists()
        assert 'setup complete' in (tmp_path/'scheduler.log').read_text()
    finally:
        log.removeHandler(handler)
        handler.close()

@pytest.mark.parametrize('status,count',[(200,1),(403,0),(503,0)])
def test_probe(monkeypatch,status,count):
    url='https://example.org'
    response=httpx.Response(status,request=httpx.Request('GET',url),text='<rss><channel><item><title>X</title><link>https://example.org/a</link></item></channel></rss>')
    monkeypatch.setattr(httpx,'get',lambda *a,**kw:response)
    assert feeds.probe(('Example',url))[1]==count
