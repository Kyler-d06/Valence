"""Read-only suggestions from sealed Valence jobs. Never a source of authority."""
import json
import sys
import evidence_graph as graph
from engineering import digest

def observation(row,runs,plan,trusted):
    spec=plan["mission"]["spec"]
    p=plan["tasks"][0]["params"]
    files={}
    for r in runs:
        if r["step"]=="records" and r["state"]=="verified":
            files=json.loads(r["output"])["files"]
    status="verified" if trusted else "unverified"
    family=spec["family"]
    lesson={
        "group":"Check matching headers and distinguish an empty group from a zero total.",
        "config":"Confirm the previous default in both environments before editing.",
        "cli":"Match the parser default to the linked configuration before editing.",
        "alias":"Reject destination key collisions in every row. Keep source keys.",
        "convert":"Require uniform key sets and preserve the first record’s field order.",
        "stock":"Check stock and demand item sets. Late supply cannot repair prior lost demand.",
        "legacy_reader":"Keep the legacy field fallback and pin the unchanged caller.",
        "safe_int":"Catch ValueError only; keep valid integer conversion and other exceptions.",
        "bool_flag":"Bind store_true/default false in both the parser and linked JSON."
    }[family] if trusted else "Do not reuse. Revalidate the source, authority and earliest rejected step."
    return dict(version="experience/1",job=row["id"],domain=family,contract=spec["version"],
        inputs=p["source"],revision=p["revision"],constraints=digest(spec),result=files,
        status=status,reason="" if trusted else row["reason"],
        attempts=[dict(step=r["step"],state=r["state"],seal=r["seal"],input=r["input"],
                       seconds=round(r["ended"]-r["started"],6) if r["ended"] else None) for r in runs],
        runtime=sys.version.split()[0],policy="CPU exact/1",calls=0,tokens=0,
        capability=digest(plan["mission"]["bindings"]),sources=digest(json.loads(row["pins"])),
        check="Capabilities/record_referee.py",lesson=lesson,
        limits="Shared custody. Evidence applies to these inputs only. Fresh replay required.")

def retain(db,row,runs,plan,trusted,root):
    body=observation(row,runs,plan,trusted)
    pins=json.loads(row["pins"])
    if trusted:
        pins.update({str(root/"artifacts"/row["id"]/name):value for name,value in body["result"].items()})
    return graph.record(db,"experience",body["domain"],body,body["status"],pins)

def retrieve(s,db,family,limit=2):
    if type(limit)!=int or not 1<=limit<=3:
        raise ValueError("Choose 1–3 lessons")
    cards=[]
    seen=set()
    for key,raw,stored in db.execute("""select id,body,pins from facts where kind='experience' and topic=?
               and status='verified' order by rowid desc limit 8""",(family,)):
        try:
            body=json.loads(raw)
            row,runs=s.read(db,body["job"])
            if row["state"] not in ("review","approved_for_review_copy") or row["reason"] not in ("release",""):
                continue
            plan,out,_,_=s.audit(row,runs)
            if len(out)!=len(plan["tasks"]) or not out["records"]["accepted"]:
                continue
            expected=observation(row,runs,plan,True)
            pins=json.loads(row["pins"])|{str(s.root/"artifacts"/row["id"]/k):v
                                          for k,v in expected["result"].items()}
            if (not expected["result"] or body!=expected or pins!=json.loads(stored) or
                key!=digest(["experience",family,expected,"verified",pins,[]]) or
                not graph.current(db,key)):
                continue
            signature=digest([body["inputs"],body["result"]])
            if signature in seen:
                continue
            seen.add(signature)
            cards.append(dict(evidence=key,lesson=body["lesson"],job=row["id"],limits=body["limits"]))
            if len(cards)==limit:
                break
        except (ValueError,KeyError,TypeError,OSError):
            continue
    return cards

def packages(s,db):
    """Derive candidates from current evidence. No installation path."""
    results=[]
    for (family,) in db.execute("select distinct topic from facts where kind='experience' and status='verified' limit 8"):
        for card in retrieve(s,db,family,1):
            row,runs=s.read(db,card["job"])
            plan,out,_,_=s.audit(row,runs)
            spec=plan["mission"]["spec"]
            package=dict(schema="capability/1",family=family,version=spec["version"],
                evidence=card,adapters=plan["mission"]["bindings"],parameters=spec["parameters"],
                limits=spec["limits"],source=plan["mission"]["source_snapshot"],outputs=out["records"]["files"],
                state="development candidate",promotion=False,authority=False,
                unsupported="Other schemas, arbitrary executable changes, live writes",
                next_check="Independent transfer, adverse inputs and fresh grant before any promotion",
                revoke="Changed source, grant, version or receipt invalidates this derived entry")
            results.append(dict(package,id=digest(package)))
    import learning
    results.extend(learning.packages(db))
    return results
