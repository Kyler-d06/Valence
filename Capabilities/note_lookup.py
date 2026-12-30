"""Static Foundry adapter. Literal substring lookup over an immutable note snapshot."""
import time,statistics,re
from pathlib import Path

MANIFEST=dict(key="knowledge.literal.v1",purpose="Find every matching note for several terms",
    input="list[str]",output="list[list[str]]",requires=["Python 3.11+","UTF-8 notes"],
    permissions=["read pinned Markdown"],ram_mib=64,environment="native CPU",version=1)

def lookup(files,terms):
    if not 1<=len(terms)<=24 or any(type(t)!=str or not 0<len(t)<=100 for t in terms):
        raise ValueError("Query bounds")
    if sum(p.stat().st_size for p in files)>8000000:raise ValueError("Corpus budget")
    texts={p.name:p.read_text(encoding="utf-8-sig").casefold() for p in files}
    return [[name for name,value in texts.items() if term.casefold() in value] for term in terms]

def reference(files,terms):
    return [[p.name for p in files if re.search(re.escape(term.casefold()),
        p.read_bytes().decode("utf-8-sig").casefold())] for term in terms]

def baseline(files,terms):
    return [[p.name for p in files if term.casefold() in p.read_text(encoding="utf-8-sig").casefold()]
            for term in terms]

def measure(files,terms):
    timings=[[],[]]
    for i in range(5):
        for arm in ((0,1) if i%2==0 else (1,0)):
            start=time.perf_counter_ns()
            answer=(baseline,lookup)[arm](files,terms)
            timings[arm].append(time.perf_counter_ns()-start)
            if arm==0:old=answer
            else:new=answer
        if old!=new:raise ValueError("Lookup regression")
    return dict(times=timings,answers=new,accepted=statistics.median(timings[1])<statistics.median(timings[0]),
                reads=[len(files)*len(terms),len(files)])

def replay(files,terms,r):
    checks=["Desktop","a.b","_unknown_09","REVIEW","é","[","2026"]
    a,b=r["times"]
    return (len(a)==len(b)==5 and all(type(t)==int and t>0 for t in a+b)
        and r["reads"]==[len(files)*len(terms),len(files)]
        and r["answers"]==reference(files,terms) and lookup(files,checks)==reference(files,checks)
        and r["accepted"]==(statistics.median(b)<statistics.median(a)))
