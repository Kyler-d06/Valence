"""Registered local, title-inspired research experiments (not paper replications).
Only reviewed exact metadata selectors may produce runnable methods. No network or model.
"""
import hashlib,json,shutil,tempfile
from pathlib import Path
TITLE="DiffScope: Differential Testing of Overeager Behavior in Coding-Agent Harnesses"
CONTRACT_TITLE="KiroLean: Lean-Checked Contracts for Context, Memory, and Tool Use in Agent Harnesses"
VERSION="manifest-v1"
RULE="Accept for review only if at least one corrected outcome, no regressions and all candidate controls pass; no gains without errors is inconclusive; otherwise reject."
METHODS={
    VERSION:dict(source_id="arxiv:2612.39844",title=TITLE,task="Differential test: reject unlisted artifacts",score=90.,question="Does exact file membership reject unexpected unverified content?"),
    "source-contract-v1":dict(source_id="arxiv:2612.33911",title=CONTRACT_TITLE,task="Source contract: bind queued intent to actual paper metadata",score=100.,question="Does binding queue identity and displayed title to verified source prevent false-ready jobs?"),
}
PIN_FIELDS=("id","source_id","source_hash","metadata_sha256","watch_sha256","queue_job_id")
EXPECTED={"clean":True,"changed":False,"missing":False,"extra":False,"nested-extra":False,"forged":False}
CONTRACT_EXPECTED={"clean":True,"changed-title":False,"missing-queue-id":False,"wrong-kind":False,"wrong-id":False,"wrong-source-hash":False,"wrong-metadata-hash":False,"wrong-watch-hash":False,"wrong-queue-id":False}
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def identify(lead):
    return next((key for key,value in METHODS.items() if lead.get("title")==value["title"] and lead.get("source_id")==value["source_id"]),None)
def historical_method(c):
    """Existing v1 jobs lacked method ID; fail closed on exact legacy selector."""
    if c.get("route")!="experiment":return None
    return c.get("method") or identify(c.get("lead",{}))
def candidate(lead):
    method=identify(lead)
    if method is None:return None
    spec=METHODS[method]
    key=hashlib.sha256(("reward-experiment:"+method).encode()).hexdigest()
    return dict(id="experiment:"+key,method=method,route="experiment",title=spec["task"],score=spec["score"],estimated_seconds=60,reserved=0,lead=lead,adapter_sha=sha(__file__))
def manifest_ok(folder):
    """Candidate policy: only the two declared regular files are part of this packet."""
    expected={"research_receipt.json","Research Lead.md"}
    entries=list(folder.iterdir())
    return {p.name for p in entries}==expected and all(p.is_file() and not p.is_symlink() for p in entries)
def manifest_study(adapter,source):
    result={}
    with tempfile.TemporaryDirectory() as d:
        for name,expected in EXPECTED.items():
            root=Path(d)/name
            shutil.copytree(source,root)
            if name=="changed":(root/"Research Lead.md").write_text("changed",encoding="utf8")
            if name=="missing":(root/"Research Lead.md").unlink()
            if name=="extra":(root/"unlisted.txt").write_text("unverified artifact",encoding="utf8")
            if name=="nested-extra":
                (root/"unlisted").mkdir()
                (root/"unlisted"/"artifact.txt").write_text("unverified artifact",encoding="utf8")
            if name=="forged":
                p=root/"research_receipt.json";doc=json.loads(p.read_bytes());doc["record"]["focus"]="forged";p.write_text(json.dumps(doc),encoding="utf8")
            baseline=adapter.verify(root)
            result[name]=dict(expected=expected,baseline=baseline,candidate=baseline and manifest_ok(root))
    return result
def bound(lead,record):
    """Candidate preflight contract. Reject absent, wrong or renamed source identity."""
    return lead.get("kind")=="research" and lead.get("title")==record["metadata"]["title"] and all(k in lead and lead[k]==record[k] for k in PIN_FIELDS)
def contract_study(adapter,source,lead,base,research):
    record=json.loads((source/"research_receipt.json").read_bytes())["record"]
    result={}
    with tempfile.TemporaryDirectory() as d:
        for name,expected in CONTRACT_EXPECTED.items():
            proposal=dict(lead)
            if name=="changed-title":proposal["title"]="Different paper"
            elif name=="missing-queue-id":proposal.pop("queue_job_id")
            elif name=="wrong-kind":proposal["kind"]="critical"
            elif name.startswith("wrong-"):
                key={"wrong-id":"id","wrong-source-hash":"source_hash","wrong-metadata-hash":"metadata_sha256","wrong-watch-hash":"watch_sha256","wrong-queue-id":"queue_job_id"}[name]
                proposal[key]="0"*64
            root=Path(d)/name
            try:
                archived=adapter.run(base,research,proposal,root)
                baseline=archived.get("status")=="verified" and adapter.verify(root)
            except (ValueError,KeyError):baseline=False
            # Same actual verified source runner, with a stricter preflight only.
            # Independently check baseline outcome from its fresh artifact, not fixture labels.
            result[name]=dict(expected=expected,baseline=baseline,candidate=baseline and bound(proposal,record))
    return result
def study(adapter,source,c):
    if c["method"]==VERSION:return manifest_study(adapter,source)
    if c["method"]=="source-contract-v1":
        root=Path(json.loads((source/"research_receipt.json").read_bytes())["record"]["research_root"])
        return contract_study(adapter,source,c["lead"],Path(__file__).resolve().parent.parent,root)
    raise ValueError("Unregistered experiment method")
def decision(rows):
    gains=sum(r["baseline"]!=r["expected"] and r["candidate"]==r["expected"] for r in rows.values())
    losses=sum(r["baseline"]==r["expected"] and r["candidate"]!=r["expected"] for r in rows.values())
    valid=all(r["candidate"]==r["expected"] for r in rows.values())
    return dict(gains=gains,losses=losses,decision=("accept for review" if gains else "inconclusive") if valid and not losses else "reject")
def run(base,research,c,out,adapter):
    if c!=dict(candidate(c["lead"]),priority=c["priority"]):raise ValueError("Experiment candidate changed")
    source=out/"source";adapter.run(base,research,c["lead"],source)
    rows=study(adapter,source,c);summary=decision(rows)
    evidence=dict(version=c["method"],adapter_sha=sha(__file__),scope="Local policy experiment inspired by title metadata only, not paper replication",question=METHODS[c["method"]]["question"],rule=RULE,cases=rows,summary=summary)
    (out/"Experiment.json").write_text(json.dumps(evidence,indent=2),encoding="utf8")
    if not verify(out,adapter,c):raise ValueError("Differential experiment recheck failed")
    return dict(status="verified",reason=("Review candidate: " if summary["decision"]=="accept for review" else "Verified experiment: "+summary["decision"]+"; ")+f"{summary['gains']} gains, {summary['losses']} regressions; no deployment",calls=0,tokens=0,summary=summary)
def verify(out,adapter,c):
    try:
        evidence=json.loads((out/"Experiment.json").read_bytes());source=out/"source"
        lead=c["lead"];record=json.loads((source/"research_receipt.json").read_bytes())["record"]
        if c!=dict(candidate(lead),priority=c["priority"]) or not bound(lead,record):return False
        return evidence["version"]==c["method"] and evidence["adapter_sha"]==sha(__file__) and evidence["question"]==METHODS[c["method"]]["question"] and evidence["rule"]==RULE and adapter.verify(source) and manifest_ok(source) and evidence["cases"]==study(adapter,source,c) and evidence["summary"]==decision(evidence["cases"])
    except (OSError,KeyError,ValueError,TypeError):return False

