"""Strict two-clause, advisory-only preview; never creates an actionable draft."""
import re
from pathlib import Path
import planner
import record_flow
import work_compiler

SEPARATOR = re.compile(r";|\r?\n|[ \t]+(?:and also|plus|also)[ \t]+", re.I)
START = re.compile(r"^(?:please |for review, )?(?:convert |combine |total the )",re.I)
FAMILIES = ("convert","group")

def attempted(q):
    # Preserve native single requests (natural_group includes its own semicolon).
    if record_flow.parse(q):return False
    return any(START.match(part.strip()) for part in SEPARATOR.split(q)) and bool(SEPARATOR.search(q))

def split(q):
    if len(q)>1020:raise ValueError("Two bounded requests only")
    possibilities=[]
    for match in SEPARATOR.finditer(q):
        parts=[q[:match.start()].strip(),q[match.end():].strip()]
        specs=[record_flow.parse(part) for part in parts]
        if all(x and x["family"] in FAMILIES for x in specs):
            possibilities.append((parts,specs))
    if len(possibilities)!=1:raise ValueError("Exactly two full independent convert/group requests required")
    parts,specs=possibilities[0]
    if any(planner.blocked(part) for part in parts):
        raise ValueError("Blocked clause")
    inputs=[{x.casefold() for x in spec["inputs"]} for spec in specs]
    outputs=[{x.casefold() for x in spec["outputs"]} for spec in specs]
    if (inputs[0]&inputs[1]) or (outputs[0]&outputs[1]) or (outputs[0]&(inputs[0]|inputs[1])) or (outputs[1]&(inputs[0]|inputs[1])):
        raise ValueError("Duplicate or dependent source/output path")
    return parts,specs

def preview(s,q,workspace,repo,profile,seconds,priority):
    if profile!="CPU":raise ValueError("Choose CPU for compound review")
    parts,specs=split(q)
    plans=[]
    f=record_flow.f
    for i,part in enumerate(parts):
        p=planner.compile_goal(s,part,"records",repo,"CPU")[0]
        p["grant_revision"]=f.boundary.grant_revision(s.root,p)
        p["contract"]=planner.envelope(p,part,seconds,priority-i)
        f.validate(p,s.actions)
        f.boundary.authorize(s.root,p)
        work_compiler.verify(s,p)
        if p["mission"]["spec"]!=specs[i] or p["mission"]["scope"]!="review-only":raise ValueError("Clause binding drift")
        plans.append(p)
    bindings=[]
    shared={}
    revision=record_flow.rf.code.git(repo,"rev-parse","HEAD").decode().strip()
    for p in plans:
        params=p["tasks"][0]["params"]
        if params["repo"]!=str(repo) or params["revision"]!=revision:raise ValueError("Workspace revision changed")
        for name,pin in params["source"].items():
            key=name.casefold()
            if key in shared and shared[key]!=(name,pin):raise ValueError("Shared source mismatch")
            shared[key]=(name,pin)
        work_compiler.verify(s,p)
        spec=p["mission"]["spec"]
        if record_flow.read(repo,revision,spec)[1]!=params["source"]:raise ValueError("Source changed")
        bindings.append(dict(clause=spec["objective"],inputs=spec["inputs"],outputs=spec["outputs"],
            source=params["source"],plan=record_flow.digest(p),pins=record_flow.digest(s.pins(p)),
            grant=p["grant_revision"]))
    if record_flow.rf.code.git(repo,"rev-parse","HEAD").decode().strip()!=revision:raise ValueError("Workspace revision changed")
    batch=dict(schema="compound-review/1",request=q,workspace=workspace,repo=str(repo),revision=revision,
        clauses=parts,bindings=bindings,compiler=record_flow.sha(Path(__file__)),mode="preview-only",approval=False,execution=False)
    batch["digest"]=record_flow.digest(batch)
    return plans,batch
