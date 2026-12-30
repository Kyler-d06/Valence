"""Mission v2 expands approved subflows onto Valence's existing scheduler."""

# Pin the loaded implementation for guided CSV reviews, never on first use.
from hashlib import sha256 as _study_sha256
from pathlib import Path as _StudyPath
try:
    _study_load_sha=_study_sha256(_StudyPath(__file__).read_bytes()).hexdigest()
except OSError:
    _study_load_sha=None

from pathlib import Path
import re,json,sys
import engineering as e,deliverables,repository_flow,mission_actions as ma
from engineering import f,digest,sha
from contextlib import closing

RECIPES={"records":"Review scoped records","estimator":"Build a portable 3D print estimator","research":"Research to code","api":"Migrate a pure Python API",
         "data":"Analyze a numeric series","impact":"Map repository and select impacted tests",
         "lab":"Controlled package repair","brief":"Collect a technical brief","study":"Build a study plan",
         "opportunities":"Filter public notices","reasoning":"Check logic and arithmetic","sizing":"Reuse a verified sizing tool",
         "residual":"Investigate residual losses","timing":"Review time budget","audit":"Compare repair evidence","interruption":"Simulate desktop interruptions"}
import operations
RECIPES.update(operations.RECIPES)
SCHEMA="""
create table if not exists portfolio(id primary key, job unique, objective, created, value, risk, budget, acceptance,scope);
create table if not exists outcomes(job primary key,state,reason,verified,reward,next_goal,evidence,updated);
create table if not exists workflow_library(name primary key,version,nodes,updated);
create table if not exists diagnoses(id primary key,job,step,error,hypotheses,experiment,retry);
"""

def capability_manifest(s):
    def types(x):return {k:v.__name__ for k,v in x.items()}
    rows={}
    for name,a in s.actions.items():
        module=sys.modules[a.execute.__module__]
        rows[name]=dict(version=1,inputs=types(a.inputs),outputs=types(a.outputs),source=sha(Path(module.__file__)),
           verifier=a.verify.__module__,environment="local Python",review="registered",external=False,
           permissions="pinned input and ledger artifacts",model=name=="coding.repository.v1")
        if name.startswith("ops."):
            rows[name]["adapter"]=json.loads(json.dumps(operations.manifest(name.split(".")[1])))
        if name.endswith(".records.v1"):
            import record_flow
            rows[name]["adapter"]=record_flow.adapter(name)
    return rows

def subflow(name,arg,repo,s=None):
    if name in operations.RECIPES:return operations.steps(name,arg)
    if name=="records":
        import record_flow
        return record_flow.prepare(s,arg,repo)
    if name=="residual":
        return [f.step("residual","designer.residual.v1"),
            f.step("experiment","experimenter.tally.v1",["residual"])],"Verify pinned observations, 14 workload classes and Counter agreement. No optimizer promotion."
    if name=="timing":
        import timing_review
        return timing_review.steps(arg)
    if name=="audit":
        return [f.step("comparison","research.audit.v1")],"Join proposed patches to challenges and reconcile independent grade totals"
    if name=="interruption":
        return [f.step("sky","desktop.evidence"),f.step("simulation","desktop.interruption.v1",["sky"])],"Replay recorded Desktop evidence and simulate an observation gap at every position"
    if name=="api":
        import api_flow
        p=api_flow.prepare(repo,arg,s)
        return [f.step("before","designer.api.v1",params=p),f.step("migration","coding.api.v1",["before"],p),
                f.step("compatibility","review.api.v1",["before","migration"],p)],(
            arg+(" on class "+p["scope"]["owner"] if p["scope"]["owner"] else "")+" • preserve old API and compare interpreted outputs on all scoped forwarding calls. Files • "+", ".join(p["scope"]["edits"])+
            " • unchanged witnesses: "+(", ".join(p["scope"]["unchanged"]) or "none")+
            " • compatible rename, local aliases retained. Shared-custody review only.")
    if name=="estimator":
        return [f.step("spec","designer.price.v1"),f.step("build","coding.price.v1",["spec"]),
            *[f.step(lang,"review.price.v1",["build","spec"],dict(language=lang)) for lang in ("python","javascript")],
            f.step("parity","review.parity.v1",["python","javascript"])],"130 independent price checks and exact Git and ZIP replay"
    if name=="impact":
        plan=repository_flow.plan(repo,arg or "tests",scan=True)
        p=plan["tasks"][1]["params"]
        return [plan["tasks"][1],f.step("impact","coding.impact.v1",["map"],dict(repo=p["repo"],revision=p["revision"],query=p["query"]))],"Inspect committed Python, test paths, manifest names and Git history for "+p["query"]+" at "+p["revision"]
    if name=="lab":
        items=ma.grader.manifest()["rows"]
        cases=[x for x in items if x["goal"].casefold()==arg.lower()]
        if len(cases)!=1:raise ValueError("Choose a controlled package name")
        p=dict(case=cases[0]["id"])
        return [f.step("fixture","designer.package.v1",params=p),f.step("solve","coding.package.v1",["fixture"],p),
            f.step("behavior","review.package.v1",["solve"],p)],"Trusted fixture only. Both API callers, exact paths, regressions, private examples and 512 arithmetic probes must pass"
    if name in ("research","reasoning"):
        r=f.recipe("research-progress" if name=="research" else "reasoning-review")
        return r["tasks"],r["objective"]
    kind={"data":"analyze","sizing":"size batch"}.get(name,name)
    if not arg:raise ValueError("Provide input for "+name)
    plan=deliverables.plan(kind+" "+arg)
    return plan["tasks"],plan["acceptance"]

