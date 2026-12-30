"""Shadow-only mutation of context and model routing. Never mutate the evaluator."""
import json
from .models import ROOT
from .repair import TASKS, DEFAULT, check, solve, sha

ACTIVE = ROOT/"var/active.json"
POLICIES = {
    "baseline":DEFAULT,
    "spec":dict(first="9b",examples=6,spec_first=True),
    "large":dict(first="27b",examples=6,spec_first=True),
}
SPLITS = {"discovery":"shipping","transfer":"tickets","guard":"temperature"}


def active():
    return ACTIVE.read_text().strip() if ACTIVE.exists() else "baseline"


def evaluate(task,lane,policy):
    bodies,events=solve(task,lane,POLICIES[policy])
    return dict(bodies=bodies,events=events,checks=check(task,bodies,True),
                tokens=sum(e["usage"]["total_tokens"] for e in events))


def proposal(champion,discovery):
    # An unchanged or still failing repair motivates fresh specification context.
    if not all(discovery["checks"].values()):
        return "large" if champion=="spec" else "spec"
    if champion=="large":
        return "spec"
    return None


def compare(pairs):
    if set(pairs)!=set(SPLITS):
        return False
    improved=False
    for pair in pairs.values():
        before,after=pair["before"],pair["after"]
        a,b=before["checks"],after["checks"]
        if not a or a.keys()!=b.keys() or any(a[k] and not b[k] for k in a):
            return False
        if not all(b.values()):
            return False
        improved |= sum(b.values())>sum(a.values()) or after["tokens"]<before["tokens"]
    return improved and sum(p["after"]["tokens"] for p in pairs.values()) <= sum(p["before"]["tokens"] for p in pairs.values())


def version():
    base=ROOT/"coding"
    return sha(b"".join((base/name).read_bytes() for name in
               ("tasks.json","repair.py","models.py","check.mjs","checked_gate.mjs","evolution.py")))


def cycle(lane,folder):
    champion=active()
    folder.mkdir(parents=True,exist_ok=False)
    report=dict(champion=champion,version=version(),pairs={},eligible=False)
    path=folder/"round.json"
    for split,name in SPLITS.items():
        task=TASKS[name]
        before=evaluate(task,lane,champion)
        if split=="discovery":
            report["candidate"]=proposal(champion,before)
            if not report["candidate"]:
                report["saturated"]=before
                break
        after=evaluate(task,lane,report["candidate"])
        report["pairs"][split]=dict(before=before,after=after)
        path.write_text(json.dumps(report,indent=2))
    report["eligible"]=compare(report["pairs"])
    path.write_text(json.dumps(report,indent=2))
    return path


def promote(path,expected):
    raw=path.read_bytes()
    r=json.loads(raw)
    if sha(raw)!=expected or r["version"]!=version() or r["champion"]!=active():
        raise ValueError("Review hash, source or incumbent changed")
    if not compare(r["pairs"]) or r["candidate"] not in POLICIES:
        raise ValueError("No proven improvement")
    for split,pair in r["pairs"].items():
        for arm in pair.values():
            if check(TASKS[SPLITS[split]],arm["bodies"],True)!=arm["checks"]:
                raise ValueError("Replay mismatch")
    temp=ACTIVE.with_suffix(".tmp")
    temp.write_text(r["candidate"])
    temp.replace(ACTIVE)
