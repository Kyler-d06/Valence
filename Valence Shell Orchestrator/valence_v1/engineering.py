"""Reviewed engineering adapters shared by Valence and the evaluation laboratory."""
import difflib, json, sys, re, hashlib, time, sqlite3
from pathlib import Path
from contextlib import closing
import flows as f
from capacity import HERE,BASE
sys.path.insert(0,str(BASE/"Reward Engine"))
import engineering_rank as reward
import maintenance_design as designer
import compiler_repair as coding
import compiler_audit as oracle
import note_lookup as lookup
import evidence_graph as graph
from goal_engine import sha,digest

TERMS=["verification","coding","research","latency","held","model","test","replay"]
PARAM={"path":str,"sha":str,"revision":str,"name":str}
def files(p):
    return [Path(__file__),*[Path(x.__file__) for x in (oracle,coding,designer,designer.topics,reward)],Path(p["path"])]

def source(p):
    path=Path(p["path"])
    if path.stat().st_size>160000 or path.is_symlink():raise ValueError("Size or link")
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=p["sha"]:raise ValueError("Changed input")
    return data

def inspect(p,ctx):
    data=source(p)
    issues=[list(x) for x in oracle.diagnostics(data)]
    if not issues:raise ValueError("No demonstrated failure")
    return dict(issues=issues,score=reward.score(issues,len(data)),bytes=len(data))

def design(p,ctx):
    return {"proposal":designer.challenge(ctx["parents"]["inspect"]["issues"],ctx["parents"]["knowledge"]["notes"])}

def knowledge_files(p):
    return [Path(__file__),*graph.snapshot_paths(BASE/"Knowledge")]


def get_notes(p,ctx):
    folder=(BASE/"Knowledge").absolute()
    notes,pins=graph.fresh_search(folder,p["query"])
    # Real scheduler contexts bind the entire eligible corpus, rather than only
    # returned citations. A direct caller without a job gets current evidence only.
    if "job" in ctx:
        with closing(sqlite3.connect(ctx["root"]/"work.sqlite")) as db:
            row=db.execute("select pins from jobs where id=?",(ctx["job"],)).fetchone()
        if row is None:
            raise ValueError("Missing Knowledge job pins")
        expected={k:v for k,v in json.loads(row[0]).items()
                  if Path(k).parent in (folder,folder/"Autonomy") and Path(k).suffix.casefold()==".md"}
        if pins!=expected:
            raise ValueError("Knowledge snapshot differs from job pins")
    return {"notes":[n for n in notes if n["note"]!="Autonomous Infrastructure.md"]}


def check_notes(p,r,ctx):
    try:
        return r==get_notes(p,ctx)
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error):
        return False

def write_once(path,blob):
    import os, tempfile
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.resolve()!=path.absolute():raise ValueError("Redirected artifact")
    if path.exists():
        if path.read_bytes()!=blob:raise ValueError("Artifact conflict")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as tmp:
        temp=Path(tmp.name)
        tmp.write(blob)
    try:
        try:os.link(temp,path)
        except FileExistsError:
            if path.read_bytes()!=blob:raise ValueError("Artifact conflict")
    finally:temp.unlink()

def patch(before,after,name):
    diff=difflib.diff_bytes(difflib.unified_diff,before.splitlines(True),after.splitlines(True),
                            ("a/"+name).encode(),("b/"+name).encode())
    return b"".join(x if x.endswith(b"\n") else x+b"\n\\ No newline at end of file\n" for x in diff)

def repair(p,ctx):
    data=source(p)
    summary=ctx["parents"]["design"]["proposal"]
    issues=ctx["parents"]["inspect"]["issues"]
    attempts=[]
    folder=ctx["root"]/"artifacts"/ctx["job"]
    for mode in summary["actions"]:
        f.compute.admit(ctx["root"])
        start=time.perf_counter()
        ctx["guard"]()
        after,rev=coding.propose(data,issues,mode)
        try:
            report=oracle.inspect_pair(data,after)
        except (SyntaxError,UnicodeError,ValueError) as exc:
            report=dict(accepted=False,error=type(exc).__name__,sha=hashlib.sha256(after).hexdigest())
        delta=patch(data,after,p["name"])
        ctx["guard"]()
        write_once(f.boundary.destination(ctx["root"],folder/(mode+".py.txt")),after)
        ctx["guard"]()
        write_once(f.boundary.destination(ctx["root"],folder/(mode+".patch")),delta)
        attempts.append(dict(strategy=mode,worktree_base=rev,report=report,patch_sha=hashlib.sha256(delta).hexdigest(),
            seconds=time.perf_counter()-start,next_goal="" if report["accepted"] else summary["alternative"]
                if mode=="raw" else "Review unmatched literal syntax with a human"))
        if report["accepted"]:break
    return dict(attempts=attempts,accepted=bool(attempts and attempts[-1]["report"]["accepted"]),
                question="" if attempts else summary["question"])

def verify_repair(p,r,ctx):
    data=source(p)
    folder=ctx["root"]/"artifacts"/ctx["job"]
    actions=ctx["parents"]["design"]["proposal"]["actions"]
    if len(r["attempts"])>len(actions):return False
    passed=False
    for i,a in enumerate(r["attempts"]):
        if passed or a["strategy"]!=actions[i]:return False
        name=actions[i]
        after=(folder/(name+".py.txt")).read_bytes()
        delta=(folder/(name+".patch")).read_bytes()
        if delta!=patch(data,after,p["name"]) or hashlib.sha256(delta).hexdigest()!=a["patch_sha"]:return False
        if hashlib.sha256(after).hexdigest()!=a["report"]["sha"]:return False
        try:
            check=oracle.inspect_pair(data,after)
            if check!=a["report"]:return False
            passed=check["accepted"]
        except (SyntaxError,ValueError,UnicodeError):
            if a["report"]["accepted"]:return False
    return r["accepted"]==passed and (passed or len(r["attempts"])==len(actions))

