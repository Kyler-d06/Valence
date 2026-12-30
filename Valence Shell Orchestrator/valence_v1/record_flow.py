"""Scoped record missions. All effects belong to the existing Valence review ledger."""
import csv
import ntpath
from pathlib import Path
import re

import engineering as eng
from engineering import f, sha, digest
import repository_flow as rf
import record_changes as worker
import record_referee as referee
import operations_twin,record_worksheet
import mission_actions as ma

PARAM=dict(repo=str,revision=str,request=str,source=dict)
NAME=r"[A-Za-z][A-Za-z0-9_-]{0,39}"
FIELD=worker.FIELD
JSON=rf"({NAME}\.json)"
CSV=rf"({NAME}\.csv)"
PY=rf"({NAME}\.py)"
NUM=r"(0|[1-9][0-9]{0,7})"
PATTERNS={
    "config":rf"(?:Set|Change|Update) ({FIELD}) from {NUM} to {NUM} in {JSON} and {JSON}",
    "cli":rf"(?:Set|Change|Update) --({FIELD}) from {NUM} to {NUM} in ({NAME}\.py) and {JSON}",
    "alias":rf"Copy ({FIELD}) to ({FIELD}) in {JSON} and {JSON} keeping \1",
    "group":rf"Combine {CSV} and {CSV} then total ({FIELD}) by ({FIELD})( and omit zero totals)? into {CSV}(?: then chart it in ({NAME}\.html))?",
    "stock":rf"Plan stock from {CSV} and {CSV} with lead ([1-9][0-9]?) days into ({NAME}\.html)",
    "convert":rf"Convert {JSON} and {JSON} to {CSV} preserving order",
    "legacy_reader":rf"Update {PY} to accept both ({FIELD}) and legacy ({FIELD}) (without changing) {PY}",
    "safe_int":rf"Repair {PY} so malformed integers return None (without changing) valid integer parsing",
    "bool_flag":rf"Add boolean --({FIELD}) with default false to {PY} and update {JSON}",
    "verbose_flag":rf"Add --(verbose) to {PY} and update {JSON}",
    "natural_group":rf"Total the ({FIELD}) column by ({FIELD}) across {CSV} and {CSV}, preserving the input files; write the result to {CSV}",
}
READ="git.records.v1"
CALC="coding.records.v1"
WRITE="review.records.v1"

def adapter(name):
    operations={READ:("read committed blobs","registered Git workspace","records/1"),
                CALC:("deterministic data transform","memory only","candidate/1"),
                WRITE:("stage checked outputs","job artifacts only","files/1")}
    action,scope,output=operations[name]
    return dict(schema="adapter/1",action=action,scope=scope,output=output,
        status="review only",transport="local",endpoints=[],credentials=[],retries=0,
        idempotence="same job and bytes or hold",revocation="workspace grant or source drift",
        budget="job deadline, zero calls, 48 KB source, 160 KB result",verifier=sha(Path(referee.__file__)),
        dependencies={path.name:sha(path) for path in pins({})})

def correction(last,q):
    m=re.fullmatch(r"(?i)(?:actually,? |instead )?(?:set|change) it to (0|[1-9][0-9]{0,7})",q)
    if not m or last.get("route")!="records":
        return
    old=last["request"]
    spec=checked(old)
    if spec["family"] not in ("cli","config"):
        return
    span=spec["spans"][2]
    return old[:span["start"]]+m[1]+old[span["end"]:]

