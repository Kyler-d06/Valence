"""Pinned local tools for small isolated missions. Never import code from an input."""
import ast
import json
from pathlib import Path
import random
import tempfile

import impact_index
import operations_goal
import operations_twin
import record_changes
import record_referee
from goal_engine import digest,sha

COSTLY="def total(xs):\n    return sum([x for x in xs])\n"
LINEAR="def total(xs):\n    return sum(xs)\n"


def sample(seed):
    old=seed%5+1
    names=["base.json","dev.json"]
    files={k:json.dumps(dict(limit=old,batch=seed)) for k in names}
    files.update({"count.py":COSTLY,"safe.py":"def square(x):\n    return x*x\n",
                  "main.py":"from count import totl\n",
                  "test_count.py":"from count import total\nassert total([1, 2]) == 3\n"})
    return dict(files=files,spec=dict(family="config",inputs=names,outputs=names,
                parameters=["limit",old,old+2]),revision=digest(files))


def scan(project):
    files=project["files"]
    findings=[]
    baseline=[]
    inventory={}
    edges=[]
    for path,src in files.items():
        if path.endswith(".json"):
            if record_changes.read_json(src)["limit"]!=project["spec"]["parameters"][2]:
                findings.append(path+":limit")
                baseline.append(path+":limit")
        elif path.endswith(".py"):
            tree=ast.parse(src)
            inventory[path]=[node.name for node in tree.body if isinstance(node,ast.FunctionDef)]
            if any(isinstance(node,ast.ListComp) for node in ast.walk(tree)):
                findings.append(path+":cost")
            imports,_=impact_index.facts(path,src.encode())
            for _,module,_,name,_ in imports:
                edges.append([path,module+".py",name])
    findings.extend(path+":binding" for path,module,name in edges if name not in inventory.get(module,[]))
    return dict(inventory=inventory,edges=edges,findings=sorted(findings),baseline=baseline,
                test_links=[e for e in edges if e[0].startswith("test_")],
                disconnected=sorted(set(inventory)-{p for e in edges for p in e[:2]}))


def reproduce(project,report):
    if digest(project["files"])!=project["revision"] or report!=scan(project):
        raise ValueError("Stale project")
    with tempfile.TemporaryDirectory() as tmp:
        for name,text in project["files"].items():
            if name not in {"base.json","dev.json","count.py","main.py","test_count.py","safe.py"}:
                raise PermissionError("Unapproved path")
            (Path(tmp)/name).write_bytes(text.encode())
        reopened={p.name:p.read_bytes().decode() for p in Path(tmp).iterdir()}
    if reopened!=project["files"] or reopened["count.py"]!=COSTLY:
        raise ValueError("Unsupported variant")
    issues=[dict(issue=k,effort=2 if k.endswith(("cost","binding")) else 1,
                 severity=4 if k.endswith("binding") else 2,confidence=1)
            for k in report["findings"]]
    goal=operations_goal.open_goal(issues,project["revision"])
    return dict(packet=goal,expected="No missing imports, wrong limits or unnecessary list copy",
                before=[len([i for i in range(n)]) for n in (8,128,2048)],metric="temporary list items")


def repair(project,repro,worker):
    goal=repro["packet"]["goal"]
    if goal["origin"]!=project["revision"] or len(goal["tasks"])!=4:
        raise ValueError("Incomplete fix authority")
    files=project["files"].copy()
    spec=project["spec"]
    source={k:files[k] for k in spec["inputs"]}
    if worker=="maintainer":
        record_changes.preflight(spec,source)
        changes={k:json.dumps({**json.loads(v),"limit":spec["parameters"][2]},indent=2)+"\n"
                 for k,v in source.items()}
    else:
        changes=record_changes.transform(spec,source)["files"]
    files.update(changes)
    files["main.py"]=files["main.py"].replace("import totl\n","import total\n")
    if files["count.py"]!=COSTLY:
        raise ValueError("Unsupported cost pattern")
    files["count.py"]=LINEAR
    after=scan(dict(project,files=files))
    if after["findings"]:
        raise ValueError("Residual defects")
    return dict(files=files,after=after,temporary_items=[0]*len(repro["before"]))


def sources():
    docs=[]
    for policy,method,module,claim in (
        ("exact","net",operations_twin,"Order exactly the seven-day shortfall at arrival"),
        ("packs","ceiling",record_referee,"Round a positive shortfall up to full packs"),
        ("packs","floor",None,"Rounding down always covers the shortfall")):
        origin=Path(module.__file__).name if module else "synthetic conflict"
        docs.append(dict(origin=origin,sha256=sha(Path(module.__file__)) if module else digest(claim),
                    claim=claim,policy=policy,method=method,license="local evaluation only",
                    assumption="constant nonnegative integer demand and positive pack size"))
    return docs


def challenge(docs,seed):
    rng=random.Random(seed)
    cases=[[0,1,5,1]]+[[rng.randrange(100),rng.randrange(12),rng.randrange(1,20),rng.randrange(1,8)]
                         for _ in range(23)]
    results=[]
    for doc in docs:
        rows=[]
        for initial,daily,pack,days in cases:
            args=[initial,daily,pack,days]
            result=operations_twin.stock(*args,doc["policy"])
            if doc["method"]=="floor":
                exact=operations_twin.stock(*args,"exact")[0]
                sent=exact//pack*pack
                result=[sent,result[1]+exact-sent,max(0,initial-(days+7)*daily+sent)]
            rows.append([args,result])
        results.append(dict(source=doc["sha256"],cases=rows))
    return results
