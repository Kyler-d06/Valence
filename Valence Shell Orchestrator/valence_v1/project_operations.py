"""Bounded local review operations. No evaluator, shell or project imports."""

# A new preview cannot silently repin code changed since module import.
from hashlib import sha256 as _constants_sha256
from pathlib import Path as _ConstantsPath
try:
    _constants_load_sha=_constants_sha256(_ConstantsPath(__file__).read_bytes()).hexdigest()
except OSError:
    _constants_load_sha=None

import ast
import difflib
import json
import re

import repo_intake
import selected_input as selection
import repository_admission as repo


def require(ok, message):
    if not ok:
        raise ValueError(message)


def document(raw, action, term):
    text = raw.decode("utf-8-sig")
    lines = text.splitlines()
    require(lines and len(lines) <= 10000 and all(len(x) <= 1000 for x in lines),
            "Choose a nonempty UTF-8 manual with shorter lines.")
    require(all(c.isprintable() or c in "\n\r\t" for c in text), "Unsupported text controls.")
    indexed = [(i, line) for i, line in enumerate(lines, 1) if line.strip()]
    require(indexed, "No text found.")
    status = "retrieved"
    if action == "summary":
        # An extractive outline with the first sentence/line of each section.
        hits = []
        for i, line in indexed:
            if not hits or line.lstrip().startswith("#") or hits[-1][1].lstrip().startswith("#"):
                hits.append((i, line))
        if len(hits) == 1:
            hits = indexed[:5]
        status = "extractive overview"
    elif action == "lookup":
        hits = [(i, line) for i, line in indexed if term.casefold() in line.casefold()]
    else:
        hits = [(i, line) for i, line in indexed if ":" in line and
                line.partition(":")[0].strip().casefold() == term.casefold()]
        values = {line.partition(":")[2].strip() for _, line in hits}
        status = "conflict" if len(values) > 1 else "missing" if not any(values) else "verified transcription"
    evidence = [dict(line=f"L{i}", quote=line) for i, line in hits[:12]]
    result = dict(operation=action, query=term, finding=status if hits else "missing",
                  matches=len(hits), truncated=len(hits)>12, evidence=evidence)
    if status == "verified transcription":
        result["value"] = next(iter(values))
    # Check returned quotes against the original byte stream's logical lines.
    source = raw.decode("utf-8-sig").splitlines()
    for item in evidence:
        require(source[int(item["line"][1:])-1] == item["quote"], "Citation mismatch.")
        if "value" in result:
            require(item["quote"].split(":", 1)[1].strip() == result["value"], "Value mismatch.")
    return result


NUMBER = r"(?:0|[1-9][0-9]{0,8})"
NAME = r"[A-Z][A-Z0-9_]{0,47}"
CHANGE = re.compile(fr"change ({NAME}) from ({NUMBER}) to ({NUMBER}) and check (\1) equals ({NUMBER})")


def patch(path, raw, match):
    # Use the workspace's pure validator without initializing the package catalog.
    from code_file_rules import validate_files
    key, old, new, _, expected = match.groups()
    text = raw.decode("ascii")
    validate_files([dict(path=path.name, text=text)])
    lines = text.splitlines(keepends=True)
    require(1 <= len(lines) <= 128 and all(re.fullmatch(fr"{NAME} = {NUMBER}\r?\n", x) for x in lines),
            "Choose an ASCII Python constants file with one NAME = integer per line and final newline.")
    before = dict(line.strip().split(" = ") for line in lines)
    require(len(before)==len(lines) and before.get(key)==old and old!=new,
            "Check the original constant, duplicate keys and proposed value.")
    updated = [line.replace(" = "+old, " = "+new) if line.startswith(key+" = ") else line for line in lines]
    candidate = "".join(updated)
    # Separate parser for the fixture, no eval, import, compilation or execution.
    parsed = ast.parse(candidate)
    actual = {x.targets[0].id: x.value.value for x in parsed.body}
    require(actual == {k:int(v) for k,v in (before | {key:expected}).items()},
            "Acceptance failed. Check the expected integer and unchanged constants.")
    def diff(a,b):
        return "".join(difflib.unified_diff(a,b,"a/"+path.name,"b/"+path.name))
    return dict(plan=f"Replace only {key} in an isolated memory copy", diff=diff(lines,updated),
                candidate_sha256=repo.sha(candidate.encode()), dependencies=[],
                acceptance=dict(expected=int(expected), actual=actual[key], unchanged=len(before)-1),
                rollback=diff(updated,lines), applied=False)


