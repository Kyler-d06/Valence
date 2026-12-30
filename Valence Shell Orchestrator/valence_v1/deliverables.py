"""Goal adapters for local, review-only deliverables."""
import re,statistics,json,datetime,hashlib
from fractions import Fraction
from decimal import Decimal as D
from pathlib import Path
import engineering as e,opportunity_feed as feed,reviewed_methods as foundry
from engineering import f
PARAM={"kind":str,"query":str,"source":str,"date":str}
ACCEPT={
 "analyze":"Check count, range, total, mean and median using independent rational arithmetic.",
 "print quote":"Recalculate material cost, machine time and requested markup in USD. Excludes labor, failures, tax and shipping."}

def parse(text):
    for kind in ACCEPT:
        m=re.fullmatch(re.escape(kind)+r"(?:\s*:\s*|\s+)(.+)",text.strip(),re.I)
        if m:return kind,m[1].strip()

def source(p):
    raise ValueError("External source snapshots are not distributed")

def files(p):
    if p["kind"] not in ACCEPT:raise ValueError("Unsupported source-only deliverable")
    return [Path(__file__)]

def numbers(q):
    vals=re.split(r"[,\s]+",q.strip())
    if len(vals)>128 or any(not re.fullmatch(r"-?[0-9]{1,9}(?:\.[0-9]{1,6})?",x) for x in vals):
        raise ValueError("Enter up to 128 numbers, separated by commas.")
    return [D(x) for x in vals]

def records(p):
    raise ValueError("External source snapshots are not distributed")

def compute(p,ctx):
    q=p["query"]
    kind=p["kind"]
    if kind not in ACCEPT:raise ValueError("Unsupported source-only deliverable")
    if kind=="analyze":
        a=numbers(q)
        data=[str(x) for x in (len(a),min(a),max(a),sum(a),statistics.mean(a),statistics.median(a))]
    elif kind=="print quote":
        g,kg,h,hour,markup=numbers(q)
        if min(g,kg,h,hour,markup)<0:raise ValueError("Use nonnegative inputs")
        material=g*kg/1000
        machine=h*hour
        data=[str(x) for x in (material,machine,material+machine,(material+machine)*(100+markup)/100)]
    elif kind=="opportunities":
        data=[x for x in records(p) if q.casefold() in x["short_title"].casefold() and x["due_date"][:10]>=p["date"]][:12]
    elif kind=="size batch":
        data=[ctx["parents"]["payload"]["bytes"]]
    else:
        data=ctx["parents"]["knowledge"]["notes"][:4]
        if not data:raise ValueError("No local evidence found")
    return {"data":data}

def check(p,r,ctx):
    data=r["data"]
    q=p["query"]
    kind=p["kind"]
    if kind not in ACCEPT:raise ValueError("Unsupported source-only deliverable")
    if kind=="analyze":
        a=sorted(Fraction(x) for x in numbers(q))
        n=len(a)
        values=[n,a[0],a[-1],sum(a),sum(a)/n,(a[(n-1)//2]+a[n//2])/2]
        return len(data)==6 and all(abs(Fraction(v)-x)<=Fraction(1,10**16) for v,x in zip(data,values))
    if kind=="print quote":
        g,k,h,u,m=map(Fraction,numbers(q))
        total=(g*k+1000*h*u)/1000
        return list(map(Fraction,data))==[g*k/1000,h*u,total,total+total*m/100]
    if kind=="opportunities":
        expected=[]
        for row in records(p):
            if datetime.date.fromisoformat(row["due_date"][:10])<datetime.date.fromisoformat(p["date"]):continue
            if re.search(re.escape(q.casefold()),row["short_title"].casefold()):expected.append(row)
        return expected[:12]==data
    if kind=="size batch":
        axes,*ns=map(int,numbers(q))
        return data==[axes*16*max(ns)]
    return (bool(data) and data==ctx["parents"]["knowledge"]["notes"][:4]
            and e.check_notes({"query":q},ctx["parents"]["knowledge"],ctx))

def markdown(p,ctx):
    kind=p["kind"]
    if kind not in ACCEPT:raise ValueError("Unsupported source-only deliverable")
    data=ctx["parents"]["calculate"]["data"]
    lines=["# "+kind.title(),p["query"],ACCEPT[kind]]
    labels={"analyze":["Count","Minimum","Maximum","Total","Mean","Median"],
        "print quote":["Material ($)","Machine ($)","Subtotal ($)","With markup ($)"],
        "size batch":["Peak declared payload (bytes)"]}[kind]
    if kind=="print quote":lines+=["Inputs in order are grams, $/kg, hours, $/hour and markup percent."]
    lines+=["| Metric | Result |\n|---|---:|\n"+"\n".join(f"| {k} | {v} |" for k,v in zip(labels,data,strict=True))]
    return "\n\n".join(lines)+"\n"

def output(p,ctx):
    return f.boundary.destination(ctx["root"],ctx["root"]/"artifacts"/ctx["job"]/"deliverable.md")

def render(p,ctx):
    text=markdown(p,ctx)
    ctx["guard"]()
    e.write_once(output(p,ctx),text.encode())
    return dict(document=text)

def register(s):
    foundry.register(s,f)
    s.actions["analysis.measure.v1"]=f.Action(PARAM,dict(data=list),files,compute,check)
    s.actions["report.markdown.v1"]=f.Action(PARAM,dict(document=str),files,render,
        lambda p,r,c:r["document"]==markdown(p,c) and output(p,c).read_bytes()==r["document"].encode())

def plan(text):
    request=parse(text)
    if not request:raise ValueError("Choose supplied-number analysis or print quote; other evidence-dependent deliverables are held")
    kind,q=request
    if kind=="print quote" and len(numbers(q))!=5:raise ValueError("Use grams, price/kg, hours, machine rate, markup %")
    if kind=="analyze":numbers(q)
    p=dict(kind=kind,query=q,source="",date=datetime.date.today().isoformat())
    tasks=[f.step("calculate","analysis.measure.v1",params=p),f.step("document","report.markdown.v1",["calculate"],p)]
    return dict(version=1,name=kind,objective=text,acceptance=ACCEPT[kind],tasks=tasks)
