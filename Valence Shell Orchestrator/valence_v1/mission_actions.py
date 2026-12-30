"""Narrow delivery and independent review adapters for the existing DAG."""
from pathlib import Path
import json,sys,re
import engineering as e,mission_bench as lab,mission_review as grader
from engineering import f,sha,digest
from coding import workshop
import mission_challenge as stress,mission_freeze
import impact_index
import estimate_oracle as prices,estimate_tool as tool,repository as repo,expression_search

def path(ctx,name):
    return f.boundary.destination(ctx["root"],ctx["root"]/"artifacts"/ctx["job"]/name)

def save(ctx,name,blob):
    ctx["guard"]()
    e.write_once(path(ctx,name),blob)
    return repo.sha(blob)

def tool_pins(p):
    return [Path(m.__file__) for m in (tool,prices,workshop,repo,e,e.coding)]+[Path(__file__),
        workshop.HERE/"native.mjs",workshop.HERE/"pycheck.py"]

def frozen(p,c):
    return dict(criteria=digest(prices.cases()),expected=prices.reference(prices.cases()[0]),checks=len(prices.cases()))

def build_tool(p,c):
    delta=tool.patch(c["guard"])
    return dict(delta=save(c,"estimator.patch",delta),bundle=save(c,"Estimator.zip",tool.package()),
                hashes={k:save(c,k,v.encode()) for k,v in tool.documents().items()})

def check_tool(p,r,c):
    return (sha(path(c,"estimator.patch"))==r["delta"] and tool.replay(path(c,"estimator.patch").read_bytes())
        and path(c,"Estimator.zip").read_bytes()==tool.package() and sha(path(c,"Estimator.zip"))==r["bundle"]
        and r["hashes"]=={k:repo.sha(v.encode()) for k,v in tool.documents().items()}
        and all(sha(path(c,k))==h for k,h in r["hashes"].items()))

def challenge(p,c):
    lang=p["language"]
    if lang not in ("python","javascript"):raise ValueError("Language")
    name="quote.py" if lang=="python" else "quote.js"
    code=path(c,name).read_bytes()
    if code!=(tool.emit(lang)+"\n").encode():raise ValueError("Unexpected generator output")
    return dict(result=prices.verify(lang,code.decode().rstrip()),language=lang)

def gate(p,c):
    tests=[v["result"] for v in c["parents"].values() if "language" in v]
    if len(tests)!=2 or tests[0]!=tests[1] or tests[0]["passed"]!=len(prices.cases()):raise ValueError("Inconsistent targets")
    return dict(accepted=True,checks=sum(x["passed"] for x in tests),artifact="Estimator.zip",
        summary="Verified the same price and invalid-input rules in Python and JavaScript. Open Estimator.html offline.")

def lab_pins(p):
    i=p["case"]
    grader.source(i,"public")
    return [Path(m.__file__) for m in (grader,lab,repo,e,e.coding,expression_search,stress,mission_freeze)]+[Path(__file__),
        lab.ENGINE,grader.HOME/"missions-v1.json",grader.DIR/f"{i}-public.json",grader.DIR/f"{i}-private.json"]

def probe(p,c):
    i=p["case"]
    meta=grader.manifest()["rows"][i]
    files=grader.snapshot(i)
    return dict(contract=meta,snapshot=grader.tree_hash(files),graph=repo.index(files),tests=["service.run","audit.report","limits.allowed"])

def solve(p,c):
    delta,attempts=lab.dispatch(p["case"],"repair",c["guard"])
    return dict(delta=save(c,"fixture.patch",delta) if delta else "",trials=attempts)

def inspect_change(p,r,c):
    if not r["delta"]:return bool(r["trials"]) and all(t.get("failure") for t in r["trials"])
    delta=path(c,"fixture.patch").read_bytes()
    if not delta or repo.sha(delta)!=r["delta"]:return False
    i=p["case"]
    files=repo.apply(grader.snapshot(i),delta)
    return grader.audit(i,files,False)["candidate"]==r["trials"][-1]["candidate"]

def review(p,c):
    try:
        proof=grader.replay(p["case"],path(c,"fixture.patch").read_bytes())
        challenge=stress.probe(p["case"],path(c,"fixture.patch").read_bytes())
        if challenge["patch"]!=proof["patch"]:raise ValueError("Candidate drift")
        if challenge["errors"]:
            return dict(accepted=False,report=dict(reason="Additional arithmetic challenge failed",**challenge),
                summary="Overfit public behavior. Freeze a new constraint before trying another proposal.")
        proof["challenge"]=challenge
        return dict(accepted=True,report=proof,summary=f"Both callers passed {proof['rows']} cases. Arithmetic passed {challenge['inputs']} further checks. Controlled package only.")
    except (ValueError,FileNotFoundError) as exc:
        reason="No proposal" if isinstance(exc,FileNotFoundError) else str(exc)
        return dict(accepted=False,report=dict(reason=reason),summary="Held. Add independent examples to disambiguate the contract before a new experiment.")