def parse(q,*,courtesy=True):
    if len(q)>500:
        return
    for family,pattern in PATTERNS.items():
        prefix=r"(?:Please |For review, )?" if courtesy else ""
        match=re.fullmatch(prefix+pattern,q,flags=re.ASCII|re.I)
        if not match:
            continue
        g=match.groups()
        omit=False
        guard_spans=[]
        if family=="legacy_reader":
            a,new,old,clause,b=g
            args=[new,old];inputs=[a,b];outputs=[a];guard_spans=[4]
        elif family=="safe_int":
            a,clause=g
            args=[];inputs=[a];outputs=[a];guard_spans=[2]
        elif family in ("bool_flag","verbose_flag"):
            flag,a,b=g
            args=[flag];inputs=[a,b];outputs=[a,b];family="bool_flag"
        elif family=="natural_group":
            value,key,a,b,out=g
            args=[value,key];inputs=[a,b];outputs=[out];family="group"
        elif family=="group":
            a,b,value,key,flag,out,chart=g
            args=[value,key]
            outputs=[out,chart] if chart else [out]
            omit=bool(flag)
        elif family in ("stock","convert"):
            a,b=g[:2]
            args=[int(g[2])] if family=="stock" else []
            outputs=[g[-1]]
        else:
            a,b=g[-2:]
            outputs=[a,b]
            args=[g[0],g[1]] if family=="alias" else [g[0],int(g[1]),int(g[2])]
            if family=="alias" and q.split()[-1]!=g[0]:
                return
        if family not in ("legacy_reader","safe_int","bool_flag"):
            inputs=[a,b]
        # New output paths must be unique and absent; in-place artifacts may be
        # review copies of their input, and witness inputs are never outputs.
        paths=inputs+[x for x in outputs if x not in inputs]
        if (len(set(x.casefold() for x in paths))!=len(paths) or len(set(outputs))!=len(outputs)
            or (family in ("group","stock","convert") and any(x.casefold() in {p.casefold() for p in inputs} for x in outputs)) or
            any(ntpath.isreserved(x) or x.rsplit(".",1)[1]!=x.rsplit(".",1)[1].lower()
                or x.lower() in ("approval.json","challenge.json","timings.json") for x in paths)):
            return
        data=dict(version="records/1",objective=q,family=family,parameters=args,
                    inputs=inputs,outputs=outputs,omit_zero=omit,
                    spans=[dict(start=match.start(i),end=match.end(i),text=v)
                           for i,v in enumerate(g,1) if v is not None],
                    preserve="all other fields and sources",unresolved=[],timing="on reviewed start",
                    prohibited=["apply","execute target","network"],side_effect="review files",
                    limits=dict(source_bytes=48000,output_bytes=160000,rows_per_csv=500,
                                disk_free_mib=512,calls=0,tokens=0,parallel=1))
        if guard_spans:
            data["guard_clauses"]=[dict(start=match.start(i),end=match.end(i),text=match[i]) for i in guard_spans]
        return data

def checked(q):
    spec=parse(q)
    if not spec:
        raise ValueError("Unsupported or incomplete file contract. Choose an exact Records example.")
    return spec

def current(repo,spec,source):
    for name in set(spec["inputs"]+spec["outputs"]):
        path=f.boundary.destination(repo,repo/name)
        if name in source:
            if not path.is_file() or path.stat().st_size>48000 or sha(path)!=source[name]:
                raise ValueError("Changed target. Review committed bytes for "+name)
        elif path.exists():
            raise ValueError("New output must be absent in the workspace")

def read(repo,revision,spec):
    if not re.fullmatch("[a-f0-9]{40,64}",revision):
        raise ValueError("Bad Git revision")
    names=sorted(set(spec["inputs"]+spec["outputs"]))
    tree=rf.code.git(repo,"ls-tree","-lz",revision,"--",*names)
    src={}
    total=0
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        meta,raw=entry.split(b"\t",1)
        mode,kind,oid,size=meta.split()
        name=raw.decode()
        if name not in spec["inputs"] or mode not in (b"100644",b"100755") or kind!=b"blob":
            raise ValueError("Expected ordinary committed inputs and absent new outputs")
        total+=int(size)
        if total>48000:
            raise ValueError("Choose at most 48 KB of input")
        data=rf.code.git(repo,"cat-file","blob",oid.decode())
        if len(data)!=int(size):
            raise ValueError("Git blob changed")
        src[name]=data.decode("utf-8")
    if set(src)!=set(spec["inputs"]):
        raise ValueError("Missing committed input. Check both paths and capitalization.")
    source=hashes(src)
    current(repo,spec,source)
    try:
        worker.preflight(spec,src)
    except csv.Error as exc:
        raise ValueError("Malformed CSV") from exc
    return src,source

def hashes(files):
    return {k:rf.code.sha(v.encode()) for k,v in files.items()}

def pins(p):
    import record_experience,planner
    return [Path(m.__file__) for m in (worker,referee,worker.feature_records,referee.feature_record_referee,rf,rf.code,eng.coding,eng,ma,record_experience,
        operations_twin,record_worksheet,planner)]+[Path(__file__)]

