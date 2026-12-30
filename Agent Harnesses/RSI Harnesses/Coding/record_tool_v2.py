"""Operator-invoked typed record coding. Output is review-only, never applied."""
import argparse, hashlib,json,pathlib,sqlite3,sys,time,uuid
from coding import record_tools_v2 as rt,record_tools as base,workshop,models
HERE=pathlib.Path(__file__).resolve().parent
VAL=HERE.parents[2]/"Valence Shell Orchestrator"/"valence_v1"
sys.path.insert(0,str(VAL))
import resources
ROOT=VAL/"var/demo"
def sha(data):return hashlib.sha256(data).hexdigest()
def pin():
    return {str(p):sha(p.read_bytes()) for p in [pathlib.Path(__file__),pathlib.Path(rt.__file__),pathlib.Path(base.__file__),pathlib.Path(workshop.__file__),pathlib.Path(workshop.HERE)/"pycheck.py",pathlib.Path(workshop.HERE)/"models.py",pathlib.Path(workshop.HERE)/"contracts.py"]}
def release_gate():
    manifest=HERE/"record-tools-release.json"
    data=json.loads(manifest.read_bytes())
    if data.get("status")!="opt-in-verified" or data.get("passed",0)<8 or data.get("assigned")!=10:
        raise ValueError("Release gate missing")
    for f,h in data["source_hashes"].items():
        if sha(pathlib.Path(f).read_bytes())!=h:raise ValueError("Release source changed: "+pathlib.Path(f).name)
    folder=pathlib.Path(data["canary_folder"]);receipt=folder/"receipt.json"
    if sha(receipt.read_bytes())!=data["receipt_sha"]:raise ValueError("Canary receipt changed")
    r=json.loads(receipt.read_bytes())
    if sha((folder/"frozen.json").read_bytes())!=r["frozen_sha"] or r["blocked"] or len(r["rows"])!=10:raise ValueError("Canary inconsistent")
    accepted=0
    for row in r["rows"]:
        if row["state"]=="verified":
            if row["passed"]!=row["checks"] or sha((folder/"Review Pack"/(row["symbol"]+".py")).read_bytes())!=row["artifact_sha"]:raise ValueError("Canary artifact mismatch")
            accepted+=1
    if accepted!=data["passed"]:raise ValueError("Canary count mismatch")
def guard(loaded=False):
    # Same foreground and worker/GPU boundaries as the tested local lab.
    try:
        with (ROOT/"foreground.lock").open("rb") as f:f.seek(1);label=f.read(128)
    except FileNotFoundError:label=b""
    if label:
        try:
            with resources.reserve(ROOT,"foreground",""):pass
        except resources.Occupied:raise models.ResourceWait("Foreground session active")
    m=resources.readings(ROOT)
    if (m["ram"] or 0)<(2048 if loaded else 7400) or (m["disk"] or 0)<128 or (not loaded and (models.free_vram() or 0)<7000):raise models.ResourceWait("RAM/VRAM/disk guard")
    with sqlite3.connect((ROOT/"queue.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        if db.execute("select count(*) from attempts where state in ('queued','running')").fetchone()[0]:raise models.ResourceWait("Valence jobs pending")
def read(path):
    raw=path.read_bytes()
    if len(raw)>128000:raise ValueError("Contract too large")
    return raw,json.loads(raw)
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("contract",type=pathlib.Path)
    choices=ap.add_mutually_exclusive_group(required=True)
    choices.add_argument("--check",action="store_true")
    choices.add_argument("--run",action="store_true")
    choices.add_argument("--review-plan",type=pathlib.Path)
    args=ap.parse_args()
    release_gate()
    raw,t=read(args.contract);rt.field_types(t)
    if args.check:print("Contract valid; "+str(len(t["public"]+t["hidden"]))+" independent cases.");return
    files=pin();folder=HERE/"var"/("record-tool-"+time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:6]);folder.mkdir(parents=True)
    (folder/"contract.json").write_bytes(raw)
    receipt=dict(state="held",contract_sha=sha(raw),source_hashes=files,promoted=False,model_calls=0,tokens=0)
    def save():
        temp=folder/"receipt.tmp";temp.write_text(json.dumps(receipt,indent=2),encoding="utf8");temp.replace(folder/"receipt.json")
    try:
        if args.review_plan:
            plan_raw,plan=read(args.review_plan);receipt["plan_sha"]=sha(plan_raw)
            candidate=rt.compile_tool(t,plan);status="proposed"
        else:
            with resources.reserve(ROOT,"worker","Typed record coding"),resources.reserve(ROOT,"gpu","Typed record coding"):
                guard();lane=models.Lane()
                try:
                    lane.load("27b");guard(True);r=rt.propose(lane,t);guard(True)
                finally:lane.close()
            receipt.update(model_calls=1,tokens=r["usage"].get("total_tokens",0),prompt_sha=r["prompt_sha"],reply_sha=r["reply_sha"])
            candidate=r["proposal"];status=r["state"]
        release_gate()
        if sha(args.contract.read_bytes())!=receipt["contract_sha"] or pin()!=files:raise ValueError("Input or verifier changed")
        if status not in ("verified","proposed"):raise ValueError("Candidate failed verification")
        item=workshop.locate(candidate,t["symbol"],"python")
        if item["args"]!=["rows"] or item["source"]!=candidate:raise ValueError("Candidate signature changed")
        count=sum(workshop.assess(item,"python",t["symbol"],t["public"]+t["hidden"]))
        receipt.update(passed=count,checks=len(t["public"]+t["hidden"]))
        if count!=receipt["checks"]:raise ValueError("Independent tests failed")
        output=folder/(t["symbol"]+".py");output.write_bytes((candidate+"\n").encode());receipt.update(state="verified_review_only",artifact=output.name,artifact_sha=sha(output.read_bytes()))
    except Exception as e:receipt.update(state="held",reason=f"{type(e).__name__}: {e}")
    save();print(json.dumps(receipt,indent=2));print("Review files:",folder)
    if receipt["state"]!="verified_review_only":raise SystemExit(1)
if __name__ == "__main__":
    raise SystemExit("This optional historical/automated entry point is not admitted in the public source distribution. Start the local Command Center instead.")