def compose(s,nodes,repo):
    if type(nodes)!=list or not 1<=len(nodes)<=6:raise ValueError("Choose one to six subflows")
    tasks=[]
    requirements=[]
    seen=set()
    exits=[]
    conditions=[]
    for i,node in enumerate(nodes):
        f.typed(node,dict(recipe=str,input=str,after=int,gate=str,review=bool))
        name=node["recipe"]
        if name not in RECIPES or name in seen or len(node["input"])>500:raise ValueError("Unknown or duplicate subflow")
        seen.add(name)
        if name in ("research","estimator","reasoning","audit","interruption","residual") and node["input"]:raise ValueError("This subflow takes no extra arguments")
        parent=node["after"]
        if not -1<=parent<i:raise ValueError("Dependencies must precede this node")
        if node["gate"] not in ("always","passed") or (parent<0 and node["gate"]!="always"):raise ValueError("Invalid condition")
        local,check=subflow(name,node["input"],repo,s)
        requirements.append(check)
        for t in local:
            if any(old["id"]==t["id"] for old in tasks):raise ValueError("Only one dataset or note report per graph")
            if parent>=0:
                src=exits[parent]
                if not t["depends"] or node["gate"]=="passed":t["depends"].append(src["id"])
                if node["gate"]=="passed":
                    if "when" in t:raise ValueError("A second gate would replace an internal condition")
                    if s.actions[src["capability"]].outputs.get("accepted")!=bool:raise ValueError("Condition requires a boolean acceptance output")
                    t["when"]=[src["id"],"accepted",True]
                elif conditions[parent]:raise ValueError("A conditional branch cannot be a required prerequisite")
        if node["review"]:local[0]["review"]=True
        exits.append(local[-1])
        conditions.append(node["gate"]=="passed")
        tasks.extend(local)
    title=" + ".join(RECIPES[n["recipe"]] for n in nodes)
    if "records" in seen:title=nodes[0]["input"]
    tasks.append(f.step("delivery","knowledge.export.v1",[t["id"] for t in tasks],{"title":title}))
    plan=dict(version=1,name="mission",objective=title,tasks=tasks,acceptance=" · ".join(requirements))
    catalog=capability_manifest(s)
    plan["mission"]=dict(version="mission/2",kind="testable",nodes=nodes,requirements=requirements,
        artifacts=["Mission.md"]+(["Time budget.html","timings.json"] if "timing" in seen else [])+(["Estimator.zip","estimator.patch"] if "estimator" in seen else [])+
                  (["fixture.patch"] if "lab" in seen else [])+(["api.patch"] if "api" in seen else []),
        scope="review-only",bindings={t["capability"]:catalog[t["capability"]] for t in tasks},
        compiler=sha(Path(__file__)),source_snapshot=digest(s.pins(plan)),
        workspace_inputs=digest([[t["params"]["repo"],t["params"]["revision"]] for t in tasks if "repo" in t["params"]]),
        grant_epoch=f.boundary.grant_revision(s.root,plan))
    plan["grant_revision"]=plan["mission"]["grant_epoch"]
    if "records" in seen:
        import record_flow
        if len(nodes)!=1:raise ValueError("Preview record changes separately for exact file approval")
        spec=record_flow.checked(nodes[0]["input"])
        plan["mission"]["spec"]=spec
        plan["mission"]["artifacts"].extend(spec["outputs"])
        record_flow.validate(plan)
    operations.validate_plan(plan)
    f.validate(plan,s.actions)
    return plan