def corpus():
    return sorted(p for p in (BASE/"Knowledge").glob("*.md") if not p.is_symlink()
                  and p.name!="Autonomous Infrastructure.md" and p.stat().st_size<=512000)

def perf_files(p):return [Path(__file__),Path(lookup.__file__),*corpus()]

def check_perf(p,r,ctx):return lookup.replay(corpus(),p["terms"],r)

def foundry(s):
    with closing(s.connect()) as db:
        rows=db.execute("select id,state from jobs where json_extract(plan,'$.name')='lookup-benchmark' order by created desc").fetchall()
        for j,state in rows:
            if state in ("held","rejected","cancelled"):return "quarantined",j
            if state not in ("review","approved_for_review_copy"):continue
            try:
                _,out,_,_=s.audit(*s.read(db,j),True)
                if out["benchmark"]["accepted"]:return "verified",j
            except Exception:pass
            return "quarantined",j
    return "experimental",None

def reuse(p,ctx):
    status,j=foundry(scheduler(ctx["root"]))
    if status!="verified" or p["proof"]!=j:raise ValueError("No current benchmark")
    return dict(matches=lookup.lookup(corpus(),p["terms"]),using=lookup.MANIFEST["key"])

def reuse_check(p,r,ctx):
    return (foundry(scheduler(ctx["root"]))==("verified",p["proof"]) and
        r["using"]==lookup.MANIFEST["key"] and r["matches"]==lookup.reference(corpus(),p["terms"]))

def scheduler(root):
    actions=f.catalog()
    actions.update({
        "knowledge.search":f.Action({"query":str},{"notes":list},knowledge_files,get_notes,check_notes),
        "experimenter.inspect":f.Action(PARAM,{"issues":list,"score":float,"bytes":int},files,inspect,lambda p,r,c:inspect(p,c)==r),
        "designer.challenge":f.Action({},{"proposal":dict},lambda p:[Path(designer.__file__)],design,lambda p,r,c:design(p,c)==r),
        "coding.compiler.v1":f.Action(PARAM,{"attempts":list,"accepted":bool,"question":str},files,repair,verify_repair),
        "experimenter.lookup":f.Action({"terms":list},{"times":list,"answers":list,"accepted":bool,"reads":list},
            perf_files,lambda p,c:lookup.measure(corpus(),p["terms"]),check_perf),
        "knowledge.literal.v1":f.Action({"terms":list,"proof":str},{"matches":list,"using":str},perf_files,reuse,reuse_check)
    })
    s=f.Scheduler(root,actions)
    s.managed=True
    s.scoped=s.root==HERE/"var/autonomy" or (s.root/"workspaces.json").is_file()
    return s

def plan(p):
    return dict(version=1,name="compiler-repair",objective="Remove compiler warnings in "+p["name"],tasks=[
        f.step("knowledge","knowledge.search",params={"query":"Python repair compiler regression"}),
        f.step("inspect","experimenter.inspect",params=p),
        f.step("design","designer.challenge",["inspect","knowledge"]),
        f.step("patch","coding.compiler.v1",["inspect","design"],p)])

def performance():
    return dict(version=1,name="lookup-benchmark",objective="Reduce repeated Markdown reads",tasks=[
        f.step("knowledge","knowledge.search",params={"query":"repeated read performance"}),
        f.step("benchmark","experimenter.lookup",["knowledge"],{"terms":TERMS})])

def consume(s):
    state,j=foundry(s)
    if state!="verified":raise ValueError("No verified lookup")
    return dict(version=1,name="research-evidence",objective="Researcher locates related evidence",tasks=[
        f.step("evidence","knowledge.literal.v1",params={"terms":["constraints","trial","Desktop"],"proof":j}),
        f.step("source","researcher.source",["evidence"])])

def discover(repo,limit=500):
    root=Path(repo).resolve(strict=True)
    if not (root/".git").exists():raise ValueError("Select a Git root")
    rev=coding.git(root,"rev-parse","--verify","HEAD").decode().strip()
    blobs={}
    for item in coding.git(root,"ls-tree","-rz",rev).decode().split("\0"):
        if not item.endswith(".py"):continue
        meta,path=item.split("\t",1)
        mode,kind,h=meta.split()
        if mode in ("100644","100755"):blobs[path]=h
    options=[]
    for name in list(blobs)[:limit]:
        if not re.fullmatch(r"[\w ./-]{1,180}",name) or ".." in name:continue
        path=root/name
        if not path.is_file() or path.resolve()!=path or path.stat().st_size>160000:continue
        data=path.read_bytes()
        header=f"blob {len(data)}\0".encode()
        algorithm="sha256" if len(blobs[name])==64 else "sha1"
        if hashlib.new(algorithm,header+data).hexdigest()!=blobs[name]:continue
        try:issues=oracle.diagnostics(data)
        except (SyntaxError,UnicodeError,ValueError):continue
        if issues:options.append((reward.score(issues,len(data)),dict(path=str(path),sha=sha(path),revision=rev,name=name)))
    return sorted(options,key=lambda x:(-x[0],x[1]["name"]))
