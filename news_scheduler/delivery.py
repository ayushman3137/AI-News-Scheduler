"""Durable two-hour Gmail handoff. No credentials in the worker."""
import argparse
import io
import json
import time
import uuid
from html import escape
from contextlib import closing, redirect_stdout
from datetime import datetime
from zoneinfo import ZoneInfo
from .config import CFG, DB
from .database import connect
from .collector import collect
from .editor import process
from .health import logger

ZONE=ZoneInfo(CFG['timezone'])

def slot_for(now):
    dt=datetime.fromtimestamp(now,ZONE)
    return int(dt.replace(hour=dt.hour-dt.hour%2,minute=0,second=0,microsecond=0).timestamp())

def compose(slot,coverage,rows):
    date=datetime.fromtimestamp(slot,ZONE).strftime('%Y-%m-%d %H:%M IST')
    subject=f'Software news | {date} | {len(rows)} new | {coverage}'
    title={'complete':'Verified coverage','partial':'Partial coverage. Some sources or articles could not be verified.',
           'failed':'Collection failed. News availability is unknown.'}[coverage]
    body=[f'<div style="font:16px Arial;color:#173149;max-width:680px"><h2>SaaS and software news</h2><p>{date}<br>{title}</p>']
    if not rows and coverage!='failed':
        body.append('<p>No new verified stories to report.</p>')
    for i,row in enumerate(rows,1):
        name,url,headline,summary=[escape(row[k]) for k in ('source','url','title','summary')]
        pub=datetime.fromisoformat(row['published']).strftime('%d %b %Y, %H:%M IST')
        body.append(f'<hr><h3>{i}. <a href="{url}">{headline}</a></h3><p>{name} &middot; {pub} &middot; Relevance {int(row["score"])}/100</p><p>{summary}</p><a href="{url}" style="overflow-wrap:anywhere">{url}</a>')
    body.append('<p style="font-size:12px">AI-selected publisher excerpts. Each edition includes only new stories from the previous 24 hours.</p></div>')
    return dict(subject=subject,html=''.join(body),slot=slot,stories=rows,coverage=coverage)

def pipeline(path,slot):
    with redirect_stdout(io.StringIO()):
        feeds=collect(path,slot)
        result=json.loads((path.parent/'collection.json').read_text())
        if feeds==1:
            return 'failed',[],result['sources']
        ranked=process(path,slot)
        report=json.loads((path.parent/'ranked.json').read_text())
    return 'partial' if feeds or ranked else 'complete',report['ranked'],result['sources']

