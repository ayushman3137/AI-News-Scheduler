from contextlib import closing
from datetime import datetime
from news_scheduler.delivery import prepare, transition, ZONE
from news_scheduler.database import connect, init
from bs4 import BeautifulSoup

def test_36_editions(tmp_path):
    path=tmp_path/'pilot.db'
    init(path)
    with closing(connect(path)) as c:
        for i in range(36):
            slot=1798360200+i*7200
            rows=[]
            with c:
                for j in (3,6,2,1,4,5,7):
                    k=i*7+j
                    url=f'https://example.org/story/{k}'
                    c.execute('insert into stories values(?,?,?)',(k,str(k),slot))
                    c.execute("insert into articles values(?,1,?,?,?,?,'time','test summary',?,'eligible',null)",(k,k,url,str(k),slot-300,slot))
                    rows.append(dict(source='Example',url=url,title=str(k),published=datetime.fromtimestamp(slot-300,ZONE).isoformat(),score=j,summary='test summary'))
            def fixture(path,now):
                return 'complete',rows+[rows[-1]],{}
            msg=prepare(path,slot,fixture)
            assert [a['score'] for a in msg['stories']]==[7,6,5,4,3]
            doc=BeautifulSoup(msg['html'],'html.parser')
            assert [a['href'] for a in doc.select('h3 a')]==[a['url'] for a in msg['stories']]
            assert msg['html'].count('test summary')==5
            transition(c,slot,'claim',now=slot)
            transition(c,slot,'delivered',f'test{i}',slot+90)
            assert prepare(path,slot,fixture)['action']=='skip'
        assert c.execute('select count(*),count(distinct story_id) from items').fetchone()==(180,180)
        assert c.execute("select count(*) from outbox where status='delivered'").fetchone()==(36,)
        assert c.execute('pragma integrity_check').fetchone()==('ok',)