def issue(p,c):
    # Repository map is computed by the existing RSI adapter at the same pinned revision.
    data=next(v["index"] for v in c["parents"].values() if "index" in v)
    root=Path(p["repo"])
    rev=p["revision"]
    files=repo.read(root,rev)
    result=impact_index.analyze(files,p["query"],data)
    result["intake"]=impact_index.intake(root,rev,files,result)
    names=result["focus"]
    history=e.coding.git(root,"log","-n","6","--format=%H",rev,"--",*names).decode().splitlines()
    return dict(focus=names,affected=result["affected"],history=history,tests=list(result["tests"]),details=result,
        summary=f"Mapped {len(data['symbols'])} modules, {result['edges']} import edges, {len(result['affected'])} possible impact paths and {result['ambiguities']} ambiguous bindings. Static scope only.")

def memo(p,c):
    rows=["# "+p["title"]]
    for name,r in c["parents"].items():
        if not r:rows.append("Skipped branch • "+name);continue
        if "document" in r:rows.append(r["document"])
        if "summary" in r:rows.append(r["summary"])
        if "receipt" in r:
            receipt=r["receipt"]
            rows.append(f"{receipt['capability']} • verified receipt {receipt['result_hash']}")
        if "result" in r and "language" in r:rows.append(f"{r['language']} • {r['result']['passed']} tests")
        if "bundle" in r:rows.append("Estimator.zip • "+r["bundle"])
        if "tests" in r and "history" in r:
            d=r["details"]
            intake=d["intake"]
            rows.extend(["## Issue intake",f"Revision {intake['revision']}",
                f"Scanned {intake['scanned_bytes']} Python bytes. Suggested context covers {intake['selected_bytes']} bytes.",
                *intake["hypotheses"],intake["next_check"],"## Build and test manifests (names only)"])
            rows.extend(f"- {x['path']} · {x['blob']}" for x in intake["manifests"])
            rows.extend(f"- Possible CLI in {file} line {line}" for file,line in intake["cli_hints"])
            rows.append(f"Coverage caution • {d['scope']}. {d['unknown_count']} uncertain sites. {len(d['inspect_tests'])} tests to inspect.")
            rows.extend(f"- {p} line {line} calls {name} via {alias} from {provider}" for p,line,alias,name,provider in d["callsites"][:12])
            rows.extend(f"- Possible config input {name} in {p} line {line}" for p,line,name in d["config"])
            rows.append("## Selected modules"+(" (fallback sample, no matching terms)" if d["fallback"] else ""))
            rows.extend("- "+x for x in r["focus"])
            rows.append("## Affected tests to review")
            rows.extend("- "+" → ".join(chain) for chain in list(d["tests"].values())[:25])
            if not r["tests"]:rows.append("No statically linked tests found. Manual coverage review needed.")
            rows.append("## Recent commits touching selected modules")
            rows.extend("- "+x for x in r["history"])
            rows.append("## Ambiguous bindings")
            rows.extend(f"- {path} line {line} refers to {name} with {n} potential providers" for path,line,name,n in d["ambiguous"][:10])
    return "\n\n".join(rows)+"\n"

def export(p,c):
    text=memo(p,c)
    return dict(document=text,artifact=save(c,"Mission.md",text.encode()))

def register(s):
    import manifest_review
    manifest_review.register(s,f)
    def bind(key,inputs,outputs,files,fn,verify=None):
        s.actions[key]=f.Action(inputs,outputs,files,fn,verify or (lambda p,r,c:fn(p,c)==r))
    bind("designer.price.v1",{},dict(criteria=str,expected=int,checks=int),tool_pins,frozen)
    bind("coding.price.v1",{},dict(delta=str,bundle=str,hashes=dict),tool_pins,build_tool,check_tool)
    bind("review.price.v1",dict(language=str),dict(result=dict,language=str),tool_pins,challenge)
    bind("review.parity.v1",{},dict(accepted=bool,checks=int,artifact=str,summary=str),tool_pins,gate)
    bind("designer.package.v1",dict(case=int),dict(contract=dict,snapshot=str,graph=dict,tests=list),lab_pins,probe)
    bind("coding.package.v1",dict(case=int),dict(delta=str,trials=list),lab_pins,solve,inspect_change)
    bind("review.package.v1",dict(case=int),dict(accepted=bool,report=dict,summary=str),lab_pins,review)
    bind("coding.impact.v1",dict(repo=str,revision=str,query=str),dict(focus=list,affected=list,history=list,tests=list,details=dict,summary=str),
         lambda p:[Path(__file__),Path(e.coding.__file__),Path(impact_index.__file__),Path(repo.__file__)],issue)
    bind("knowledge.export.v1",dict(title=str),dict(document=str,artifact=str),lambda p:[Path(__file__)],export,
        lambda p,r,c:memo(p,c)==r["document"] and path(c,"Mission.md").read_bytes()==r["document"].encode()
        and sha(path(c,"Mission.md"))==r["artifact"])
