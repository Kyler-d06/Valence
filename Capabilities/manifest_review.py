"""Pure JSON manifest operations. No filesystem access to names in manifests."""
from datetime import date
import re
from pathlib import Path


def hold(reason="invalid manifest"):
    return {"status":"hold","reason":reason}


def field(value):
    if type(value) is not str or not value.strip():
        raise ValueError
    return value


def day(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", field(value)):
        raise ValueError
    return date.fromisoformat(value)


def rows(value):
    if type(value) is not list or len(value)>256 or any(type(r) is not dict for r in value):
        raise ValueError
    return value


def latest(data, policy):
    if set(data)!={"model","task","as_of","documents"}:
        return hold()
    cutoff = day(data["as_of"])
    for name in policy["equal"]:
        field(data[name])
    candidates, seen = [], set()
    for doc in rows(data["documents"]):
        if set(doc)!={"id","model","task","revision","section","steps","approved","effective","expires"}:
            return hold()
        key = field(doc["id"])
        if key in seen or type(doc["approved"]) is not bool:
            return hold()
        seen.add(key)
        field(doc["section"])
        for name in policy["equal"]:
            field(doc[name])
        if type(doc["revision"]) is not int or doc["revision"] < 1:
            return hold()
        if type(doc["steps"]) is not list or not doc["steps"]:
            return hold()
        for entry in doc["steps"]:
            field(entry)
        start = day(doc["effective"])
        end = day(doc["expires"]) if doc["expires"] is not None else date.max
        if start > end:
            return hold()
        if (doc["approved"] and start <= cutoff <= end and
            all(doc[k] == data[k] for k in policy["equal"])):
            candidates.append(doc)
    if not candidates:
        return hold("no applicable approved document")
    candidates.sort(key=lambda d:d["revision"], reverse=True)
    if len(candidates)>1 and candidates[0]["revision"] == candidates[1]["revision"]:
        return hold("ambiguous latest revision")
    doc = candidates[0]
    return {"status":"review", **{k:{f:doc[f] for f in fields} for k,fields in policy["objects"].items()},
            **{k:doc[k] for k in policy["copy"]}}


def filename(name):
    if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_. -]{0,254}",field(name))
        or name.endswith((" ",".")) or ".." in name
        or re.fullmatch(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9]", name.split(".")[0].rstrip().upper())):
        raise ValueError
    return name


def fingerprint(row):
    if not re.fullmatch("[a-f0-9]{64}",field(row["sha256"])):
        raise ValueError
    return row["sha256"]


def plan(data, policy):
    if set(data)!={"action","incoming","existing"}:
        return hold()
    if data["action"] != policy["action"]:
        return hold("unsupported action")
    existing, batch, output = {}, set(), []
    for item in rows(data["existing"]):
        if set(item)!={"path","sha256"}:
            return hold()
        folder, leaf = field(item["path"]).split("/")
        path = folder.lower()+"/"+filename(leaf).lower()
        if folder.lower() not in policy["folders"].values() or path in existing:
            return hold()
        existing[path] = fingerprint(item)
    for item in rows(data["incoming"]):
        if set(item)!={"name","sha256"}:
            return hold()
        name = filename(item["name"])
        value = fingerprint(item)
        if name.lower() in batch:
            return hold("duplicate source name")
        batch.add(name.lower())
        folder = policy["folders"].get(name.lower().rpartition(".")[2] if "." in name else "")
        if not folder:
            return hold("unsupported extension")
        path = folder+"/"+name
        prior = existing.get(path.lower())
        if prior and prior != value:
            return hold("destination collision")
        output.append(dict(source=policy["source"]+"/"+name, target=path,
                           action=policy["same" if prior else "new"]))
    return dict(status="review", actions=output)


def classifier(data, policy):
    """Compose two reviewed weighted averages over the bounded count domain."""
    import exact_reasoning as exact
    if (type(data) is not dict or set(data)!={"tp","fp","fn"}
            or any(type(v) is not int or not 0<=v<=100000 for v in data.values())):
        return hold()
    tp=data["tp"]
    if tp+data["fp"]==0 or tp+data["fn"]==0:
        return hold()
    expr=exact.portfolio()
    def ratio(other):
        return exact.calculate("weighted",dict(a=1,b=tp,c=0,d=other),expr)
    return dict(status="review",precision=ratio(data["fp"]),recall=ratio(data["fn"]))


