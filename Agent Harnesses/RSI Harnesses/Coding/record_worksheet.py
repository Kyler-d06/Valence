"""Offline, script-free reports. Labels are escaped even after validation."""
from html import escape

STYLE="""
*{box-sizing:border-box}body{margin:0 auto;padding:5vw;max-width:920px;color:#163432;
background:#f2f5ef;font:16px/1.5 system-ui}header{border-top:4px solid #106858;padding-top:18px}
h1{font-size:clamp(30px,5vw,46px);letter-spacing:-.045em;line-height:1.06;margin:16px 0}
small{font-size:12px;text-transform:uppercase;letter-spacing:.12em;font-weight:700;color:#176554}
section,details{margin:18px 0;padding:18px;background:white;border:1px solid #d2e0d9;border-radius:16px}
summary{cursor:pointer;font-weight:700}summary:focus-visible{outline:3px solid #219586}
h2{font-size:17px;margin:0 0 12px}table{margin-top:12px;border-collapse:collapse;width:100%;
font-size:15px;font-variant-numeric:tabular-nums}th,td{text-align:right;padding:10px 4px;border-bottom:1px solid #deebe4}
td:first-child,th:first-child{text-align:left;overflow-wrap:anywhere}td{overflow-wrap:anywhere}
progress{width:100%;height:12px;accent-color:#168375}footer,p{color:#42605b}footer{font-size:13px}
@media(max-width:500px){table{font-size:13px;table-layout:fixed}details,section{padding:12px}}
"""
def page(title,label,description,body):
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src &#39;none&#39;; style-src &#39;unsafe-inline&#39;">'
        f'<title>{title}</title><style>{STYLE}</style><header><small>{label} / Offline review</small>'
        f'<h1>{title}</h1><p>{description}</p></header><main>{body}</main>'
        '<footer>Valence &nbsp; / &nbsp; Local snapshot &nbsp; / &nbsp; No live updates or orders</footer></html>\n')

def grid(headers,rows,bars=False):
    high=max([1]+[row[1] for row in rows])
    result='<table><thead><tr>'+''.join('<th scope="col">'+escape(x)+'</th>' for x in headers)+'</tr></thead><tbody>'
    for row in rows:
        result+='<tr>'
        for i,value in enumerate(row):
            result+='<td>'+escape(str(value))
            if bars and i==1:
                result+=f'<br><progress aria-label="Relative total" max="{high}" value="{value}"></progress>'
            result+='</td>'
        result+='</tr>'
    return result+'</tbody></table>'

def chart(data):
    key,value=data["columns"]
    rows=data["rows"]
    return page("Totals by "+escape(key),"Verified data",f"{sum(n for k,n in rows):,} {escape(value)} across {len(rows)} groups. Bars use the largest total as their scale.",
        "<section>"+grid([key,value],rows,True)+"</section>")

def inventory(data):
    body=""
    choices=[("none","No delivery"),("exact","Exact quantities"),("packs","Whole packs")]
    for days,scenarios in data["days"].items():
        body+=f'<details{" open" if int(days)==data["lead"] else ""}><summary>{days} days of lead time</summary>'
        for option,label in choices:
            rows=scenarios[option]
            body+=f'<section><h2>{label}</h2>'+grid(["Item","Supply","Missed","Left"],rows)+'</section>'
        body+="</details>"
    return page("Will stock last?","Simulation · units",
        "Compare three delivery choices. One delivery arrives after the lead time, before seven more days of demand. "
        "Daily use stays constant. Missed demand is lost. Exact quantities assume split packs are available. "
        "Expand a delay to compare scenarios.",body)
