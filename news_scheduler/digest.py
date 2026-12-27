from html import escape
from datetime import datetime
from zoneinfo import ZoneInfo

def render(report):
    stamp=datetime.fromtimestamp(report['as_of'],ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y, %H:%M IST')
    rows=[]
    for item in report['ranked']:
        title,summary,source,url=[escape(item[k]) for k in ('title','summary','source','url')]
        date=datetime.fromisoformat(item['published']).strftime('%d %b %Y, %H:%M IST')
        rows.append(f'<tr><td><strong>{title}</strong><br><small>{item["score"]}/100 relevance</small></td>'
                    f'<td>{summary}</td><td><a href="{url}">{url}</a></td><td>{date}</td><td>{source}</td></tr>')
    return """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Software news digest</title><style>
body{font:16px/1.5 system-ui;color:#17293c;margin:5%;background:#f6f8fa}
table{background:white;width:100%;border-collapse:collapse}th,td{padding:16px;text-align:left;vertical-align:top;border-bottom:1px solid #ccd7dc}
th{background:#18394e;color:white}a,small{color:#006754}a{overflow-wrap:anywhere}td:first-child{width:21%}td:nth-child(2){width:34%}
section{overflow:auto}small{font-weight:600}</style>
<h1>Software news digest</h1>""" + f'<p>{stamp} &nbsp; / &nbsp; Last 24 hours &nbsp; / &nbsp; {len(rows)} stories</p>'+"""
<section><table><thead><tr><th>Headline</th><th>AI-selected excerpt</th><th>Original article</th><th>Published</th><th>Source</th></tr></thead><tbody>"""+''.join(rows)+"""</tbody></table></section>
<p>Scores reflect topic similarity, software impact and freshness. Excerpts are selected from the linked publishers.</p></html>"""
