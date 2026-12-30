"""A review-only migration subflow for RSI Coding. The scheduler owns all work."""
import ast, re, json, keyword, sys, time
from pathlib import Path
from contextlib import closing
import engineering as e, proposal_guard as worker, api_referee as referee
import experimental_design as design
import repository as repo, impact_index as impact

def contract(files,issue):
    m=re.fullmatch(r"(alias|rename) ([a-zA-Z]\w*) to ([a-zA-Z]\w*) in (.+\.py)",issue)
    if not m:raise ValueError("Use rename OLD to NEW in module.py or alias OLD to NEW in module.py")
    op,old,new,target=m.groups()
    repo.validate(target)
    if any(keyword.iskeyword(x) or not x.isascii() or x in ("bool","sorted","len","str") for x in (old,new)) or new==old:
        raise ValueError("Unsafe or conflicting API name")
    if target not in files or target.endswith("__init__.py") or not all(x.isidentifier() for x in repo.module(target).split(".")):
        raise ValueError("Choose a committed Python provider")
    base=repo.index(files,old)
    owner=""
    body=repo.parse(files[target]).body
    if len(body)==1 and isinstance(body[0],ast.ClassDef):
        owner=body[0].name
        if op!="rename" or old in (owner,"str","self") or new in (owner,"str","self"):
            raise ValueError("Unsupported method contract")
        referee.method(body[0],old)
    if base["skipped"] or (owner or old) not in base["symbols"][target] or new in base["symbols"][target]:
        raise ValueError("Unparsed files or conflicting provider")
    graph=impact.analyze(files,old,base)
    if graph["ambiguities"] or graph["unknown_count"]:
        raise ValueError("Unresolved imports: "+str((graph["ambiguous"]+graph["unknown"])[:3]))
    bindings=impact.migration(files,target,owner or old,new)
    if owner:
        for path,data in files.items():
            if path==target or not data.strip():continue
            b=bindings.get(path)
            if not b or b["origin"]!=target or b["symbol"]!=owner or path.endswith("__init__.py"):
                raise ValueError("Unresolved class consumer "+path)
            b["style"]="qualified"
    qualified=[k for k,v in bindings.items() if v["style"]=="qualified"]
    edits={target:repo.sha(files[target])}
    frozen={}
    for k,v in bindings.items():
        (frozen if v["style"]=="witness" else edits)[k]=repo.sha(files[k])
    if len(frozen)>12 or sum(len(files[p]) for p in frozen)>60000:raise ValueError("Too many transitive callers")
    if not 2<=len(edits)<=12 or sum(len(files[p]) for p in edits)>60000:raise ValueError("Require 1–11 direct consumers and at most 60 KB")
    if len({p.casefold() for p in files})!=len(files):raise ValueError("Path collision")
    for p in edits|frozen:
        repo.validate(p)
        if b"\x00" in files[p] or re.search(rb"coding[:=]",files[p][:250]):raise ValueError("Unsupported encoding")
    return dict(version="api/3",owner=owner,disposition="compatibility only" if op=="alias" else "scoped references only",bindings=bindings,source=referee.digest({k:repo.sha(v) for k,v in files.items()}),
        evaluator=referee.commitment(),unresolved=[],prior="New API absent",observable="All scoped forwarding results and errors preserved",op=op,target=target,old=old,new=new,edits=edits,qualified=sorted(qualified),
        tests=graph["inspect_tests"],unchanged=frozen,challenge=referee.digest(referee.SAMPLES),worker=worker.pin(),
        limits=dict(seconds=4,attempts=2,bytes=60000),runner=sys.version,authority="review copy",
        preserves=["old call signature","body","forwarding behavior","other files"],
        risk="Name introspection, external imports and packaging need separate review")

def search(plan,before,guard,arm="adaptive"):
    public={k:plan[k] for k in ("old","new","op","target")}
    public["files"]={p:before[p].decode() for p in plan["edits"]}
    public["styles"]={p:b["style"] for p,b in plan["bindings"].items() if p in public["files"]}
    attempts=[]
    strategies=["direct"]
    if plan["qualified"] and arm!="minimal":
        strategies=["qualified"] if arm!="retry" else ["direct","qualified"]
    for strategy in strategies:
        start=time.perf_counter()
        edits,stats=worker.run(dict(public,strategy=strategy),plan["worker"],guard)
        if not set(edits)<=set(public["files"]):raise ValueError("Extra path")
        after=before|{k:v.encode() for k,v in edits.items()}
        record=dict(strategy=strategy,resources=stats,proposal=referee.digest(edits),seconds=time.perf_counter()-start)
        attempts.append(record)
        try:proof=referee.review(plan,before,after)
        except ValueError as exc:
            record.update(failure=str(exc),fingerprint=referee.digest([str(exc),sorted(edits)]),rejected=edits)
            if str(exc)=="Missing caller or extra edit" and plan["qualified"]:continue
            break
        return after,attempts,proof
    return None,attempts,None

