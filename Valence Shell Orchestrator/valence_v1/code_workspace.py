"""Coding conversation source snapshots. Only user-selected UTF-8 files, no raw host paths."""
import json,re
from pathlib import Path,PurePosixPath
from uuid import uuid4
import code_factory
import coding_controls as cc
import fixture as fx
from coding.snapshot import ALLOW,SKIP,plain,digest

CREATIONS=code_factory.ROOT/"creations"
from code_file_rules import MAX_BYTES,MAX_FILES,RESERVED,BLOCK,path_ok,validate_files

def attach(engine,name,files):
    if type(name) is not str or not 1<=len(name.strip())<=80 or any(ord(ch)<32 for ch in name):
        raise ValueError("Invalid workspace name")
    data=validate_files(files)
    manifest={k:digest(v) for k,v in sorted(data.items())}
    ident=digest(fx.canonical({"name":name.strip(),"manifest":manifest}).encode())[:32]
    # Only trusted state directory, never read a path supplied by an HTTP client.
    sources=code_factory.studio.SOURCES.absolute()
    sources.mkdir(parents=True,exist_ok=True)
    if sources.resolve()!=sources:raise ValueError("Redirected snapshot root")
    dest=sources/ident
    if not dest.exists():
        tmp=sources/("pending-"+uuid4().hex)
        tmp.mkdir()
        for rel,raw in data.items():
            p=plain(tmp,rel);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        if code_factory.studio.manifest(tmp)!=manifest:raise ValueError("Snapshot hash mismatch")
        try:tmp.rename(dest)
        except FileExistsError:pass  # another identical snapshot may have won
    if dest.resolve()!=dest or code_factory.studio.manifest(dest)!=manifest:raise ValueError("Frozen snapshot changed")
    with engine.db() as db:
        db.execute("INSERT OR IGNORE INTO coding_projects(id,name,manifest) VALUES(?,?,?)",(ident,name.strip(),fx.canonical(manifest)))
        row=db.execute("SELECT name,manifest FROM coding_projects WHERE id=?",(ident,)).fetchone()
        if row["name"]!=name.strip() or json.loads(row["manifest"])!=manifest:raise ValueError("Workspace mismatch")
    return {"workspace_id":ident,"files":len(manifest)}

def projects(db):
    return [dict(id=r["id"],name=r["name"],files=len(json.loads(r["manifest"]))) for r in
            db.execute("SELECT id,name,manifest FROM coding_projects ORDER BY rowid DESC")]

def chat(engine,data):
    if set(data) not in ({"action","workspace_id","prompt","request_id"},{"action","workspace_id","prompt","request_id","settings"}) or type(data["prompt"]) is not str or not 1<=len(data["prompt"].strip().encode())<=1100 or type(data["request_id"]) is not str or not re.fullmatch("[a-f0-9]{32}",data["request_id"]):
        raise ValueError("Invalid coding brief")
    wid=data["workspace_id"]
    if wid=="new":
        task={"kind":"build","prompt":data["prompt"].strip(),"workspace_id":"new"}
    else:
        if type(wid) is not str or not re.fullmatch("[a-f0-9]{32}",wid):raise ValueError("Select a frozen workspace")
        with engine.db() as db:
            row=db.execute("SELECT manifest FROM coding_projects WHERE id=?",(wid,)).fetchone()
        if not row:raise ValueError("Unknown workspace")
        manifest=json.loads(row["manifest"]);dest=code_factory.studio.SOURCES/wid
        if dest.resolve()!=dest or code_factory.studio.manifest(dest)!=manifest:raise ValueError("Frozen workspace changed")
        task={"kind":"repair","prompt":data["prompt"].strip(),"workspace_id":wid,
              "source_id":wid,"sources":manifest,"targets":[]}
    if "settings" in data:task["settings"]=cc.validate(data["settings"])
    key=code_factory.studio.register(task,code_factory.CATALOG)
    code_factory.refresh()
    job,attempt=engine.enqueue(key,data["request_id"])
    return {"job_id":job,"attempt_id":attempt}