def lesson(raw):
    import learning as teacher
    from lesson_oracle import reference
    rows = repo.strict_json(raw)
    require(type(rows) is list and 2 <= len(rows) <= 8, "Supply two to eight observations.")
    demos = []
    for row in rows:
        require(repo.keys(row, "family input actions offset_ms") and row["family"] in ("grid","events","event_grid")
                and type(row["actions"]) is list and row["actions"], "Check observation fields.")
        d = teacher.demo(row["family"], "document", row["input"], row["actions"], repo.sha(raw), row["offset_ms"])
        teacher.gateway(d, {teacher.digest(d):"document"})
        require(row["family"] == rows[0]["family"], "Use one lesson family.")
        demos.append(d)
    family = rows[0]["family"]
    derived = False
    try:
        steps = teacher.infer(demos)
    except ValueError:
        # Grid demonstrations may show the completed turn, omitting the transpose.
        # Keep the original observations intact and mark the proposed decomposition.
        require(family=="grid" and all(len(d["actions"])==2 for d in demos),
                "Provide distinct unambiguous demonstrations of each transition.")
        expanded = [dict(d, actions=[teacher.tools.apply(d["input"],"transpose"), *d["actions"]]) for d in demos]
        steps = teacher.infer(expanded)
        require(steps == ["transpose","reverse_columns","complement"], "Unsupported rotation.")
        derived = True
    for d in demos:
        params = dict(table=d["input"], steps=steps)
        result = teacher.tools.execute(params)
        require(teacher.tools.verify(params,result) and result["states"][int(derived):]==d["actions"]
                and reference(family,d["input"])==d["output"], "Independent demonstration check failed.")
    return dict(observations=demos, steps=steps, derived_transpose=derived, capability="review.table_steps",
                checks=["registered transition verifier", "lesson oracle"], transfer="required",
                limitation="Digit tables only. Fresh independent transfer and separate teacher admission required.")


def repository(path, workspace, names, adapter, github, consent, expected_commit, version_guard):
    require(version_guard()==expected_commit, "Repository revision changed before read.")
    if github:
        require(github["commit"]==expected_commit, "GitHub commit differs from selected checkout.")
    report = repo.inspect(path, workspace, names, expected_commit=expected_commit)
    require(version_guard()==expected_commit, "Repository revision changed during read.")
    require(report["status"]=="review_only" and report.get("commit")==expected_commit,
            "Check committed bytes, Git metadata, revision and file scope.")
    require(report["license"] and all(m["status"]=="static_metadata_only" for m in report["metadata"]["manifests"]),
            "Include a recognized license and every supported dependency manifest. Unknown declarations held.")
    source = {k:report[k] for k in ("workspace","root","commit","files","license")}
    out = dict(commit=source["commit"],files=source["files"],license=source["license"],
               inventory=report["metadata"],source_sha=report["source_sha"],
               access="Selected committed files and local Git metadata only. No installation or project execution.")
    if github:
        require(github["commit"]==source["commit"], "GitHub commit differs from selected checkout.")
        out["github_claim"] = github["repository"]
        out["origin_verified"] = False
    if adapter:
        import benign_adapter_candidate as foundry
        require(not any(m["dependencies"] for m in report["metadata"]["manifests"]),
                "Dependency approval unavailable. Use a dependency-free descriptor project.")
        descriptors = [n for n in names if n in ("adapter.json","valence-adapter.json")]
        require(len(descriptors)==1, "Select one adapter descriptor.")
        grant = dict(source,schema="repository-source-grant/1",scope="static_read_only",approved=True)
        require(version_guard()==expected_commit, "Repository revision changed before proposal consent.")
        consent("Approve this exact static snapshot for an inert native adapter proposal?\n"+
                json.dumps(source,indent=2))
        require(version_guard()==expected_commit, "Repository revision changed after proposal consent.")
        pin = repo.digest(grant)
        snapshot = repo.snapshot(path,grant,pin)
        require(snapshot.get("status")=="review_only" and snapshot.get("commit")==expected_commit and
                version_guard()==expected_commit, "Repository snapshot changed before descriptor read.")
        name = descriptors[0]
        sha = next(x["sha256"] for x in source["files"] if x["path"]==name)
        raw=repo.read_plain(path,name)
        require(version_guard()==expected_commit, "Repository changed during descriptor read.")
        out["proposal"] = foundry.proposal(snapshot,pin,name,raw,sha)
    require(version_guard()==expected_commit, "Repository revision changed before result.")
    return out