def measure(x,arm):
    files={k:v.encode() for k,v in x["files"].items()}
    plan=contract(files,x["issue"])
    before={p:files[p] for p in plan["edits"]|plan["unchanged"]}
    after,trials,proof=search(plan,before,lambda:None,arm)
    if after is None:return False,dict(trials=trials)
    patch=repo.worktree(before,after)
    applied=repo.apply(before,patch)
    return applied==after and referee.review(plan,before,applied)==proof,dict(trials=trials,proof=proof,patch=repo.sha(patch))

def proposals(s,scope,source):
    observations=[]
    with closing(s.connect()) as db:
        rows=db.execute("""select id,body,status from facts where kind='migration trial' and topic=?
                            order by rowid desc limit 24""",("module" if scope["qualified"] else "symbol",))
        for key,text,status in rows:
            d=json.loads(text)
            if d["source"]==source or d["worker"]!=scope["worker"] or not e.graph.current(db,key):continue
            if d["strategy"] not in ("qualified","direct") or status not in ("verified","regressed"):continue
            observations.append(dict(id=key,strategy=d["strategy"],seconds=d["seconds"],passed=status=="verified"))
    return design.propose_migration(scope,observations)

def retain(db,p,r,job,pins):
    scope=p["scope"]
    topic="module" if scope["qualified"] else "symbol"
    for t in r["trials"]:
        row=dict(worker=scope["worker"],job=job,strategy=t["strategy"],seconds=t["seconds"],source=e.digest(scope["edits"]),
                 failure=t.get("failure"),fingerprint=t.get("fingerprint"),proposal=t["proposal"],symbol=scope["old"],
                 limitations="Local forwarding adapters only. No independent transfer.",method="coding.api.v1")
        e.graph.record(db,"migration trial",topic,row,"regressed" if "failure" in t else "verified",pins)

def metadata_guard(root, revision, plan):
    """A rename cannot claim complete scoped migration over unreviewed entry points.

    Read bounded committed metadata only; do not build/install the package.
    Alias requests retain the old provider and do not migrate package metadata.
    """
    if plan["op"] != "rename":
        return
    import configparser, tomllib
    names = {"pyproject.toml", "setup.cfg", "entry_points.txt"}
    modules = set()
    for path in {plan["target"], *plan["bindings"]}:
        parts = repo.module(path).split(".")
        modules.update(".".join(parts[i:]) for i in range(len(parts)))
    total = count = 0
    def check(value, name):
        if isinstance(value, dict):
            for item in value.values():
                check(item, name)
        elif isinstance(value, str):
            for mod, attr in re.findall(r"([A-Za-z_][\w.]*)\s*:\s*([A-Za-z_][\w.]*)", value):
                if mod in modules and (attr.split(".")[0] == plan["old"] or plan["owner"] and attr.startswith(plan["owner"]+".")):
                    raise ValueError(f"Package entry point requires separate rename review: {name}")
        else:
            raise ValueError(f"Unresolved entry point metadata: {name}")
    for record in repo.git(root, "ls-tree", "-rlz", revision).split(b"\0"):
        if not record:
            continue
        header, raw = record.split(b"\t", 1)
        name = raw.decode("utf8")
        kind = name.rsplit("/", 1)[-1].lower()
        if kind=="setup.py":
            raise ValueError(f"Executable package configuration needs separate review: {name}")
        if kind not in names:
            continue
        mode, objtype, oid, size = header.split()
        if mode not in (b"100644", b"100755") or objtype != b"blob":
            raise ValueError(f"Unresolved package metadata: {name}")
        count += 1
        total += int(size)
        if count > 32 or total > 512000:
            raise ValueError("Package metadata review budget")
        blob = repo.git(root, "cat-file", "blob", oid.decode("ascii"))
        if len(blob) != int(size):
            raise ValueError("Package metadata size drift")
        try:
            text = blob.decode("utf-8-sig")
            if kind == "pyproject.toml":
                doc = tomllib.loads(text)
                project = doc.get("project", {})
                fields = ("scripts", "gui-scripts", "entry-points")
                if set(project.get("dynamic", [])) & set(fields):
                    raise ValueError(f"Dynamic package entry points require review: {name}")
                for field in fields:
                    check(project.get(field, {}), name)
                poetry = doc.get("tool", {}).get("poetry", {})
                for field in ("scripts", "plugins"):
                    check(poetry.get(field, {}), name)
                dynamic = doc.get("tool", {}).get("setuptools", {}).get("dynamic", {})
                if any(field in dynamic for field in fields):
                    raise ValueError(f"Dynamic package entry points require review: {name}")
            else:
                config = configparser.ConfigParser(interpolation=None)
                config.read_string(text)
                for section in config.sections():
                    if kind == "entry_points.txt" or section.lower() in ("options.entry_points", "entry_points"):
                        for value in config[section].values():
                            check(value, name)
        except (UnicodeError, tomllib.TOMLDecodeError, configparser.Error, AttributeError, TypeError) as exc:
            raise ValueError(f"Unresolved package entry point metadata: {name}") from exc


