"""Read-only access to historical measurements. Never import approval into the working queue."""
from contextlib import closing
import json
from pathlib import Path
import campaign as c
from campaign import e,BASE,HERE,sha,graph

def load():
    raise ValueError("Historical pilot evidence is not distributed")
def scores():
    return {}
def replay(db):
    raise ValueError("Historical pilot evidence is not distributed")

def patch_pins(out):
    pins={}
    for step,name in (("compatibility","api.patch"),("behavior","fixture.patch")):
        if out.get(step,{}).get("accepted"):
            pins[name]=out[step]["report"]["patch"]
    if out.get("implementation",{}).get("accepted"):
        pins["repository.patch"]=out["implementation"]["patch_sha"]
    if out.get("patch",{}).get("accepted"):
        a=out["patch"]["attempts"][-1]
        pins[a["strategy"]+".patch"]=a["patch_sha"]
    if "delta" in out.get("build",{}) and "bundle" in out["build"]:
        pins["estimator.patch"]=out["build"]["delta"]
    return pins


def read_artifact(s,j,name,pin):
    if Path(name).name!=name:raise ValueError("Unexpected artifact name")
    path=c.f.boundary.destination(s.root,s.root/"artifacts"/j/name)
    if not path.is_file() or path.stat().st_size>4_000_000:raise ValueError("Missing or oversized artifact")
    data=path.read_bytes()
    if e.hashlib.sha256(data).hexdigest()!=pin:raise ValueError("Artifact drift")
    return data


def payload(s,j,out):
    result={}
    if "records" in out:
        for name,pin in out["records"]["files"].items():
            result[name]=read_artifact(s,j,name,pin)
    for name,pin in patch_pins(out).items():
        key=name if name in ("estimator.patch","fixture.patch","api.patch") else "change.patch"
        result[key]=read_artifact(s,j,name,pin)
    if "bundle" in out.get("build",{}):
        result["Estimator.zip"]=read_artifact(s,j,"Estimator.zip",out["build"]["bundle"])
    if "files" in out.get("worksheet",{}):
        for name in ("Time budget.html","timings.json"):
            result[name]=read_artifact(s,j,name,out["worksheet"]["files"][name])
    if "delivery" in out:result["Mission.md"]=out["delivery"]["document"].encode()
    if "document" in out:result["deliverable.md"]=out["document"]["document"].encode()
    if "creation" in out:
        code=out["creation"].get("receipt",{}).get("result",out["creation"]).get("code")
        if code:result["source.py.txt"]=code.encode()
    return result


def release(s,db,j):
    """Publish one whole review directory. No repository writes or live authority."""
    import tempfile
    if s.inspection:raise ValueError("Inspection only")
    row,runs=s.read(db,j)
    if row["state"]!="approved_for_review_copy":raise ValueError("Approval needed")
    seal=c.digest([r["seal"] for r in runs])
    def decision():
        vote=db.execute("select seal,decision from decisions where job=? and step='release'",(j,)).fetchone()
        if not vote or vote["decision"]!="approve" or vote["seal"]!=seal or s.read(db,j)!=(row,runs):
            raise ValueError("Review decision or evidence changed")
    decision()
    plan,out,_,_=s.audit(row,runs,True)
    if len(out)!=len(plan["tasks"]) or any(x.get("accepted") is False for x in out.values()):
        raise ValueError("Missing or rejected milestones")
    dest=c.f.boundary.destination
    stage=dest(s.root,s.root/"approved"/j)
    reviewed=payload(s,j,out)
    pack=dict(reviewed)
    manifest=dict(version="review-copy/2",job=j,decision=seal,deployed=False,
        custody="shared",independent_acceptance=False,plan=c.digest(plan),pins=json.loads(row["pins"]),
        files={k:e.hashlib.sha256(v).hexdigest() for k,v in pack.items()})
    if out.get("compatibility",{}).get("accepted"):
        report=out["compatibility"]["report"]
        if not report["mutations_rejected"] or report["unresolved"] or report["remaining_provider_uses"]:
            raise ValueError("Incomplete review")
        params=next(t["params"] for t in plan["tasks"] if t["id"]=="compatibility")
        manifest["api"]=dict(report=report,contract=params)
        # This request contains no tests or workspace paths. The cases and
        # evaluator stay with a separately authorized reviewer.
        request=dict(schema="challenge-request/1",phase="post-hoc",candidate=report["patch"],
            base=params["revision"],issue=params["issue"],source=params["scope"]["source"],
            plan=manifest["plan"],receipt=report["receipt"],scope=params["scope"]["edits"],
            witnesses=params["scope"]["unchanged"],acceptance=params["scope"]["observable"],
            return_fields=["reviewer","custody","case_commitment","evaluator_sha256","environment",
                           "candidate","observed","expected","failed_callers","verdict"],
            authorization=False,blind=False)
        pack["challenge.json"]=json.dumps(request,indent=2,sort_keys=True).encode()
        manifest["files"]["challenge.json"]=e.hashlib.sha256(pack["challenge.json"]).hexdigest()
    pack["approval.json"]=json.dumps(manifest,indent=2,sort_keys=True).encode()

    def validate(folder):
        if set(p.name for p in dest(s.root,folder).iterdir())!=pack.keys():
            raise ValueError("Review set changed")
        for name,data in pack.items():
            path=dest(s.root,folder/name)
            if path.stat().st_size!=len(data) or path.read_bytes()!=data:
                raise ValueError("Review copy drift")
        decision()
        s.audit(row,runs)
        if payload(s,j,out)!=reviewed:
            raise ValueError("Changed release input")
        c.f.boundary.authorize(s.root,plan)

    stage.parent.mkdir(parents=True,exist_ok=True)
    if not stage.exists():
        with tempfile.TemporaryDirectory(dir=stage.parent) as tmp:
            draft=dest(s.root,Path(tmp)/"review")
            for name,data in pack.items():
                c.f.boundary.authorize(s.root,plan)
                e.write_once(dest(s.root,draft/name),data)
            validate(draft)
            draft.rename(dest(s.root,stage))
    validate(stage)
    return str(stage)
