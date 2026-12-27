"""On-demand publisher collection. No delivery or slot reservation."""
import ipaddress
import json
import re
import socket
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, urljoin, parse_qsl, urlencode
from zoneinfo import ZoneInfo

import feedparser
import httpx
from bs4 import BeautifulSoup
from dateutil.parser import isoparse
from .config import CFG, DB, FEEDS
from .database import connect

EXTRA = {'Ars Technica': {'arstechnica.com'}, 'GitHub Blog': {'github.blog'}}
TOPIC = re.compile(r'\b(software|saas|cloud|apps?|windows|linux|api|copilot|github|android|ios|platform|browser|chrome|firefox|microsoft|adobe|google workspace|macos|ubuntu|debian|gnome|chatgpt|outage|exploit|patch|vulnerability|developer|database|malware|aws|cloudflare|slack|salesforce|ai agents?)\b', re.I)
PROMO = re.compile(r'\b(deals?|sponsored|giveaway|roundup|coupon|weekly|free to claim)\b', re.I)

def stamp(raw):
    if not raw or not re.search(r'\d\d:\d\d',raw):
        raise ValueError('missing time')
    try:
        dt = isoparse(raw)
    except ValueError:
        dt = parsedate_to_datetime(raw)
    if dt.utcoffset() is None:
        raise ValueError('missing offset')
    return int(dt.timestamp())

def recent(ts, now):
    return now - CFG['lookback_hours']*3600 < ts <= now

