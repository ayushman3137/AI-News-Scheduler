import json
import sqlite3
from contextlib import closing
import httpx
import pytest
from news_scheduler import collector as mod
from news_scheduler.database import init

URL='https://example.org/news/one'
HOSTS={'example.org'}
DATE='2026-12-26T10:00:00-05:00'
NOW=mod.stamp('2026-12-26T16:00:00Z')
HTML=f'<h1>Linux update</h1><meta property="article:published_time" content="{DATE}">'.encode()

@pytest.mark.parametrize('age,expected',[(0,True),(86399,True),(86400,False),(-1,False)])
def test_window(age,expected):
    assert mod.recent(NOW-age,NOW)==expected

@pytest.mark.parametrize('raw',['','2026-12-26','2026-12-26T10:00:00'])
def test_incomplete(raw):
    with pytest.raises(ValueError):
        mod.stamp(raw)

@pytest.mark.parametrize('url',['http://example.org/a','https://other.org/a','https://user@example.org/a','https://example.org/','https://example.org:444/a'])
def test_unsafe(url):
    with pytest.raises(ValueError):
        mod.clean(url,HOSTS)

def test_canonical():
    assert mod.clean(URL+'?utm_source=rss&id=3#x',HOSTS)==URL+'?id=3'
    body=HTML+b'<link rel="canonical" href="/story">'
    assert mod.page(body,URL,HOSTS,'Sat, 26 Dec 2026 15:00:00 GMT',NOW)[0]=='https://example.org/story'

def test_no_modified_fallback():
    with pytest.raises(ValueError):
        mod.page(HTML.replace(b'published_time',b'modified_time'),URL,HOSTS,DATE,NOW)

def test_conflict():
    with pytest.raises(ValueError):
        mod.page(HTML,URL,HOSTS,'2026-12-26T12:00:00Z',NOW)

def test_jsonld():
    body=b'<h1>A</h1><script type="application/ld+json">{"@graph":[{"@type":"NewsArticle","datePublished":"2026-12-26T15:00:00Z"}]}</script>'
    assert mod.page(body,URL,HOSTS,None,NOW)[2]==NOW-3600

def test_private(monkeypatch):
    monkeypatch.setattr(mod.socket,'getaddrinfo',lambda *args:[(0,0,0,0,('127.0.0.1',443))])
    with pytest.raises(ValueError,match='public'):
        mod.fetch(None,URL,HOSTS)

@pytest.mark.parametrize('mode',['oversize','redirect','retry'])
def test_http(monkeypatch,mode):
    monkeypatch.setattr(mod.socket,'getaddrinfo',lambda *args:[(0,0,0,0,('8.8.8.8',443))])
    calls=[]
    def handle(request):
        calls.append(request)
        if mode=='oversize':
            return httpx.Response(200,content=b'x'*2097153)
        if mode=='redirect':
            return httpx.Response(302,headers={'Location':'https://other.org/path'})
        if len(calls)==1:
            return httpx.Response(429,headers={'Retry-After':'0'})
        return httpx.Response(200,content=HTML)
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        if mode=='retry':
            assert mod.fetch(client,URL,HOSTS)[1]==HTML
            assert len(calls)==2
        else:
            with pytest.raises(ValueError):
                mod.fetch(client,URL,HOSTS)

def test_cached_and_unique(tmp_path,monkeypatch):
    path=tmp_path/'db'
    init(path)
    name='AWS News Blog'
    feed=mod.FEEDS[name]
    monkeypatch.setattr(mod,'FEEDS',{name:feed})
    def fake(client,url,hosts,headers=None):
        if url==feed:
            if headers:
                assert headers['If-None-Match']=='v1'
                return url,None,{}
            return url,b'<rss><channel><item><title>Linux update</title><link>https://aws.amazon.com/a</link></item></channel></rss>',{'etag':'v1'}
        return url,HTML,{}
    monkeypatch.setattr(mod,'fetch',fake)
    for i in [1,0]:
        assert mod.collect(path,NOW)==0
        report=json.loads((tmp_path/'collection.json').read_text())
        assert report['sources'][name]['inserted']==i
    with closing(sqlite3.connect(path)) as c:
        assert c.execute('select count(*),verdict from articles').fetchone()==(1,'held')
        assert c.execute('select count(*) from outbox').fetchone()==(0,)

@pytest.mark.parametrize('all_fail',[True,False])
def test_failure(tmp_path,monkeypatch,all_fail):
    path=tmp_path/'db'
    init(path)
    def fake(row,now,folder):
        if all_fail or row[1]=='AWS News Blog':
            raise httpx.ReadTimeout('offline')
        return [],{},None,None
    monkeypatch.setattr(mod,'source',fake)
    assert mod.collect(path,NOW)==(1 if all_fail else 2)

def test_unchanged_not_redirect(monkeypatch):
    monkeypatch.setattr(mod.socket,'getaddrinfo',lambda *args:[(0,0,0,0,('8.8.8.8',443))])
    with httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(304))) as client:
        assert mod.fetch(client,URL,HOSTS,{'If-None-Match':'v1'})[1] is None
