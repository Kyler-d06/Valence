"""Repository and natural-language jobs for Valence's single foreground worker."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from .models import ROOT, FLAGS
from .snapshot import baseline, git, digest, plain, snapshot
from .workshop import assess, locate, repair, answer
from .planning import design,examples,schema,STR
from .contracts import validate_cases

HERE=Path(__file__).parent
TEMPLATES=HERE/"templates"
SOURCES=ROOT/"var/sources"


def fingerprint():
    paths=[HERE/(name+".py") for name in ("studio","workshop","snapshot","planning","contracts","pycheck","models")]
    paths+=[HERE/"native.mjs",*sorted(TEMPLATES.glob("*.*"))]
    return digest(b"".join(p.read_bytes() for p in paths))


def manifest(root):
    return {p.relative_to(root).as_posix():digest(plain(root,p.relative_to(root)).read_bytes())
            for p in root.rglob("*") if ".git" not in p.relative_to(root).parts and
            "var" not in p.relative_to(root).parts and "__pycache__" not in p.parts and p.is_file()}


def scaffold(root,plan,brief):
    for name in ("app.py","app.js","app.css","index.html","checks.py"):
        shutil.copyfile(TEMPLATES/name,root/("test_app.py" if name=="checks.py" else name))
    shutil.copyfile(HERE/"pycheck.py",root/"runner.py")
    (root/"spec.json").write_text(json.dumps(plan,indent=2),encoding="utf8")
    (root/"README.md").write_text("# "+plan["title"]+"\n\n"+brief+
        "\n\nRun python -B app.py and open the loopback URL it prints. "
        "Run python -B test_app.py for checks. Use POST /api/run with a JSON object "
        "containing name and args. History stays in var/history.sqlite. "
        "The CLI accepts --run NAME --args JSON_ARRAY. Only reviewed local input is intended.\n",encoding="utf8")


def inventory(root,prompt):
    words=set(re.findall("[a-z0-9]+",prompt.lower()))
    matches=[]
    for path in root.rglob("*"):
        if path.suffix not in {".py",".js",".cjs",".mjs"} or ".git" in path.parts:
            continue
        rel=path.relative_to(root).as_posix()
        if "test" in path.name.lower() or path.stat().st_size>512000:
            continue
        try:
            code=path.read_text(encoding="utf8")
        except UnicodeError:
            continue
        pattern=(r"^def (\w+)\(" if path.suffix==".py" else
                 r"^(?:export )?(?:function |(?:const|let) )(\w+)(?:\(|\s*=\s*[^;\n]*=>)")
        for m in re.finditer(pattern,code,re.M):
            symbol=m[1]
            label=rel+":"+symbol
            score=10*(symbol.lower() in prompt.lower())+len(words.intersection(re.findall("[a-z0-9]+",label.lower())))
            matches.append((-score,label))
    return [label for _,label in sorted(matches)[:20]]


def infer(root,request,lane,events):
    jobs=[]
    targets=request.get("targets",[])
    if not targets:
        offered=inventory(root,request["prompt"])
        if not offered:
            raise ValueError("No matching top-level Python or JavaScript functions")
        # Explicit unique symbols in the brief need no model selection.
        named=[label for label in offered if re.search(r"(?<![\w])"+re.escape(label.rsplit(":",1)[1])+r"(?![\w])",request["prompt"],re.I)]
        symbols=[label.rsplit(":",1)[1].lower() for label in named]
        if 1<=len(named)<=3 and len(set(symbols))==len(symbols):
            targets=named
        else:
            issued=[]
            for label in offered:
                if len((request["prompt"]+"\n"+"\n".join(issued+[label])).encode())>1900:break
                issued.append(label)
            if not issued:raise ValueError("Scope is too large; specify a function")
            raw,event=answer(lane,"27b","Select one to three relevant functions from the issued list. Include each necessary function, not unrelated ones.",
                             request["prompt"]+"\n"+"\n".join(issued),250,
                             schema(dict(targets=dict(type="array",minItems=1,maxItems=3,items=dict(type="string",enum=issued)))))
            if event["result"]!="proposed":raise ValueError("Incomplete target selection")
            targets=json.loads(raw)["targets"]
            if not isinstance(targets,list) or not 1<=len(targets)<=3 or len(set(targets))!=len(targets) or any(x not in issued for x in targets):
                raise ValueError("Unissued, duplicate or too many functions")
            events.append(event|dict(unit="selection",result="accepted"))
    for target in targets:
        rel,sep,name=target.rpartition(":")
        if not sep or rel not in request["sources"]:
            raise ValueError("Unissued file")
        code=plain(root,rel).read_text(encoding="utf8")
        item=locate(code,name,"python" if rel.endswith(".py") else "javascript")
        feedback=""
        for attempt in range(3):
            raw,event=answer(lane,"27b","Design 3 to 5 distinct-input regression tests. Return examples as a JSON string "
                 "encoding pairs [[argumentArray, expectedValue], ...]. Example for add: [[[2,3],5],[[0,1],1]]. "
                 "Check the requested fix and working behavior. Use JSON values and calculate expected results.",
                 request["prompt"]+"\n"+item["source"]+feedback,600,schema(dict(examples=STR)))
            event["unit"]="tests "+name
            events.append(event)
            try:
                if event["result"]!="proposed":raise ValueError("Incomplete examples")
                tests=examples(json.loads(raw)["examples"])
                validate_cases(tests,len(item["args"]),minimum=2,maximum=16,unique=True)
                event["result"]="accepted"
                break
            except (ValueError,TypeError,KeyError) as exc:
                event["result"]="invalid"
                feedback="\nCorrect the examples: "+str(exc)[:150]
        else:raise ValueError("Generated test contract could not be made consistent")
        jobs.append(dict(file=rel,symbol=name,tests=tests,goal=request["prompt"]))
    return jobs


def prepare(request,folder,lane):
    root=folder/"repo"
    events=[]
    brief=request["prompt"]
    if request["kind"]=="build":
        root.mkdir()
        base=baseline(root)
        plan=design(lane,brief,events)
        jobs=plan["jobs"]
        (root/"logic.py").write_text("".join("def "+j["symbol"]+"("+", ".join(j["args"])+"):\n    return None\n\n"
                                    for j in jobs),encoding="utf8")
        scaffold(root,plan,brief)
    else:
        source=SOURCES/request["source_id"]
        if snapshot(source,root)!=request["sources"]:
            raise ValueError("Frozen repository changed")
        base=baseline(root)
        jobs=request.get("jobs") or infer(root,request,lane,events)
        plan=dict(title=brief[:70],jobs=jobs)
    changes=[]
    for job in jobs:
        if request["kind"]=="repair" and job["file"] not in request["sources"]:
            raise ValueError("File outside approved snapshot")
        validate_cases(job["tests"]+job.get("holdout",[]),maximum=128)
    for job in jobs:
        r=repair(root,job,lane)
        events+=r.pop("events")
        changes.append(r)
    git(root,"add","-f","-N","--all")
    diff=git(root,"diff","--no-ext-diff","HEAD")
    return dict(studio=1,kind=request["kind"],base=base,plan=plan,changes=changes,events=events,
                hashes=manifest(root),changed=bool(diff)),diff


def verify(root,report):
    if manifest(root)!=report["hashes"]:
        raise ValueError("Source tree drift")
    passed=total=0
    for job in report["plan"]["jobs"]:
        path=plain(root,job["file"])
        lang="python" if path.suffix==".py" else "javascript"
        item=locate(path.read_text(encoding="utf8"),job["symbol"],lang)
        tests=job["tests"]+job.get("holdout",[])
        validate_cases(tests,len(item["args"]),maximum=128)
        results=assess(item,lang,job["symbol"],tests)
        passed+=sum(results)
        total+=len(results)
        if lang=="javascript":
            subprocess.run(["node","--check",str(path)],check=True,capture_output=True,timeout=10,creationflags=FLAGS)
        else:
            compile(path.read_text(encoding="utf8"),str(path),"exec")
    if report["kind"]=="build":
        # Whole-app smoke is one independent mandatory check. If pure functions
        # already fail, skip the generated app test rather than lose the receipt
        # to a CalledProcessError. A skip cannot count as a pass.
        unit_ok=total>0 and passed==total
        total+=1
        if unit_ok:
            try:
                subprocess.run(["node","--check",str(root/"app.js")],check=True,capture_output=True,timeout=10,creationflags=FLAGS)
                subprocess.run([sys.executable,"-B","test_app.py"],cwd=root,check=True,capture_output=True,
                               timeout=90,creationflags=FLAGS)
                passed+=1
            except (subprocess.CalledProcessError,subprocess.TimeoutExpired,OSError):
                pass
    return passed,total


def register(record,catalog):
    if record["kind"] not in ("build","repair") or not 1<=len(record["prompt"].encode())<=1100:
        raise ValueError("Brief must be 1–1100 UTF-8 bytes")
    raw=json.dumps(dict(mode="studio",task=record),sort_keys=True,allow_nan=False).encode()
    if len(raw)>1500000:
        raise ValueError("Work order too large")
    profile="code_"+digest(raw)
    catalog.mkdir(parents=True,exist_ok=True)
    path=catalog/(profile+".json")
    if not path.exists():
        with path.open("xb") as f:
            f.write(raw)
    if path.read_bytes()!=raw:
        raise ValueError("Catalog entry changed")
    return profile
