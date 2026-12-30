"""Foundry. Explicit versions, local deprecation and regression replay at consumption."""
import json,sys,hashlib
from pathlib import Path
from coding import workshop

HERE=Path(__file__).parent
PROOF=HERE.parent/"Laboratory/Small Model Laboratory/Autonomous Study.jsonl"
HELPER=HERE/"batch_payload_v1.py.txt"
KEY="data.batch_payload.v1"
MANIFEST=dict(key=KEY,version=1,requires="CPython 3.11+, restricted Python checker",
    inputs={"lengths":"1–1024 integers from 0 to 256","axes":"1 or 3"},
    outputs={"bytes":"unsigned int"},scope="unsigned 16-bit elements, width 8, immutable known batch",
    proof="bbfe7359878b74caffe9b3e5b6989244e8623698701d87f0f763e93e31aa450a",
    artifact="78c72816b70b0d47428dabcf949f2750f26f7ddbeb646fda702c905d4a596146")

def pins(p):return [Path(__file__),HELPER,PROOF,Path(workshop.__file__),workshop.HERE/"pycheck.py"]

def check(p):
    a,x=p["axes"],p["lengths"]
    if type(a)!=int or a not in (1,3) or not 1<=len(x)<=1024 or any(type(n)!=int or not 0<=n<=256 for n in x):
        raise ValueError("Unsupported shape")

def run(p,ctx):
    check(p)
    if sys.version_info<(3,11) or (ctx["root"]/(KEY+".disabled")).exists():raise ValueError("Deprecated or incompatible")
    for file,key in [(HELPER,"artifact"),(PROOF,"proof")]:
        if hashlib.sha256(file.read_bytes()).hexdigest()!=MANIFEST[key]:raise ValueError("Foundry proof drift")
    row=next(x for x in json.loads(PROOF.read_bytes())["objectives"] if x["family"]=="capacity-transfer")
    if row["state"]!="verified" or row["reward"]<=0:raise ValueError("Unproven")
    tests=[[[0],1],[[7,2],3],[[256],1],[[257],1],[[0],2],[p["lengths"],p["axes"]]]
    results=workshop.child("python",dict(code=HELPER.read_text(),inputs=tests))
    if results[:5]!=[{"value":0},{"value":336},{"value":4096},{"error":"ValueError"},{"error":"ValueError"}]:
        raise ValueError("Foundry regression")
    return dict(bytes=results[5]["value"])

def verify(p,r,ctx):
    check(p)
    return r==run(p,ctx) and r["bytes"]==sorted(p["lengths"])[-1]*p["axes"]*16

def register(s,f):
    s.actions[KEY]=f.Action({"axes":int,"lengths":list},{"bytes":int},pins,run,verify)