def prepare(path=DB,now=None,build=pipeline):
    now=int(time.time()) if now is None else now
    slot=slot_for(now)
    token=uuid.uuid4().hex
    with closing(connect(path)) as c:
        with c:
            c.execute('BEGIN IMMEDIATE')
            c.execute("DELETE FROM items WHERE slot IN (SELECT slot FROM outbox WHERE slot<? AND status='pending')",(slot,))
            c.execute("UPDATE outbox SET status='rejected',last_error='superseded' WHERE slot<? AND status='pending'",(slot,))
            c.execute("UPDATE runs SET state='missed' WHERE slot<? AND state='ready' AND slot IN (SELECT slot FROM outbox WHERE last_error='superseded')",(slot,))
            row=c.execute('SELECT status,payload,next_try FROM outbox WHERE slot=?',(slot,)).fetchone()
            if row:
                state,payload,due=row
                if state in ('accepted','delivered','bounced','rejected'):
                    return {'action':'skip','status':state}
                if due and due>now:
                    return {'action':'wait','until':due}
                return dict(json.loads(payload),action='reconcile' if state=='unknown' else 'send')
            if c.execute("SELECT 1 FROM runs WHERE state='running' AND lease_until>?",(now,)).fetchone():
                return {'action':'busy'}
            c.execute("""INSERT INTO runs(slot,started,state,lease_until,owner_token) VALUES(?,?,'running',?,?)
              ON CONFLICT(slot) DO UPDATE SET state='running',lease_until=excluded.lease_until,owner_token=excluded.owner_token""",
                      (slot,now,now+600,token))
        try:
            coverage,articles,checks=build(path,slot)
        except Exception as exc:
            logger().error('pipeline failed %s',type(exc).__name__)
            coverage,articles,checks='failed',[],{}
        with c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute("UPDATE runs SET coverage=?,state='ready',lease_until=NULL WHERE slot=? AND owner_token=?",(coverage,slot,token)).rowcount:
                return {'action':'busy'}
            for sid,name in c.execute('SELECT id,name FROM sources'):
                info=checks.get(name,{})
                error=info.get('error')
                c.execute('INSERT OR REPLACE INTO checks VALUES(?,?,?,?,?)',(slot,sid,'error' if error or not info else 'ok',info.get('entries',0),error))
            chosen=[]
            seen=set()
            for item in sorted(articles,key=lambda a:(a['score'],a['published']),reverse=True):
                if len(chosen)>=5:
                    break
                found=c.execute("""SELECT id,story_id FROM articles WHERE url=? AND verdict='eligible'
                    AND published>? AND published<=? AND story_id NOT IN (SELECT story_id FROM items)""",
                    (item['url'],now-86400,slot)).fetchone()
                if found and found[1] not in seen:
                    chosen.append((item,*found))
                    seen.add(found[1])
            payload=compose(slot,coverage,[r[0] for r in chosen])
            c.execute("INSERT INTO outbox(slot,send_key,payload,status) VALUES(?,?,?,'pending')",
                      (slot,f'news-{slot}',json.dumps(payload).encode()))
            for i,(_,article,story) in enumerate(chosen,1):
                c.execute('INSERT INTO items VALUES(?,?,?,?)',(slot,story,article,i))
            return dict(payload,action='send')

def transition(c,slot,action,mid=None,now=None):
    now=int(time.time()) if now is None else now
    with c:
        c.execute('BEGIN IMMEDIATE')
        state,attempts,due=c.execute('SELECT status,attempts,next_try FROM outbox WHERE slot=?',(slot,)).fetchone()
        if action=='claim':
            if state!='pending' or (due and now<due) or slot!=slot_for(now):
                raise ValueError('Not sendable')
            if c.execute('SELECT 1 FROM items i JOIN articles a ON i.article_id=a.id WHERE slot=? AND published<=?',(slot,now-86400)).fetchone():
                raise ValueError('Expired edition')
            c.execute("UPDATE outbox SET status='unknown',attempts=attempts+1,next_try=NULL WHERE slot=?",(slot,))
        elif action=='retry' and state=='unknown':
            if attempts>=3:
                c.execute("UPDATE outbox SET status='rejected',last_error='confirmed failure' WHERE slot=?",(slot,))
                c.execute('DELETE FROM items WHERE slot=?',(slot,))
                c.execute("UPDATE runs SET state='failed',finished=? WHERE slot=?",(now,slot))
            else:
                c.execute("UPDATE outbox SET status='pending',next_try=? WHERE slot=?",(now+(120 if attempts==1 else 180),slot))
        elif action in ('accepted','delivered') and mid and state in ('unknown','accepted'):
            c.execute('UPDATE outbox SET status=?,provider_id=? WHERE slot=? AND (provider_id IS NULL OR provider_id=?)',(action,mid,slot,mid))
            c.execute("UPDATE runs SET state='accepted',finished=? WHERE slot=?",(now,slot))
        else:
            raise ValueError('Invalid transition')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','claim','accepted','delivered','retry'])
    parser.add_argument('slot',type=int,nargs='?')
    parser.add_argument('message_id',nargs='?')
    args=parser.parse_args()
    if not (CFG['delivery_enabled'] and CFG['schedule_enabled']):
        raise SystemExit('Disabled')
    if args.action=='prepare':
        result=prepare()
    else:
        with closing(connect()) as c:
            transition(c,args.slot,args.action,args.message_id)
        result={'action':args.action,'slot':args.slot}
    logger().info('Gmail %s %s',result['action'],result.get('slot'))
    print(json.dumps(result))