def intake(p,c):
    spec=checked(p["request"])
    src,source=read(Path(p["repo"]),p["revision"],spec)
    if source!=p["source"]:
        raise ValueError("Stale input hashes")
    return dict(records=src,identity=digest(p))

def bound(p,c):
    spec=checked(p["request"])
    before=c["parents"]["read"]
    if before["identity"]!=digest(p) or hashes(before["records"])!=p["source"]:
        raise ValueError("Input or scope mismatch")
    return spec,before["records"]

def calculate(p,c):
    spec,src=bound(p,c)
    return dict(candidate=worker.transform(spec,src),identity=digest(p))

def check_calc(p,r,c):
    spec,src=bound(p,c)
    return digest(r)==digest(dict(candidate=referee.reference(spec,src),identity=digest(p)))

def receipt(p,files):
    prefix="Simulated inventory · " if checked(p["request"])["family"]=="stock" else ""
    return dict(accepted=True,files=hashes(files),identity=digest(p),
                summary=prefix+"CPU · separate data reference passed · review files only · "+
                    ", ".join(f"{k} ({len(v.encode())} bytes)" for k,v in sorted(files.items())))

def stage(p,c):
    spec,src=bound(p,c)
    result=c["parents"]["transform"]
    if not check_calc(p,result,c):
        raise ValueError("Rejected intermediate result")
    files=worker.render(spec,result["candidate"])
    if sum(len(v.encode()) for v in files.values())>160000 or not referee.verify(spec,src,files):
        raise ValueError("Artifact outside verified contract")
    for name,text in files.items():
        current(Path(p["repo"]),spec,p["source"])
        ma.save(c,name,text.encode())
    return receipt(p,files)

def verify(p,r,c):
    spec,src=bound(p,c)
    files={}
    for name in spec["outputs"]:
        path=ma.path(c,name)
        if not path.is_file() or path.stat().st_size>160000:
            return False
        files[name]=path.read_bytes().decode()
    return r==receipt(p,files) and referee.verify(spec,src,files)

def register(s):
    s.actions[READ]=f.Action(PARAM,dict(records=dict,identity=str),pins,intake,lambda p,r,c:r==intake(p,c))
    s.actions[CALC]=f.Action(PARAM,dict(candidate=dict,identity=str),pins,calculate,check_calc)
    s.actions[WRITE]=f.Action(PARAM,dict(accepted=bool,files=dict,identity=str,summary=str),pins,stage,verify)

def steps(p):
    return [f.step("read",READ,params=p),f.step("transform",CALC,["read"],p),
            f.step("records",WRITE,["read","transform"],p)]

def prepare(s,q,repo):
    spec=checked(q)
    if str(repo) not in f.boundary.spaces(s.root).values() or str(repo).startswith("\\\\") or repo.resolve(strict=True)!=repo:
        raise ValueError("Choose a registered local Git workspace")
    rev=rf.code.git(repo,"rev-parse","HEAD").decode().strip()
    p=dict(repo=str(repo),revision=rev,request=q,source={})
    f.boundary.authorize(s.root,dict(tasks=steps(p)))
    p["source"]=read(repo,rev,spec)[1]
    detail=" (store_true, default false in CLI and linked JSON)" if spec["family"]=="bool_flag" else ""
    return steps(p),"Verify scoped "+spec["family"]+detail+" against a separate reference. Preserve all other fields and sources."

def validate(plan):
    tasks=plan["tasks"]
    p=tasks[0]["params"]
    spec=checked(p["request"])
    m=plan["mission"]
    if set(p["source"])!=set(spec["inputs"]) or plan["objective"]!=p["request"]:
        raise ValueError("Source or objective drift")
    if (m.get("spec")!=spec or m["artifacts"]!=["Mission.md",*spec["outputs"]] or
        len(tasks)!=4 or tasks[:3]!=steps(p) or tasks[3]!=f.step("delivery","knowledge.export.v1",
              ["read","transform","records"],dict(title=plan["objective"])) or
        m["nodes"]!=[dict(recipe="records",input=p["request"],after=-1,gate="always",review=False)]):
        raise ValueError("Record mission scope or dependency drift")
    current(Path(p["repo"]),spec,p["source"])
