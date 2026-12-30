"""Independent replay of the two public manifest contracts for local receipts."""
from datetime import date
from fractions import Fraction
import string

POLICIES = [
    dict(op="latest",equal=["model","task"],objects={"citation":["id","revision","section"]},copy=["steps"]),
    dict(op="route",folders={"csv":"reports","txt":"notes","png":"images"},source="incoming",
         action="plan_copy",new="copy",same="skip"),
    dict(op="classifier",precision="tp/(tp+fp)",recall="tp/(tp+fn)")
]


def ensure(ok, reason="invalid manifest"):
    if not ok:
        raise ValueError(reason)


def text(x):
    ensure(type(x) is str and bool(x.strip()))
    return x


def parse(x):
    d = date.fromisoformat(text(x))
    ensure(d.isoformat()==x)
    return d


def records(items):
    ensure(type(items) is list and len(items)<=256 and all(type(i) is dict for i in items))
    return items


def reference(d):
    ensure(set(d)=={"as_of","model","task","documents"})
    now = parse(d["as_of"])
    target = (text(d["model"]),text(d["task"]))
    groups, identifiers = {}, []
    for r in records(d["documents"]):
        ensure(set(r)=={"approved","effective","expires","id","model","revision","section","steps","task"})
        identifiers.append(text(r["id"]))
        key = (text(r["model"]),text(r["task"]))
        text(r["section"])
        ensure(type(r["revision"]) is int and r["revision"]>0 and type(r["approved"]) is bool)
        ensure(type(r["steps"]) is list and r["steps"] and all(text(x) for x in r["steps"]))
        lo = parse(r["effective"])
        hi = date.max if r["expires"] is None else parse(r["expires"])
        ensure(lo<=hi)
        if key==target and r["approved"] and lo<=now<=hi:
            groups.setdefault(r["revision"],[]).append(r)
    ensure(len(identifiers)==len(set(identifiers)))
    ensure(groups,"no applicable approved document")
    rev = max(groups)
    ensure(len(groups[rev])==1,"ambiguous latest revision")
    chosen = groups[rev][0]
    return dict(status="review",citation=dict(id=chosen["id"],revision=rev,section=chosen["section"]),
                steps=chosen["steps"])


def check(name, digest):
    chars = string.ascii_letters+string.digits
    ensure(len(text(name))<=255 and name[0] in chars and name[-1] not in ". "
           and set(name)<=set(chars+"._ -") and ".." not in name)
    stem = name.partition(".")[0].strip().casefold()
    ensure(stem not in {"con","prn","aux","nul"} | {p+str(i) for p in ("com","lpt") for i in range(1,10)})
    ensure(len(text(digest))==64 and set(digest)<=set("0123456789abcdef"))


def destinations(d):
    ensure(set(d)=={"incoming","existing","action"})
    ensure(d["action"]=="plan_copy","unsupported action")
    prior, outputs = [], []
    for entry in records(d["existing"]):
        ensure(set(entry)=={"sha256","path"})
        path = text(entry["path"])
        folder, _, name = path.partition("/")
        check(name, entry["sha256"])
        ensure(folder.casefold() in ("reports","notes","images") and path.casefold() not in prior)
        prior.append(path.casefold())
    for row in records(d["incoming"]):
        ensure(set(row)=={"sha256","name"})
        n = row["name"]
        check(n,row["sha256"])
        ensure(all(x["source"][9:].casefold()!=n.casefold() for x in outputs),"duplicate source name")
        folders = [folder for suffix,folder in ((".csv","reports"),(".txt","notes"),(".png","images"))
                   if n.casefold().endswith(suffix)]
        ensure(folders,"unsupported extension")
        path = folders[0]+"/"+n
        action = "copy"
        if path.casefold() in prior:
            ensure(d["existing"][prior.index(path.casefold())]["sha256"]==row["sha256"],"destination collision")
            action = "skip"
        outputs.append(dict(action=action,source="incoming/"+n,target=path))
    return dict(status="review",actions=outputs)


def classifier_reference(d):
    ensure(type(d) is dict and set(d)=={"tp","fp","fn"})
    ensure(all(type(x) is int and 0<=x<=100000 for x in d.values()))
    tp,fp,fn=(d[k] for k in ("tp","fp","fn"))
    ensure(tp+fp>0 and tp+fn>0)
    return dict(status="review",precision=str(Fraction(tp,tp+fp)),recall=str(Fraction(tp,tp+fn)))


def verify(p,result):
    try:
        if p["policy"] not in POLICIES:
            return False
    except (KeyError,TypeError,AttributeError):
        return False
    try:
        expected = {"latest":reference,"route":destinations,"classifier":classifier_reference}[p["policy"]["op"]](p["data"])
    except (ValueError,KeyError,TypeError,AttributeError) as e:
        reasons = ("no applicable approved document","ambiguous latest revision","unsupported action",
                   "duplicate source name","unsupported extension","destination collision")
        expected = dict(status="hold", reason=str(e) if str(e) in reasons else "invalid manifest")
    return result == expected