def verify(s,plan):
    if "mission" not in plan:return
    operations.validate_plan(plan)
    m=plan["mission"]
    if "spec" in m or any(t["capability"].endswith(".records.v1") for t in plan["tasks"]):
        import record_flow
        record_flow.validate(plan)
    if m["version"]!="mission/2" or m["scope"]!="review-only" or m["compiler"]!=sha(Path(__file__)):
        raise ValueError("Mission contract drift")
    current=capability_manifest(s)
    if m["bindings"]!={t["capability"]:current[t["capability"]] for t in plan["tasks"]}:raise ValueError("Capability drift")
    if digest(s.pins(plan))!=m["source_snapshot"]:raise ValueError("Mission snapshot drift")
    if m.get("grant_epoch")!=f.boundary.grant_revision(s.root,plan):raise ValueError("Workspace grant revision changed")

def node(name,arg="",after=-1,gate="always",review=False):
    return dict(recipe=name,input=arg,after=after,gate=gate,review=review)

def sequence(q):
    parts=re.split(r"\s+(?:and )?then\s+",q,flags=re.I)
    if not 2<=len(parts)<=6:return
    nodes=[]
    for part in parts:
        if re.fullmatch(r"research to code",part,re.I):name,arg="research",""
        elif re.fullmatch(r"reasoning review",part,re.I):name,arg="reasoning",""
        elif re.fullmatch(r"(?:make|build|create) (?:a )?(?:portable )?(?:3d )?print (?:estimator|calculator)",part,re.I):name,arg="estimator",""
        elif m:=re.fullmatch(r"(analyze|size batch) ([-.,\d ]+)",part,re.I):
            name,arg=("data" if m[1].lower()=="analyze" else "sizing"),m[2]
        else:return
        nodes.append(node(name,arg,len(nodes)-1))
    return nodes

def interpret(q):
    low=q.lower().strip()
    for name,title in operations.RECIPES.items():
        match=re.fullmatch(re.escape(title.lower())+r"(?: using (static|exchange))?(?: seed ([1-9][0-9]{0,5}))?",low)
        if match:return [node(name,(match[1] or "exchange")+" "+(match[2] or "41"))]
    if low.startswith("review time budget "):return [node("timing",q[19:])]
    if low.startswith("workflow "):return json.loads(q[9:])
    for name in ("audit","interruption","residual"):
        if low==RECIPES[name].lower():return [node(name)]
    if re.search(r"\bthen\b",q,re.I):return sequence(q)
    if re.fullmatch(r"inspect project for [a-z0-9_ ./-]{2,120}",low):
        return [node("impact",q[len("inspect project for "):])]
    if low.startswith(("alias ","rename ")):return [node("api",q)]
    if re.search(r"\b(build|make|create|develop)\b",low) and "print" in low and re.search(r"estimat|calculat|quote tool",low):
        return [node("estimator")]
    if re.search(r"\b(map|inspect)\b",low) and re.search(r"\b(repo|repository|project|codebase)\b",low) and ("test" in low or "impact" in low):
        return [node("impact",q)]
    match=re.fullmatch(r"(?:repair|fix) (?:the )?fixture (.+)",low)
    if match:return [node("lab",match[1])]