def execute(p):
    try:
        return {"latest":latest,"route":plan,"classifier":classifier}[p["policy"]["op"]](p["data"],p["policy"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return hold()


def infer(examples):
    """Bind projected keys, extension routing and collision decisions from reviewed pairs."""
    if len(examples)<2 or len({r["request"] for r in examples})!=1:
        raise ValueError("Need consistent examples")
    data = examples[0]["input"]
    if set(data)=={"tp","fp","fn"}:
        from fractions import Fraction
        from itertools import permutations
        keys=("tp","fp","fn")
        for row in examples:
            before=row["input"]
            if type(before) is not dict or set(before)!=set(keys) or any(
                    type(v) is not int or not 0<=v<=100000 for v in before.values()):
                raise ValueError("Invalid classifier demonstration")
        for metric,other in (("precision","fp"),("recall","fn")):
            matches=[]
            for a,b in permutations(keys,2):
                if all((den:=row["input"][a]+row["input"][b])>0 and
                       str(Fraction(row["input"][a],den))==row["reviewed_output"].get(metric)
                       for row in examples):
                    matches.append((a,b))
            if matches!=[("tp",other)]:
                raise ValueError("Ambiguous or unapproved classifier composition")
        policy = dict(op="classifier", precision="tp/(tp+fp)", recall="tp/(tp+fn)")
    elif "documents" in data:
        policy = dict(op="latest", equal=sorted(set(data)-{"documents","as_of"}), objects={}, copy=[])
        for name, value in examples[0]["reviewed_output"].items():
            if isinstance(value,dict):
                policy["objects"][name]=sorted(value)
            elif name!="status":
                policy["copy"].append(name)
    else:
        policy = dict(op="route", folders={}, action=data["action"])
        for r in examples:
            before = r["input"]
            prior = {item["path"].lower() for item in before["existing"]}
            for row,out in zip(before["incoming"],r["reviewed_output"]["actions"],strict=True):
                src, leaf = out["source"].split("/")
                folder, target = out["target"].split("/")
                if leaf != target or target != row["name"]:
                    raise ValueError("Inconsistent name binding")
                policy["source"] = src
                policy["folders"][leaf.lower().rsplit(".",1)[1]] = folder
                policy["same" if out["target"].lower() in prior else "new"] = out["action"]
    if any(execute(dict(policy=policy,data=r["input"])) != r["reviewed_output"] for r in examples):
        raise ValueError("Demonstration conflicts with contract")
    return policy


def register(s,f):
    import manifest_referee
    # The student route requires a current exact lesson binding, including the
    # source pins. The capability rechecks it before/after execution and on audit.
    def binding(p):
        import transfer_student
        return transfer_student.binding_current(p["binding"],p["policy"])
    def validate(p):
        if set(p)!={"policy","data","binding"} or any(type(v) is not dict for v in p.values()):
            raise ValueError("Expected policy, input and current lesson binding")
        if p["policy"] not in manifest_referee.POLICIES:
            raise ValueError("Unreviewed data contract")
        binding(p)
    def sources(p):
        import transfer_student
        return [Path(__file__),Path(manifest_referee.__file__),Path(transfer_student.__file__),
                *binding(p), *([*f.reg.expr_sources({})] if p["policy"]["op"]=="classifier" else [])]
    def verified(p,result):
        binding(p)
        return manifest_referee.verify(p,result)
    key = "review.manifest.v1"
    if key not in f.reg.REGISTRY:
        f.reg.register(f.reg.Capability(key, "Review", "Plan or cite from supplied data", validate,
              sources, execute, verified, verifier_version=2))
    cap = f.reg.REGISTRY[key]
    def run(p, ctx):
        return dict(receipt=f.reg.make_receipt(cap,p,ctx["job"],ctx["step"],1,cap.pins(p)))
    def verify(p, result, ctx):
        return f.reg.verify_receipt(cap,p,result["receipt"],ctx["job"],ctx["step"],1,cap.pins(p))
    s.actions[key] = f.Action({"policy":dict,"data":dict,"binding":dict},{"receipt":dict},lambda p:list(cap.pins(p)),run,verify)