def prepare(root,issue,s):
    revision=e.coding.git(root,"rev-parse","HEAD").decode().strip()
    scope=contract(repo.read(root,revision),issue)
    metadata_guard(root,revision,scope)
    return dict(repo=str(root),revision=revision,issue=issue,scope=scope,study=proposals(s,scope,e.digest(scope["edits"])))

def baseline(p,c):
    files=repo.read(Path(p["repo"]),p["revision"])
    plan=contract(files,p["issue"])
    metadata_guard(Path(p["repo"]),p["revision"],plan)
    if plan!=p["scope"]:raise ValueError("Change plan drift")
    path=plan["target"]
    fn=repo.parse(files[path]).body
    if plan["owner"]:fn=[referee.method(fn[0],plan["old"])]
    if len(fn)!=1 or not isinstance(fn[0],ast.FunctionDef):raise ValueError("Single pure provider required")
    return dict(baseline=referee.digest(referee.behavior(fn[0])),summary=f"New API absent. {len(plan['edits'])-1} direct consumers. Preserve old callers and compare boundary cases.")

def snapshot(p):
    metadata_guard(Path(p["repo"]),p["revision"],p["scope"])
    source=repo.read(Path(p["repo"]),p["revision"])
    return {k:source[k] for k in p["scope"]["edits"]|p["scope"]["unchanged"]}

def location(c):
    return e.f.boundary.destination(c["root"],c["root"]/"artifacts"/c["job"]/"api.patch")

def candidate(p,c):
    before=snapshot(p)
    strategy=p["study"]["strategies"][0]
    after,trials,proof=search(p["scope"],before,c["guard"],"adaptive" if strategy=="qualified" else "retry")
    if not after:return dict(delta="",trials=trials)
    delta=repo.worktree(before,after,c["guard"])
    c["guard"]()
    e.write_once(location(c),delta)
    return dict(delta=repo.sha(delta),trials=trials)

def check_candidate(p,r,c):
    if not r["delta"]:return bool(r["trials"]) and all("failure" in t for t in r["trials"])
    return e.sha(location(c))==r["delta"]

def check(p,c):
    delta=c["parents"]["migration"]["delta"]
    if not delta:return dict(accepted=False,report=dict(reason="No conforming migration"),summary="Hold for caller review")
    content=location(c).read_bytes()
    if repo.sha(content)!=delta:raise ValueError("Patch drift")
    before=snapshot(p)
    report=referee.review(p["scope"],before,repo.apply(before,content))
    if report["results"]!=c["parents"]["before"]["baseline"]:raise ValueError("Behavior drift")
    report["patch"]=delta
    report["receipt"]=referee.digest([p["repo"],p["revision"],p["scope"],report])

    return dict(accepted=True,report=report,summary=f"Reapplied api.patch. {len(report['callers'])} scoped calls and {report['cases']} interpreted probes. No remaining scoped provider references. Retained local exports are listed separately. External review required.")

def register(s):
    def pins(p):
        return [Path(__file__),worker.SCRIPT,*[Path(m.__file__) for m in (worker,repo,referee,e,e.coding,impact,design)]]
    for key,fn,outputs in (("designer.api.v1",baseline,dict(baseline=str,summary=str)),
                            ("coding.api.v1",candidate,dict(delta=str,trials=list)),
                            ("review.api.v1",check,dict(accepted=bool,report=dict,summary=str))):
        s.actions[key]=e.f.Action(dict(repo=str,revision=str,issue=str,scope=dict,study=dict),outputs,pins,fn,
            check_candidate if fn==candidate else lambda p,r,c,fn=fn:fn(p,c)==r)
