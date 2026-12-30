"""Scoped timing investigation on user-entered rows or the frozen portfolio."""
from contextlib import closing
from pathlib import Path
import json, re, sqlite3
import engineering as e
import time_budget as tool

ARCHIVE=e.BASE/"Laboratory/Small Model Laboratory/Build II portfolio.json"
PIN="ab090b813203e8fc912157164d104c9223af6c1476424ecf27fb11121d0d3574"
PARAM=dict(limit=int,entries=list,source=str)


def inputs(p):
    paths=[Path(__file__),Path(tool.__file__),tool.TEMPLATE,Path(e.__file__)]
    if p["source"]==PIN:paths.append(ARCHIVE)
    return paths


def dataset(p):
    if p["source"]==PIN:
        blob=ARCHIVE.read_bytes()
        if e.hashlib.sha256(blob).hexdigest()!=PIN or p["entries"]:raise ValueError("Timing archive drift")
        return tool.rows(json.loads(blob)["rows"])
    if not p["entries"] or e.digest(p["entries"])!=p["source"]:raise ValueError("Timing source drift")
    return p["entries"]


def parse(arg):
    match=re.fullmatch(r"(\d{1,8}) ms(?: for (.+))?",arg,re.I)
    if not match:raise ValueError("Use 10000 ms or 5000 ms for first 3000 1200, second 6000 5100")
    entries=[]
    if match[2]:
        for part in match[2].split(","):
            item=re.fullmatch(r"([A-Za-z0-9_-]{1,24})\s+(\d{1,8})\s+(\d{1,8})",part.strip())
            if not item:raise ValueError("Enter label, wall ms and active ms separated by spaces")
            entries.append([item[1],int(item[2]),int(item[3])])
    p=dict(limit=int(match[1]),entries=entries,source=e.digest(entries) if entries else PIN)
    tool.calculate(dataset(p),p["limit"])
    return p


def observe(p,ctx):
    rows=dataset(p)
    result=tool.calculate(rows,p["limit"])
    return dict(rows=rows,stats=result,over=bool(result["missed"]),
        summary=f"{len(result['missed'])} of {len(rows)} jobs exceeded {p['limit']} ms. "
                f"Wall {result['wall']} ms, active steps {result['active']} ms, gap {result['gap']} ms. "
                f"Nearest-rank P50 {result['p50']} ms and P95 {result['p95']} ms.")


def check(p,result,ctx):
    # SQL order statistics and independent per-row classification.
    rows=dataset(p)
    if p["source"]==PIN:
        raw=json.loads(ARCHIVE.read_bytes())["rows"]
        expected=[[x["job"][:12],round(x["wall"]*1000),round(x["active"]*1000)] for x in raw]
        if rows!=expected:return False
    if rows!=result["rows"]:return False
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("create table times(job primary key,wall,active,check(active between 0 and wall))")
        db.executemany("insert into times values(?,?,?)",rows)
        n,w,a,g=db.execute("select count(*),sum(wall),sum(active),sum(wall-active) from times").fetchone()
        def rank(q):
            return db.execute("select min(wall) from times t where 100*(select count(*) from times where wall<=t.wall)>=?",(q*n,)).fetchone()[0]
        def over(field):
            return [x[0] for x in db.execute(f"select job from times where {field}>? order by rowid",(p["limit"],))]
        stats=dict(count=n,wall=w,active=a,gap=g,p50=rank(50),p95=rank(95),missed=over("wall"),step_overruns=over("active"))
    return result["stats"]==stats and result["over"]==bool(stats["missed"]) and result["summary"]==observe(p,ctx)["summary"]


def diagnose(p,ctx):
    rows=ctx["parents"]["timings"]["rows"]
    cases=[]
    for job,w,a in rows:
        if w<=p["limit"]:continue
        cause="measure step costs" if a>p["limit"] else "separate queue, startup and replay"
        cases.append([job,w-p["limit"],w-a,cause])
    return dict(cases=cases,summary="Can eliminating all unattributed time meet the budget? "+
        ("No. Some active steps alone exceed it." if any(row[1]>row[2] for row in cases)
        else "In principle. Measure the gap before optimizing.")+"\n"+
        "\n".join(f"{j} exceeds by {over} ms. Next check — {action}." for j,over,gap,action in cases))


def documents(p,ctx):
    rows=ctx["parents"]["timings"]["rows"]
    return {"Time budget.html":tool.page(rows,p["limit"]),
        "timings.json":(json.dumps(dict(schema="timings/1",source=p["source"],limit_ms=p["limit"],
            jobs=rows,results=ctx["parents"]["timings"]["stats"]),indent=2)+"\n").encode()}


def location(ctx,name):
    return e.f.boundary.destination(ctx["root"],ctx["root"]/"artifacts"/ctx["job"]/name)


def build(p,ctx):
    hashes={}
    for name,blob in documents(p,ctx).items():
        ctx["guard"]()
        e.write_once(location(ctx,name),blob)
        hashes[name]=e.hashlib.sha256(blob).hexdigest()
    return dict(files=hashes,summary="Open Time budget.html offline. Edit the threshold or replace the rows. Sequential jobs only. Gap includes unmeasured work.")


def verify(p,r,ctx):
    docs=documents(p,ctx)
    return (set(r["files"])==set(docs) and all(location(ctx,k).read_bytes()==v and
            e.hashlib.sha256(v).hexdigest()==r["files"][k] for k,v in docs.items()))


def register(s):
    s.actions["research.timing.v1"]=e.f.Action(PARAM,dict(rows=list,stats=dict,over=bool,summary=str),inputs,observe,check)
    s.actions["designer.bottleneck.v1"]=e.f.Action(PARAM,dict(cases=list,summary=str),inputs,diagnose,lambda p,r,c:r==diagnose(p,c))
    s.actions["coding.worksheet.v1"]=e.f.Action(PARAM,dict(files=dict,summary=str),inputs,build,verify)


def steps(arg):
    p=parse(arg)
    label="Build II portfolio (historical)" if not p["entries"] else f"{len(p['entries'])} supplied rows"
    return [e.f.step("timings","research.timing.v1",params=p),
            e.f.step("bottleneck","designer.bottleneck.v1",["timings"],p,when=["timings","over",True]),
            e.f.step("worksheet","coding.worksheet.v1",["timings","bottleneck"],p)],(
            f"Check {label} against {p['limit']} ms per job. Verify totals and nearest ranks with SQL. "
            "Inspect misses only. Build an offline worksheet and timing data.")
