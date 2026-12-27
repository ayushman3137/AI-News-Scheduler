"""Rank recent stories without sending or reserving an edition."""
import json
import sqlite3
from .digest import render
import hashlib
import re
import time
from contextlib import closing
from datetime import datetime
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo
import httpx
from bs4 import BeautifulSoup
from .ai import Encoder, TARGETS, OFFTOPIC, summarize, duplicate, rank
from .collector import fetch, page, EXTRA
from .config import DB, CFG, FEEDS
from .database import connect

class OffTopic(Exception):
    pass

def extract(row):
    source, url = row['name'], row['url']
    hosts = {urlsplit(FEEDS[source]).hostname} | EXTRA.get(source,set())
    with httpx.Client(timeout=httpx.Timeout(10,connect=5)) as client:
        final,body,_ = fetch(client,url,hosts)
    direct,_,ts,_ = page(body,final,hosts,None,row['published'])
    if direct!=url or ts!=row['published']:
        raise ValueError('changed source')
    soup=BeautifulSoup(body,'html.parser')
    region=soup.select_one('.articleBody, [itemprop="articleBody"], .entry-content, .article-content, .post-content, article, main')
    if not region:
        raise ValueError('missing body')
    for x in region.select('aside,nav,footer,script,figure,form,.related,.advertisement'):
        x.decompose()
    sentences=[]
    for p in region.select('p'):
        text=' '.join(p.get_text().split())
        for s in re.split(r'(?<=[.!?])\s+(?=[A-Z])',text):
            if 55<=len(s)<=320 and s.endswith(('.', '!', '?')) and not re.search('newsletter|subscribe|^you.re not alone|^I |^we think|^.{1,35}[.!?]\u201d|sign up|advertisement|read more',s,re.I):
                sentences.append(s)
    if re.search(r'\bwallpapers?\b',region.get_text(' ',strip=True)[:700],re.I) and not re.search(r'\b(app|software|update|release|security)\b',row['title'],re.I):
        raise OffTopic('Decorative artwork')
    return sentences[:14]

def process(path=DB,now=None,reader=extract,encoder=None):
    now=int(time.time()) if now is None else now
    ai=encoder or Encoder()
    anchors=ai(TARGETS+OFFTOPIC)
    report={'as_of':now,'model':'MiniLM-L6-v2','ranked':[],'other':[]}
    with closing(connect(path)) as c:
        c.row_factory=sqlite3.Row
        rows=c.execute("""select a.*,s.name from articles a join sources s on s.id=a.source_id
            where published>? and published<=? order by published,id""",(now-86400,now)).fetchall()
        prior=[]
        for r in c.execute("""select a.title,a.story_id from articles a where story_id is not null
             and published>? and published<=? and verdict='eligible'""",(now-172800,now-86400)):
            prior.append((r['title'],ai([r['title']])[0],r['story_id']))
        decisions=[]
        for r in rows:
            title=r['title']
            rec=dict(title=title,url=r['url'],source=r['name'],
                published=datetime.fromtimestamp(r['published'],ZoneInfo(CFG['timezone'])).isoformat())
            try:
                if r['verdict']=='eligible' and r['summary']:
                    summary=r['summary']
                else:
                    summary=summarize(title,reader(r),ai)
                vec,topic=ai([title,title+'. '+summary])
                score,label=rank(title,summary,topic,anchors,now-r['published'])
                rec['score']=score
                story=None
                if label=='relevant':
                    story=next((sid for t,v,sid in prior if duplicate(title,t,float(vec@v))),None)
                    if story is not None:
                        label='duplicate'
                    else:
                        story=r['story_id'] or hashlib.sha256(r['url'].encode()).hexdigest()
                        prior.append((title,vec,story))
                        rec['summary']=summary
            except OffTopic:
                label,story,summary='excluded',None,None
            except (ValueError,KeyError,TypeError,httpx.HTTPError,OSError) as exc:
                label='unverified'
                rec['error']=type(exc).__name__
                story=None
                summary=None
            rec['decision']=label
            decisions.append((r,rec,story,summary))
        with c:
            for r,rec,story,summary in decisions:
                label=rec['decision']
                if isinstance(story,str):
                    c.execute('INSERT OR IGNORE INTO stories(event_key,first_seen) VALUES(?,?)',(story,now))
                    story=c.execute('SELECT id FROM stories WHERE event_key=?',(story,)).fetchone()[0]
                if story and c.execute('SELECT 1 FROM items WHERE story_id=?',(story,)).fetchone():
                    rec['decision']='already reserved'
                    report['other'].append(rec)
                    continue
                verdict={'relevant':'eligible','duplicate':'excluded','excluded':'excluded'}.get(label,'held')
                reason=json.dumps({'phase':3,'decision':label,'score':rec.get('score')})
                c.execute('UPDATE articles SET story_id=?,summary=?,verdict=?,reason=? WHERE id=?',
                    (story,summary if verdict=='eligible' else None,verdict,reason,r['id']))
                report['ranked' if verdict=='eligible' else 'other'].append(rec)
    report['ranked'].sort(key=lambda r:(r['score'],r['published']),reverse=True)
    output=json.dumps(report,indent=2)
    (path.parent/'ranked.json').write_text(output,encoding='utf-8')
    (path.parent/'digest.html').write_text(render(report),encoding='utf-8')
    print(output)
    return 2 if any(x['decision']=='unverified' for x in report['other']) else 0