def clean(url, hosts):
    p = urlsplit(url)
    if p.scheme != 'https' or p.hostname not in hosts or p.username is not None or p.port not in (None,443) or not p.path.strip('/') or '\\' in url:
        raise ValueError('invalid URL')
    query = [(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True)
             if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid')]
    return p._replace(netloc=p.hostname,fragment='',query=urlencode(query)).geturl()

def fetch(client, url, hosts, headers=None):
    for hop in range(4):
        url = clean(url, hosts)
        addresses = socket.getaddrinfo(urlsplit(url).hostname,443)
        if not addresses or any(not ipaddress.ip_address(row[4][0]).is_global for row in addresses):
            raise ValueError('non-public host')
        for attempt in range(2):
            try:
                with client.stream('GET',url,headers=headers) as r:
                    if r.status_code in (429,500,502,503,504) and not attempt:
                        delay = r.headers.get('retry-after','1')
                        if delay.isdigit() and int(delay)<=5:
                            time.sleep(int(delay))
                            continue
                    if r.has_redirect_location:
                        url = urljoin(url,r.headers['location'])
                        break
                    if r.status_code==304:
                        return url,None,r.headers
                    r.raise_for_status()
                    data = bytearray()
                    for block in r.iter_bytes(32768):
                        data.extend(block)
                        if len(data)>2097152:
                            raise ValueError('size limit')
                    return url,bytes(data),r.headers
            except httpx.TransportError:
                if attempt:
                    raise
                time.sleep(1)
    raise ValueError('redirect limit')

def dates(obj):
    if isinstance(obj,list):
        for part in obj:
            yield from dates(part)
    elif isinstance(obj,dict):
        if 'datePublished' in obj and re.search('Article|Posting|Report',str(obj.get('@type','')),re.I):
            yield obj['datePublished']
        yield from dates(obj.get('@graph',[]))

def page(body, url, hosts, hint, now):
    soup = BeautifulSoup(body,'html.parser')
    canonical = soup.select_one('link[rel="canonical"][href]')
    direct = clean(urljoin(url,canonical['href']),hosts) if canonical else url
    heading = soup.select_one('h1') or soup.title
    if not heading or not heading.get_text(strip=True):
        raise ValueError('missing headline')
    raw = [m['content'] for m in soup.select('meta[property="article:published_time"][content]')]
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            raw.extend(dates(json.loads(script.get_text())))
        except json.JSONDecodeError:
            continue
    if not raw:
        raise ValueError('no original timestamp')
    ts = stamp(raw[0])
    if any(abs(stamp(x)-ts)>=60 for x in raw) or (hint and abs(stamp(hint)-ts)>=60):
        raise ValueError('conflicting dates')
    if not recent(ts,now):
        raise ValueError('outside window')
    return direct,heading.get_text(' ',strip=True),ts,json.dumps({'page':raw,'feed':hint})

def source(row,now,folder):
    sid,name,feed,etag,modified = row
    hosts = {urlsplit(feed).hostname} | EXTRA.get(name,set())
    cache = folder / f'feed-{sid}.xml'
    headers = {}
    if cache.exists():
        if etag:
            headers['If-None-Match']=etag
        if modified:
            headers['If-Modified-Since']=modified
    counts = Counter()
    rejected = []
    articles = {}
    with httpx.Client(timeout=httpx.Timeout(10,connect=5),headers={'User-Agent':'NewsScheduler/0.2'}) as client:
        _, body, meta = fetch(client,feed,hosts,headers)
        cached = body is None
        if cached:
            body = cache.read_bytes()
        entries = feedparser.parse(body).entries
        if not entries:
            raise ValueError('empty or malformed feed')
        counts['entries']=len(entries)
        if not cached:
            cache.write_bytes(body)
            etag, modified = meta.get('etag'),meta.get('last-modified')
        for entry in entries:
            try:
                hint = entry.get('published')
                if hint and not recent(stamp(hint),now):
                    rejected.append({'url':entry.get('link'),'reason':'outside_window'})
                    counts['outside_window']+=1
                    continue
                title = entry.get('title','')
                if PROMO.search(title) or not TOPIC.search(title):
                    rejected.append({'url':entry.get('link'),'reason':'topic_filtered'})
                    counts['topic_filtered']+=1
                    continue
                url, html, _ = fetch(client,entry.link,hosts)
                result = page(html,url,hosts,hint,now)
                if result[0]!=url:
                    final,html,_ = fetch(client,result[0],hosts)
                    result = page(html,final,hosts,hint,now)
                    if result[0]!=final:
                        raise ValueError('canonical mismatch')
                articles[result[0]]=result
            except (httpx.HTTPError,OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:
                reason = str(exc)[:45] if isinstance(exc,ValueError) else type(exc).__name__
                counts['held_'+reason]+=1
                rejected.append({'url':entry.get('link'),'reason':reason})
    (folder/f'exclusions-{sid}.json').write_text(json.dumps({'as_of':now,'entries':rejected},indent=2),encoding='utf-8')
    return list(articles.values()),counts,etag,modified

def collect(path=DB,now=None):
    now = int(time.time()) if now is None else now
    report = {'as_of_utc':datetime.fromtimestamp(now,timezone.utc).isoformat(),'sources':{},'articles':[]}
    with closing(connect(path)) as c, ThreadPoolExecutor(4) as pool:
        rows = [r for r in c.execute('SELECT id,name,feed_url,etag,modified FROM sources') if FEEDS.get(r[1])==r[2]]
        jobs = {r:pool.submit(source,r,now,path.parent) for r in rows}
        failed = 0
        partial = len(rows)!=len(FEEDS)
        with c:
            for (sid,name,*_),job in jobs.items():
                try:
                    articles,counts,etag,modified = job.result()
                except (OSError,httpx.HTTPError,ValueError,KeyError) as exc:
                    failed+=1
                    report['sources'][name]={'error':str(exc)[:140]}
                    continue
                partial |= any(k.startswith('held_') for k in counts)
                c.execute('UPDATE sources SET etag=?,modified=? WHERE id=?',(etag,modified,sid))
                counts['verified']=len(articles)
                counts['inserted']=0
                for url,title,ts,evidence in articles:
                    cursor=c.execute("""INSERT INTO articles(source_id,url,title,published,time_evidence,seen,verdict,reason)
                        VALUES(?,?,?,?,?,?,'held','Pending Phase 3 editorial review') ON CONFLICT(url) DO NOTHING""",
                        (sid,url,title,ts,evidence,now))
                    counts['inserted']+=cursor.rowcount
                    report['articles'].append(dict(source=name,title=title,url=url,
                        published=datetime.fromtimestamp(ts,ZoneInfo(CFG['timezone'])).isoformat()))
                report['sources'][name]=dict(counts)
    status = 1 if failed==len(rows) else 2 if failed or partial else 0
    report['status']=['complete','failed','partial'][status]
    report['articles'].sort(key=lambda r:r['published'],reverse=True)
    output=json.dumps(report,indent=2)
    (path.parent/'collection.json').write_text(output,encoding='utf-8')
    print(output)
    return status
