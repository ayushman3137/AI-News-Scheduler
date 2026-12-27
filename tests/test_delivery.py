from news_scheduler.delivery import slot_for, prepare, transition, compose, ZONE
from news_scheduler.database import init, connect
from datetime import datetime
from contextlib import closing
import pytest

T=1798353000
@pytest.fixture
def db(tmp_path):
    path=tmp_path/'a.db'
    init(path)
    with closing(connect(path)) as c,c:
        c.execute("insert into stories values(1,'a',1)")
        c.execute("insert into articles values(1,1,1,'https://example.org/a','a',?,'time','words',1,'eligible',null)",(T-100,))
    return path

def sample(*args):
    r={'source':'test','url':'https://example.org/a','title':'a <script>','summary':'AI words','published':'2026-12-27T11:58:20+05:30','score':82}
    return 'complete',[r,r],{}

def test_days():
    assert len({slot_for(T+60*i) for i in range(1440)})==12
    assert slot_for(T-1)==T-7200
    assert datetime.fromtimestamp(T,ZONE).hour==12

def test_send(db):
    msg=prepare(db,T,sample)
    assert '1 new' in msg['subject'] and 'AI words' in msg['html'] and 'https://example.org/a' in msg['html']
    assert '<script>' not in msg['html']
    assert msg==prepare(db,T,sample)
    with closing(connect(db)) as c:
        transition(c,T,'claim',now=T)
        assert prepare(db,T,sample)['action']=='reconcile'
        with pytest.raises(ValueError):
            transition(c,T,'claim',now=T)
        transition(c,T,'accepted','abc',T)
        transition(c,T,'delivered','abc',T)
        assert prepare(db,T,sample)['action']=='skip'
        assert 'No new verified' in prepare(db,T+7200,sample)['html']

def test_failure(db):
    prepare(db,T,sample)
    with closing(connect(db)) as c:
        for i in (0,120,300):
            transition(c,T,'claim',now=T+i)
            transition(c,T,'retry',now=T+i)
            assert prepare(db,T+i,sample)['action']==('wait' if i<300 else 'skip')
        assert c.execute('select count(*) from items').fetchone()==(0,)

def test_busy(db):
    with closing(connect(db)) as c,c:
        c.execute("insert into runs(slot,started,state,lease_until) values(?,?,'running',?)",(T,T,T+5))
    assert prepare(db,T,sample)['action']=='busy'
    assert prepare(db,T+6,sample)['action']=='send'

def test_coverage():
    assert 'Partial coverage' in compose(T,'partial',[])['html']
    assert 'unknown' in compose(T,'failed',[])['html']
    assert 'No new verified' not in compose(T,'failed',[])['html']

def test_no_stale(db):
    prepare(db,T,sample)
    assert '1 new' in prepare(db,T+7200,sample)['subject']
    assert '0 new' in prepare(db,T+86400,sample)['subject']
