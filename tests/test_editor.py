import json
from contextlib import closing
import pytest
from news_scheduler.ai import Encoder, TARGETS, OFFTOPIC, rank, duplicate, summarize
from news_scheduler.editor import process
from news_scheduler.database import init, connect

@pytest.fixture(scope='module')
def ai():
    return Encoder()

@pytest.mark.parametrize('a,b,expected',[
 ('Kali Linux 2026.4 released with five new tools','Kali Linux 2026.4 launches with 5 new tools',True),
 ('Microsoft launches Copilot for Excel users','Microsoft rolls out Copilot to Excel users',True),
 ('Acme Cloud releases version 2.1','Acme Cloud releases version 2.2',False),
 ('AWS reports service outage','AWS service restored after outage',False),
 ('Adobe launches new cloud application','Adobe pricing changes for new cloud application',False),
 ('Coinbase confirms a software exploit','Kali Linux releases new developer tools',False)])
def test_match(ai,a,b,expected):
    x,y=ai([a,b])
    assert duplicate(a,b,float(x@y))==expected, float(x@y)

@pytest.mark.parametrize('headline,expected',[
 ('Enterprise SaaS platform announces new subscription pricing','relevant'),
 ('Cloud service outage impacts enterprise users','relevant'),
 ('Kali Linux releases new software update','relevant'),
 ('Sponsored software app giveaway','excluded'),
 ('Basketball championship results and sports highlights','excluded'),
 ('How to set up a Windows laptop','excluded')])
def test_relevance(ai,headline,expected):
    assert rank(headline,'',ai([headline])[0],ai(TARGETS+OFFTOPIC),1200)[1]==expected

def test_freshness(ai):
    title='Cloud platform software update'
    vec=ai([title])[0]
    anchors=ai(TARGETS+OFFTOPIC)
    assert rank(title,'',vec,anchors,0)[0]>rank(title,'',vec,anchors,86399)[0]

def test_attribution(ai):
    sentences=['Acme confirmed that a service outage interrupted cloud applications.',
               'The company says it restored service for all affected customers.']
    assert summarize('Acme cloud outage',sentences,ai)==' '.join(sentences)
    with pytest.raises(ValueError):
        summarize('unverified',[],ai)

def test_replay(ai,tmp_path):
    db=tmp_path/'test.db'
    init(db)
    now=200000
    titles=['Kali Linux 2026.4 released with five new tools','Kali Linux 2026.4 launches with 5 new tools','Kali Linux 2026.5 released with five new tools','Windows cloud outage','Stale software release']
    with closing(connect(db)) as c,c:
        for i,title in enumerate(titles):
            c.execute("insert into articles(source_id,url,title,published,time_evidence,seen,verdict) values(?,?,?,?,?,?, 'held')",
                      (i+1,'https://example.org/'+str(i),title,now-86400 if i==4 else now-50+i,'test',now))
    def reader(row):
        if row['title']==titles[3]:
            raise ValueError('no verified article')
        return [row['title']+'.']
    for _ in range(2):
        assert process(db,now,reader,ai)==2
        report=json.loads((tmp_path/'ranked.json').read_text())
        assert len(report['ranked'])==2
        assert {r['decision'] for r in report['other']}=={'duplicate','unverified'}
        with closing(connect(db)) as c:
            assert c.execute('select count(*) from stories').fetchone()==(2,)
            assert c.execute('select count(distinct story_id) from articles where id in (1,2)').fetchone()==(1,)
            assert c.execute("select count(*) from articles where verdict='held'").fetchone()==(2,)
            assert c.execute('select count(*) from outbox').fetchone()==(0,)

@pytest.mark.parametrize('product',['Acme','Vector','Orchid','Skyline','Northwind','Maple','Evergreen','Meridian'])
def test_syndication(ai,product):
    a=f'{product} Cloud launches enterprise software for developers'
    b=f'{product} Cloud releases enterprise software for developers'
    x,y=ai([a,b])
    assert duplicate(a,b,float(x@y))

@pytest.mark.parametrize('action',['announces merger','starts rollback'])
def test_material_change(action):
    assert not duplicate('Acme Cloud launches new enterprise platform','Acme Cloud '+action+' for new enterprise platform',.99)

def test_html():
    from news_scheduler.digest import render
    html=render({'as_of':10000,'ranked':[dict(title='<script>',summary='A & B',url='https://example.org/a',source='test',published='2026-12-26T09:30:00+05:30',score=60)]})
    assert '<script>' not in html and 'A &amp; B' in html and 'href="https://example.org/a"' in html