def metadata(profile):
    r=code_factory.REGISTERED.get(profile,{})
    if r.get("mode")!="studio":return None
    t=r["task"]
    if "workspace_id" not in t:return None
    return {"workspace_id":t["workspace_id"],"prompt":t["prompt"],"kind":t["kind"],"settings":t.get("settings",cc.DEFAULT)}

def approved_output(engine,data):
    # Explicitly adopt a current, approved staged result, not the original repository.
    if set(data)!={"action","job_id","attempt_id","receipt_id"} or any(type(data[k]) is not int or data[k]<1 for k in ("job_id","attempt_id")) or type(data["receipt_id"]) is not str:raise ValueError("Invalid adoption request")
    view=engine.snapshot()
    job=next((j for j in view["jobs"] if j["id"]==data["job_id"]),None)
    if not job:raise ValueError("Unknown job")
    a=job["attempts"][0];r=a.get("receipt") or {}
    if a["id"]!=data["attempt_id"] or a["state"]!="completed" or r.get("id")!=data["receipt_id"] or r.get("decision")!="approve" or r.get("stale"):
        raise ValueError("Approve the exact current passing receipt before adopting its staged output")
    pack=json.loads(a["contents"]["package"])
    if pack.get("studio")!=1:raise ValueError("Only studio repositories can be adopted")
    repo=engine.root/"runs"/str(a["id"])/"repo"
    if code_factory.studio.manifest(repo)!=pack["hashes"]:raise ValueError("Staged output changed")
    files=[]
    for rel,sha in pack["hashes"].items():
        raw=plain(repo,path_ok(rel)).read_bytes()
        if digest(raw)!=sha:raise ValueError("Staged artifact changed")
        files.append({"path":rel,"text":raw.decode("utf8")})
    return job,a,pack,files

def output_name(title,job_id,attempt_id):
    slug=re.sub(r"[^a-z0-9]+","-",str(title).lower()).strip("-")[:64].rstrip("-") or "coding-project"
    return f"project-{slug}--j{job_id:04d}-a{attempt_id:04d}"

def adopt(engine,data):
    job,a,pack,files=approved_output(engine,data)
    label=(str(pack.get("plan",{}).get("title","Coding project"))[:50]).strip()
    label=re.sub(r"[\x00-\x1f]"," ",label)
    return attach(engine,f"{label} (J{job['id']:04d}-A{a['id']:04d})",files)

def creation_path(job_id,attempt):
    # Name the user-facing copy from the recorded plan, never from a client-supplied path.
    try:
        pack=json.loads(attempt.get("contents",{}).get("package","{}"))
        if pack.get("studio")!=1:return None
        root=CREATIONS.absolute()
        dest=root/output_name(pack.get("plan",{}).get("title","Coding project"),job_id,attempt["id"])
        if root.resolve()!=root or dest.resolve()!=dest:return None
        return {"path":str(dest),"saved":dest.is_dir()}
    except (ValueError,TypeError,KeyError,OSError):return None

def export(engine,data):
    job,a,pack,files=approved_output(engine,data)
    root=CREATIONS.absolute()
    root.mkdir(exist_ok=True)
    if root.resolve()!=root:raise ValueError("Redirected export root")
    dest=root/output_name(pack.get("plan",{}).get("title","Coding project"),job["id"],a["id"])
    expected=pack["hashes"]
    if not dest.exists():
        tmp=root/("pending-"+uuid4().hex)
        tmp.mkdir()
        for entry in files:
            p=plain(tmp,path_ok(entry["path"]))
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(entry["text"].encode("utf8"))
        if code_factory.studio.manifest(tmp)!=expected:raise ValueError("Export hash mismatch")
        try:tmp.rename(dest)
        except FileExistsError:pass
    if dest.resolve()!=dest or code_factory.studio.manifest(dest)!=expected:raise ValueError("Named export already exists but differs; original left unchanged")
    return {"path":str(dest),"files":len(expected)}