def retain(s,db,j,trusted):
    import time
    row,runs=s.read(db,j)
    plan=json.loads(row["plan"])
    if not plan.get("mission"):return
    m=plan["mission"]
    now=time.time()
    proof=digest([r["seal"] for r in runs])
    names=[x["recipe"] for x in m["nodes"]]
    next_goal="Review the verified deliverable"
    if "estimator" in names:next_goal="Collect actual machine rates and validate labor and reject assumptions before quoting."
    if "residual" in names:next_goal="Repeat just the uncertain classes with independent custody before considering reuse."
    if "timing" in names:next_goal="Check the slowest jobs against actual stage timestamps. Never equate gap with idle time."
    if "impact" in names:next_goal="Review the impacted tests before authorizing repository changes."
    if "records" in names:next_goal="Compare the detached "+m["spec"]["family"]+" outputs with a fresh independent fixture before reuse."
    if "lab" in names:next_goal="Obtain a separate transfer package before reusing the repair."
    if "api" in names:next_goal="Check external consumers, introspection and packaging on a separate trusted test host."
    if "audit" in names:next_goal="Challenge supported repairs on fresh inputs with independent custody."
    if "interruption" in names:next_goal="Review the interrupted transition before any real desktop rehearsal."
    if not trusted:next_goal="Hold and discriminate between incomplete requirements, an incorrect edit and stale evidence."
    with db:
        if "records" in names:
            import record_experience
            record_experience.retain(db,row,runs,plan,trusted,s.root)
        db.execute("insert or ignore into portfolio values(?,?,?,?,?,?,?,?,?)",
            (digest(m),j,plan["objective"],row["created"],len(m["artifacts"]),1,row["deadline"]-row["created"],json.dumps(m["requirements"]),m["scope"]))
        for r in runs:
            x=json.loads(r["output"] or "{}")
            reasons=[r["error"]] if r["error"] else []
            if x.get("accepted") is False:reasons.append(x["report"]["reason"])
            reasons.extend(t["failure"] for t in x.get("trials",[]) if "failure" in t)
            for reason in reasons:
                db.execute("insert or ignore into diagnoses values(?,?,?,?,?,?,?)",
                    (digest([j,r["step"],reason]),j,r["step"],reason,
                     "Missing behavior constraint or exhausted search","Compare a distinct control and inspect the unchanged caller",
                     "No repeat without new evidence"))
        if set(names).intersection(operations.RECIPES):
            import operations_actions
            next_goal=operations_actions.retain(db,row,runs,trusted) or next_goal
        credit=int(trusted and not set(names).intersection(operations.RECIPES) and not {"records","lab","api","audit","interruption","timing","impact","residual"}.intersection(names))
        db.execute("insert or replace into outcomes values(?,?,?,?,?,?,?,?)",(j,row["state"],row["reason"],
            int(trusted),credit,next_goal,proof,now))
        e.graph.record(db,"mission",plan["objective"],dict(job=j,next_goal=next_goal,proof=proof,proxy_credit=credit),
             "verified" if trusted else "unverified",json.loads(row["pins"])|{str(p):sha(f.boundary.destination(s.root,p)) for p in (s.root/"artifacts"/j).glob("*") if trusted and p.is_file()})


def lesson_plan(goal, table, steps):
    """Compile an exact, non-promoting CPU replay into a Goal Engine bundle."""
    import capability_goal as cg
    import capacity
    if capacity.choose("review.table_steps", {}, preference="CPU") is not None:
        raise ValueError("Unexpected model route")
    task = cg.task("replay", "review.table_steps", dict(table=table, steps=steps))
    bundle = cg.check_bundle(dict(name="lesson-replay", objective=goal, tasks=[task]))
    return dict(version=1, **bundle)


