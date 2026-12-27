from concurrent.futures import ThreadPoolExecutor
import time
import json
import httpx
import feedparser
from .config import ROOT, FEEDS, CFG

def probe(item):
    name, url = item
    try:
        r = httpx.get(url,timeout=CFG['timeout_seconds'],follow_redirects=False,headers={'User-Agent':'NewsScheduler/0.1 (feed validation)'})
        r.raise_for_status()
        entries = feedparser.parse(r.content).entries
        count = sum(bool(e.get('title') and e.get('link','').startswith('https://')) for e in entries)
        return name, count, 'ok' if count else 'no linked entries'
    except httpx.HTTPStatusError as err:
        return name, 0, str(err.response.status_code)+' '+err.response.headers.get('location','')
    except httpx.HTTPError as err:
        return name, 0, str(err)


def check_feeds():
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(probe, FEEDS.items()))
    print(*results,sep='\n')
    (ROOT/'feed-check.json').write_text(json.dumps({'checked_epoch':int(time.time()),'results':results},indent=2))
    return int(sum(bool(row[1]) for row in results)<CFG['minimum_feeds'])
