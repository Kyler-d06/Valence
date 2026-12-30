"""Reviewed source-only registry. No external or archived evidence is distributed."""
from dataclasses import dataclass
from pathlib import Path
import hashlib,json
import exact_reasoning as x
import budget_planner as budget
HERE=Path(__file__).resolve().parent
BASE=HERE.parent
REGISTRY={}

def digest(o):return hashlib.sha256(json.dumps(o,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def read(p):return json.loads(p.read_bytes())


def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()


def inside(p,root):
    q=p.resolve()
    if not q.is_relative_to(root.resolve()):raise ValueError("Evidence path outside registered scope")
    return q


def keys(p,expected):
    if type(p)!=dict or set(p)!=set(expected):raise ValueError("Unexpected capability input")


def none(p):keys(p,[])


def matrix_check(p):
    keys(p,["initial","matrices"]);x.trace(p["initial"],p["matrices"])


def trace(p):return {"states":x.trace(p["initial"],p["matrices"])}


def trace_verify(p,r):return type(r)==dict and set(r)=={"states"} and x.verify_trace(p["initial"],p["matrices"],r["states"])


def budget_check(p):keys(p,["tasks","budget"]);budget.validate(p["tasks"],p["budget"])


def budget_run(p):return budget.optimize(p["tasks"],p["budget"])


def budget_verify(p,r):return budget.verify(p["tasks"],p["budget"],r)


@dataclass(frozen=True)
class Capability:
    key:str; sector:str; title:str; validate:object; inputs:object; execute:object; verify:object
    mode:str="deterministic"
    verifier_version:int=1
    def pins(self,params):
        self.validate(params)
        files=[HERE/"registry.py",HERE/"exact_reasoning.py",HERE/"budget_planner.py",*self.inputs(params)]
        return {str(p.resolve()):sha(p) for p in files}


def register(c):
    if c.key in REGISTRY:raise ValueError("Duplicate capability")
    REGISTRY[c.key]=c


def make_receipt(c,params,goal,task,attempt,expected_pins):
    if c.pins(params)!=expected_pins:raise ValueError("Capability sources changed before work")
    result=c.execute(params)
    if c.pins(params)!=expected_pins or c.verify(params,result) is not True:raise ValueError("Independent verification failed")
    return {"version":1,"capability":c.key,"sector":c.sector,"goal_id":goal,"task_id":task,"attempt_id":attempt,"input_hash":digest(params),"source_pins":expected_pins,"result":result,"result_hash":digest(result),"verifier_version":c.verifier_version,"mode":c.mode,"status":"verified_review_only","model_calls":0,"tokens":0,"promoted":False}


def verify_receipt(c,params,receipt,goal,task,attempt,expected_pins):
    try:
        return receipt["version"]==1 and receipt["status"]=="verified_review_only" and receipt["promoted"] is False and receipt["capability"]==c.key and receipt["sector"]==c.sector and receipt["attempt_id"]==attempt and receipt["task_id"]==task and receipt["goal_id"]==goal and receipt["input_hash"]==digest(params) and receipt["result_hash"]==digest(receipt["result"]) and receipt["source_pins"]==expected_pins==c.pins(params) and receipt["verifier_version"]==c.verifier_version and receipt["mode"]==c.mode and receipt["model_calls"]==receipt["tokens"]==0 and c.verify(params,receipt["result"]) is True
    except (ValueError,OSError,KeyError,TypeError,AttributeError):return False


register(Capability("reasoning.trace","Reasoning","Verify every matrix state transition",matrix_check,lambda p:[],trace,trace_verify))
register(Capability("experimenter.allocate","Experimenter","Find the best bounded workload allocation",budget_check,lambda p:[],budget_run,budget_verify,verifier_version=2))
