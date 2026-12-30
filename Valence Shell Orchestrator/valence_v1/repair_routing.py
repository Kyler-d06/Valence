"""Evidence-only routing for explicitly scoped bounded integer repairs.

No LLM dispatch, model admission change, or promotion. The registered CPU
repository verifier still governs every proposed patch.
"""
from pathlib import Path
import hashlib,json

EVIDENCE=Path(__file__).with_name("repair-routing-evidence.json")
SHA="d38b4664702e320ebbce231675c6fe49aead78adf3eb0ea6b4a99bcea1df70ca"
SCOPES=("algorithm","billing","capacity","inventory","schedule","telemetry")
ARMS=("n2-first","n2-quick","27b-first","27b-quick")

def advise(scope):
    if type(scope)!=str or scope not in SCOPES:raise ValueError("Unknown repair routing scope")
    raw=EVIDENCE.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=SHA:raise ValueError("Routing evidence changed")
    data=json.loads(raw)
    group=data["groups"][scope]
    scores=group["scores"]
    if set(scores)!=set(ARMS):raise ValueError("Routing arms changed")
    candidate=min(scores,key=lambda k:(-scores[k]["calibration"]["verified"],scores[k]["calibration"]["seconds"],k))
    if candidate!=group["candidate"]:raise ValueError("Routing selection changed")
    validation=scores[candidate]["holdout"]
    # Existing capacity.choose remains the only live model admission policy.
    # These two held-out examples are not enough to establish a live route.
    return dict(scope=scope,task_family=data["task_family"],candidate=candidate,
        experiment="shadow_only",execution="CPU",promoted=False,model_calls=0,
        retry_policy="retry only when public examples reject the first answer",
        validation=validation,minimum_validation=10,minimum_rate=0.9,
        reason="Insufficient independent validation; no live dispatch",evidence_sha=SHA)

def execute(p,ctx):
    ctx["guard"]()
    return advise(p["scope"])

def verify(p,result,ctx):
    return result==advise(p["scope"])

def register(s,f):
    outputs=dict(scope=str,task_family=str,candidate=str,experiment=str,execution=str,promoted=bool,
        model_calls=int,retry_policy=str,validation=dict,minimum_validation=int,minimum_rate=float,reason=str,evidence_sha=str)
    s.actions["coding.routing_shadow.v1"]=f.Action({"scope":str},outputs,
        lambda p:[Path(__file__),EVIDENCE,Path(__file__).with_name("capacity.py")],execute,verify)