def study(goal):
    """Compile a selected-folder study into a non-schedulable review contract.

    Unlike a Git records job this contract has no write step or reusable grant.
    Foreground review supplies exact source versions after individual consent.
    """
    import selected_input
    import repo_intake
    def need(ok,message):
        if not ok:raise ValueError(message)
    field=r"[A-Za-z][A-Za-z0-9_]{0,39}"
    number=r"-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,8})?"
    filename=r"[A-Za-z0-9][A-Za-z0-9_-]{0,48}\.(?:txt|md|csv)"
    need(type(goal) is str and goal.isascii() and goal.isprintable() and len(goal)<=500,
         "Use one bounded study with exact root filenames.")
    # Each clause is consumed once in order. Nothing is inferred from disk.
    m=re.fullmatch(
        rf"study (?P<sources>{filename}(?: {filename}){{0,7}})"
        rf"(?: join (?P<key>{field}(?:={field}){{0,7}}) as (?P<type>text|integer|decimal) (?P<cardinality>one-to-one|many-to-one|one-to-many))?"
        rf"(?: where (?P<filter>{field}) (?P<op>=|!=|<=|>=|<|>) (?P<literal>{number}|[A-Za-z][A-Za-z0-9_-]{{0,39}}))?"
        rf" (?P<aggregate>count|sum|min|max|mean)(?: (?P<left>{field})(?: (?P<operator>[+*-]) (?P<right>{field}))?)?"
        rf"(?: by (?P<group>{field}))?(?P<stage> stage synthetic)?",goal)
    need(m,"Name 1-8 root files, then a typed join if needed, optional where, aggregate and optional by field.")
    names=m["sources"].split()
    need(len({n.casefold() for n in names})==len(names) and
         all(selected_input._safe_component(n) and not repo_intake._RESTRICTED.search(n) for n in names),
         "Use distinct benign root filenames.")
    need(bool(m["key"])==(len(names)>1),"Specify one common join key, its type and cardinality for multiple files only.")
    need(m["cardinality"]!="one-to-many" or len(names)==2,"One-to-many requires exactly two inputs.")
    need((m["aggregate"]=="count")== (m["left"] is None),"Count takes no argument. Other aggregates need a numeric field.")
    join=dict(key=m["key"],type=m["type"],cardinality=m["cardinality"]) if m["key"] else None
    if join:
        keys=join["key"].split("=")
        need(len(keys) in (1,len(names)),"Name a single common key or one key per file, in source order.")
        join["keys"]=dict(zip(names,keys if len(keys)>1 else keys*len(names)))
    predicate=None
    if m["filter"]:
        kind="decimal" if re.fullmatch(number,m["literal"]) else "text"
        need(kind=="decimal" or m["op"] in ("=","!="),"Text filters require = or !=.")
        predicate=dict(field=m["filter"],op=m["op"],value=m["literal"],type=kind)
    measure=dict(function=m["aggregate"],left=m["left"],operator=m["operator"],right=m["right"],group=m["group"])
    steps=[]
    def step(name,inputs,output):
        steps.append(dict(id=name,after=[steps[-1]["id"]] if steps else [],inputs=inputs,output=output))
    step("read",{"names":"exact root file list","permission":"one native confirmation per file"},"pinned UTF-8")
    step("parse",{"sources":"pinned UTF-8"},"line-cited records")
    if join:step("join",{"key":join["type"],"rows":"line-cited records"},"matched records")
    if predicate:step("filter",{"value":predicate["type"]},"matching records")
    step("aggregate",{"measure":"bounded decimal expression or row count"},"exact group totals and citations")
    step("verify",{"reference":"independent rational recomputation"},"checked review receipt")
    if m["stage"]:step("stage",{"permission":"separate synthetic output consent"},"withdrawable JSON artifact")
    return dict(schema="selected-study/1",goal=goal,sources=names,join=join,where=predicate,measure=measure,
                stage=bool(m["stage"]),steps=steps,scope="local review only",authority=False,
                prerequisites=["Current folder and workspace grant","All named sources confirmed before reading",
                               "Root files only, UTF-8, 128 KiB total, 256 records per file"],
                acceptance=["Complete key coverage with declared cardinality","No conflicting or missing fields",
                            "Independent exact values and contributing lines agree","Unchanged content and identity"],
                implementation={name:sha(Path(__file__).with_name(name)) for name in
                                ("study_records.py","study_referee.py","project_study.py")},
                compiler=sha(Path(__file__)))
