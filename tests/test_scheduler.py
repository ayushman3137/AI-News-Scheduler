import pytest
import sqlite3, feedparser
from dateutil.parser import parse
from bs4 import BeautifulSoup
from zoneinfo import ZoneInfo
from news_scheduler.database import init, connect, FEEDS

@pytest.fixture
def db(tmp_path):
    path = tmp_path/'test.db'
    init(path)
    init(path)
    c = connect(path)
    c.executescript("""
    INSERT INTO stories VALUES(1,'event',1);
    INSERT INTO runs(slot,started,state) VALUES(100000,100000,'ready'),(107200,107200,'ready');
    INSERT INTO outbox(slot,send_key,payload,status) VALUES(100000,'a',X'01','pending'),(107200,'b',X'02','pending');
    """)
    yield c
    c.close()

def article(c, stamp, verdict='eligible'):
    c.execute("INSERT INTO articles VALUES(1,1,1,'url','title',?,'evidence','summary',1,?,NULL)",(stamp,verdict))

def test_repeat_setup(db):
    assert db.execute('SELECT count(*),sum(enabled) FROM sources').fetchone()==(len(FEEDS),0)

@pytest.mark.parametrize('stamp',[13600,13599,100001])
def test_reject(db,stamp):
    article(db,stamp)
    with pytest.raises(sqlite3.IntegrityError,match='ineligible'):
        db.execute('INSERT INTO items VALUES(100000,1,1,1)')

@pytest.mark.parametrize('stamp',[13601,100000])
def test_accept(db,stamp):
    article(db,stamp)
    db.execute('INSERT INTO items VALUES(100000,1,1,1)')

def test_duplicate(db):
    article(db,99999)
    db.execute('INSERT INTO items VALUES(100000,1,1,1)')
    with pytest.raises(sqlite3.IntegrityError,match='UNIQUE'):
        db.execute('INSERT INTO items VALUES(107200,1,1,1)')

def test_missing_time(db):
    with pytest.raises(sqlite3.IntegrityError):
        article(db,None)

def test_held(db):
    article(db,99999,'held')
    with pytest.raises(sqlite3.IntegrityError):
        db.execute('INSERT INTO items VALUES(100000,1,1,1)')

def test_foreign_key(db):
    with pytest.raises(sqlite3.IntegrityError,match='FOREIGN KEY'):
        db.execute("INSERT INTO checks VALUES(100000,999,'ok',0,NULL)")

def test_ist():
    assert parse('2026-12-27T00:00:00Z').astimezone(ZoneInfo('Asia/Kolkata')).strftime('%H:%M')=='05:30'

def test_parsers():
    entry=feedparser.parse('<rss><channel><item><title>Test</title></item></channel></rss>').entries[0]
    assert entry.title==BeautifulSoup('<h1>Test</h1>','html.parser').h1.text