def plan(s, goal):
    import work_compiler as compiler
    nodes = compiler.sequence(goal)
    require(nodes, "Specify two to six supported steps joined by then. Clarify any extra constraint before planning.")
    compiled = compiler.compose(s,nodes,None)
    compiler.verify(s,compiled)
    return dict(goal=goal, known=nodes, steps=compiled["tasks"], checks=compiled["mission"]["requirements"],
                types=compiled["mission"]["bindings"], unknown=["execution approval","actual results"],
                scope="Proposal only. Review every step before using the existing mission workflow.")

MIGRATION = re.compile(r"(rename [A-Za-z][A-Za-z0-9_]* to [A-Za-z][A-Za-z0-9_]* in ([A-Za-z][A-Za-z0-9_]*\.py)) with (.+)")
WORKER_SHA = "96978034ffcb9c3111c33fe41f21fd21c371167d8088df1a8555ed809782db79"


def migrate(path, workspace, request, consent, guard, version_guard):
    """Use the existing contained source transformer and independent AST referee."""
    issue, target, scope = request.groups()
    names = [target, *scope.split(" ")]
    require(3 <= len(names) <= 8 and len(set(names))==len(names)
            and all(selection._safe_component(n) and
                    (n in repo.LICENSE_FILES or n in repo_intake.MANIFESTS or
                     re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*\.py", n)) for n in names),
            "List a provider, direct callers, license and manifests at the repository root.")
    consent("Confirm ownership. Read local Git metadata, committed and current bytes for "+
            ", ".join(names)+" to plan a scoped compatibility patch?")
    expected_commit=version_guard()
    out = repository(path,workspace,names,False,None,consent,expected_commit,version_guard)
    require(not any(m["dependencies"] for m in out["inventory"]["manifests"]),
            "Use a project without declared external dependencies.")
    files={}
    for n in names:
        if n.endswith(".py"):
            require(version_guard()==expected_commit, "Repository revision changed before migration read.")
            files[n]=repo.read_plain(path,n,60000)
    require(version_guard()==expected_commit, "Repository revision changed during migration read.")
    pins = {f["path"]:f["sha256"] for f in out["files"]}
    require(all(repo.sha(b)==pins[n] and b.endswith(b"\n") and b"\r" not in b
                and len(b.splitlines())<=256 and max(map(len,b.splitlines()))<=200
                for n,b in files.items()), "Use short committed LF Python sources.")
    import api_flow
    import boundary
    import code_workspace
    code_workspace.validate_files([dict(path=n,text=b.decode("ascii")) for n,b in files.items()])
    plan = api_flow.contract(files,issue)
    require(plan["worker"]==WORKER_SHA and set(files)==set(plan["edits"])|set(plan["unchanged"]),
            "Check the pinned worker and include only resolved callers.")
    require(version_guard()==expected_commit, "Repository revision changed before transformer consent.")
    consent("Approve one isolated Valence transformer and the built-in AST compatibility fixtures? "
            "No project code runs. Only selected forwarding references are checked.\n"+
            json.dumps(dict(commit=out["commit"],edits=plan["edits"],checks=plan["challenge"]),indent=2))
    def guarded_transform():
        guard()
        require(version_guard()==expected_commit, "Repository revision changed before or during transform.")
    guarded_transform()
    boundary.destination(boundary.HERE,boundary.HERE/"var").mkdir(exist_ok=True)
    after, trials, proof = api_flow.search(plan,files,guarded_transform)
    require(version_guard()==expected_commit, "Repository revision changed during transform.")
    require(after and proof and api_flow.referee.review(plan,files,after)==proof,
            "Compatibility fixtures failed. Check the provider and all forwarding calls.")
    require(repo.inspect(path,workspace,names,expected_commit=expected_commit).get("source_sha")==out["source_sha"],"Source drift.")
    require(version_guard()==expected_commit, "Repository revision changed before migration result.")
    def delta(a,b):
        return "".join("".join(difflib.unified_diff(a[n].decode().splitlines(True),
                       b[n].decode().splitlines(True),"a/"+n,"b/"+n)) for n in sorted(a))
    out.update(plan=issue, diff=delta(files,after), rollback=delta(after,files), applied=False,
               acceptance=proof, worker_sha=WORKER_SHA, trials=trials, limitations=plan["risk"],
               candidate_pins={n:repo.sha(b) for n,b in after.items()})
    return out
