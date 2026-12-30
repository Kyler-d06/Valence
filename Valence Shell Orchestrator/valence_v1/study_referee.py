"""Second computation from original bytes, without candidate parser or arithmetic."""

# Pin the loaded implementation for guided CSV reviews, never on first use.
from hashlib import sha256 as _study_sha256
from pathlib import Path as _StudyPath
try:
    _study_load_sha=_study_sha256(_StudyPath(__file__).read_bytes()).hexdigest()
except OSError:
    _study_load_sha=None

from fractions import Fraction
import re


def check(ok):
    if not ok:raise ValueError("Independent study verification disagreed. Check source shape and declared types.")


def source(name,blob):
    lines=blob.decode("utf-8-sig").replace("\r\n","\n").removesuffix("\n").split("\n")
    out=[]
    if name.endswith(".csv"):
        keys=lines[0].split(",")
        check(len(set(keys))==len(keys))
        for n,line in enumerate(lines[1:],2):
            cells=line.split(",")
            check(len(keys)==len(cells))
            out.append((dict(zip(keys,cells)),{f"{name}:L{n}"}))
    else:
        row={}
        evidence=set()
        for n,line in enumerate(lines+[""],1):
            if not line.strip():
                if row:out.append((row,evidence))
                row={};evidence=set()
                continue
            if name.endswith(".md") and line.startswith("# "):
                check(not row)
                continue
            field,v=line.split(":",1)
            check(field not in row)
            row[field]=v.strip()
            evidence.add(f"{name}:L{n}")
    check(0<len(out)<=256)
    for row,_ in out:
        check(row.keys()==out[0][0].keys() and row and all(row.values()))
    return out


def verify(plan,files,result):
    check(set(files)==set(plan["sources"]))
    tables=[source(k,files[k]) for k in plan["sources"]]
    join=plan["join"]
    combined=tables[0]
    if join:
        keys=join["key"].split("=")
        if len(keys)==1:keys*=len(tables)
        check(len(keys)==len(tables))
        def identity(row,n):
            v=row[keys[n]]
            if join["type"]=="integer":
                # Independent decimal digit computation, no candidate regex,
                # no shared converter. Count original digits, even padding.
                negative=v.startswith("-")
                digits=v[1:] if negative else v
                check(1<=len(digits)<=12 and all("0"<=c<="9" for c in digits))
                total=0
                for c in digits:total=10*total+ord(c)-ord("0")
                return -total if negative else total
            return v if join["type"]=="text" else Fraction(v)
        for n,table in enumerate(tables):
            ids=[identity(row,n) for row,_ in table]
            if n==0:domain=set(ids)
            check(set(ids)==domain)
            if (n,join["cardinality"]) not in ((0,"many-to-one"),(1,"one-to-many")):
                check(len(ids)==len(domain))
        # Nested matching on the declared key, independent of the hash join.
        for i,table in enumerate(tables[1:],1):
            right=[(identity(r,i),r,lines) for r,lines in table]
            pairs=[]
            for left,refs in combined:
                wanted=identity(left,0)
                for ident,row,lines in right:
                    if ident!=wanted:continue
                    merged=left.copy()
                    for field,v in row.items():
                        if field!=keys[0] or len(set(keys))>1:
                            check(field not in merged or merged[field]==v)
                            merged[field]=v
                    pairs.append((merged,refs|lines))
            combined=pairs
    m=plan["measure"]
    groups={}
    evidence={}
    for row,lines in combined:
        pred=plan["where"]
        if pred:
            a,b=row[pred["field"]],pred["value"]
            if pred["type"]=="decimal":a,b=Fraction(a),Fraction(b)
            relation=(a>b)-(a<b)
            if relation not in {"=":[0],"!=":[-1,1],">":[1],"<":[-1],">=":[0,1],"<=":[-1,0]}[pred["op"]]:
                continue
        group=row[m["group"]] if m["group"] else "total"
        v=Fraction(row[m["left"]]) if m["left"] else Fraction(1)
        if m["right"]:
            b=Fraction(row[m["right"]])
            v=v+b if m["operator"]=="+" else v-b if m["operator"]=="-" else v*b
        groups.setdefault(group,[]).append(v)
        evidence.setdefault(group,set()).update(lines)
    check(groups and groups.keys()==result["values"].keys()==result["citations"].keys())
    for group,items in groups.items():
        items.sort()
        total=sum(items,Fraction())
        wanted={"min":items[0],"max":items[-1],"sum":total,"mean":total/len(items),"count":len(items)}[m["function"]]
        check(re.fullmatch(r"-?(?:0|[1-9][0-9]{0,50})(?:\.[0-9]{1,50})?",result["values"][group]))
        check(Fraction(result["values"][group])==wanted and result["citations"][group]==sorted(evidence[group]))
    return dict(matched=True,method="separate parser, nested join and rational arithmetic",
                matched_rows=sum(map(len,groups.values())),external_review=False)
