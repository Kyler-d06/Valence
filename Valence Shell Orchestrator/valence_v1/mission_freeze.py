"""Reviewer-owned synthetic package corpus. No real upstream code. Keep private rows out of candidate requests."""
import hashlib,json,random
from pathlib import Path
HOME=Path(__file__).resolve().parent
PACK=HOME/"var/mission-freeze-v1"
# Each job repairs a producer and a consumer of its result. The service and audit caller
# traverse a relative alias and a re-export, respectively. All units are integers.
RULES=[
("print batch","a*b+c","max(x-d,0)"),
("warehouse reorder","max(a-b,0)","x+c*d"),
("event tickets","min(a,b)*c","max(0,x-d)"),
("mileage","abs(a-b)","x*c+d"),
("carton count","(a+b-1)//b","x*c+d"),
("monthly quota","max(0,a-b-c)","min(x,d)"),
("storage blocks","a//b","x*c+d"),
("reusable offcuts","a%b","min(x,c)+d"),
("reserve inventory","a+b-c","max(x,d)"),
("dispatch hours","max(a,b)+c","x*d"),
("fulfillment","min(a,b,c)","x*d"),
("return credit","a*b-c","max(0,x-d)"),
("frame perimeter","2*(a+b)","x*c+d"),
("panel area","a*b","max(x-c,0)*d"),
("component yield","a*b//c","x-d"),
("crew cost","max(a,b)*c","x+d"),
("package headroom","a-b*c","max(x,0)+d"),
("data window","min(a+b,c)","x%d"),
("reading drift","abs(a-b)+c","min(x,d)"),
("service levels","a if b>=c else 0","x+d"),
("round up minutes","(a+c-1)//c","max(x,b)*d"),
("sample overflow","max(0,a*b-c)","x//d"),
("shortfall","max(a,b)-c","abs(x-d)"),
("priority charge","a*b if c>1 else a","x+d"),
("buffer payload","min(a,b)*c","x+d*2"),
("learning sessions","a//b+c","min(x,d)"),
("shipments","max(a-b,c)","x*d"),
("meter variance","abs(a-b)*c","x//d"),
("packing budget","a+b*c","min(x,d)"),
("order balance","a*b+c","x-d")]
def digest(b):return hashlib.sha256(b).hexdigest()
def encode(v):return json.dumps(v,sort_keys=True,separators=(",",":")).encode()
def stage(i):
    title,_,_=RULES[i]
    return {"pkg/__init__.py":"from .core import quantity as units\n",
            "pkg/core.py":"def quantity(a, b, c):\n    return 0\n",
            "pkg/bill.py":"def adjust(x, b, c, d):\n    return 0\n",
            "pkg/service.py":"from . import units\nfrom .bill import adjust as settle\ndef run(a,b,c,d):\n    return settle(units(a,b,c),b,c,d)\n",
            "pkg/audit.py":"from .core import quantity as read\nfrom .bill import adjust\ndef report(a,b,c,d):\n    n=read(a,b,c)\n    return [n,adjust(n,b,c,d)]\n",
            "pkg/limits.py":"def allowed(n):\n    return n >= 0\n"}
def samples(i):
    # These are trusted literal expressions in this reviewer file only. No data-derived code.
    name,left,right=RULES[i]
    env=dict(__builtins__={},min=min,max=max,abs=abs)
    first=eval("lambda a,b,c:"+left,env)
    second=eval("lambda x,b,c,d:"+right,env)
    rng=random.Random(829173+413*i)
    seen=set()
    for row in [(0,1,1,1),(1,3,2,5),(9,3,7,4),(5,6,1,13),(10,11,6,2),(20,2,12,21),(2,2,2,2),
                (3,8,4,1),(24,3,5,6),(7,1,3,12),(57,4,8,18),(0,10,7,3),
                (100,1,1,100),(0,5,1,19),(13,13,13,13)]+[
                (rng.randint(0,150),rng.randint(1,64),rng.randint(1,29),rng.randint(1,180)) for _ in range(40)]:
        a,b,c,d=row
        if row in seen:continue
        seen.add(row)
        x=first(a,b,c)
        yield [list(row),[x,second(x,b,c,d)]]

def freeze():
    PACK.mkdir(parents=True,exist_ok=True)
    rows=[]
    for i in range(len(RULES)):
        cases=list(samples(i))
        public=dict(goal=RULES[i][0],files=stage(i),examples=cases[:12])
        for key,obj in [("public",public),("private",cases[12:])]:
            path=PACK/f"{i}-{key}.json"
            if path.exists() and path.read_bytes()!=encode(obj):raise ValueError("Prior freeze differs")
            if not path.exists():path.write_bytes(encode(obj))
        rows.append(dict(id=i,goal=RULES[i][0],public=digest(encode(public)),private=digest(encode(cases[12:]))))
    manifest=dict(version=1,kind="controlled Python package fixtures",rows=rows,
        criteria="Both functions, both callers and unchanged limit API must pass every example and withheld row. No other edit. No-op fails.",
        ceilings=dict(seconds=30,calls=0,tokens=0,attempts=2),
        negative=["missing specification","empty diff","wrong signature","semantic decoy","partial edit","extra write","conditional binding","source drift"],
        splits=dict(development=[],test=list(range(30))),conversation=[
        ["give me the options again","menu"],["use option two","context"],["actually use the second one","context"],
        ["just the print batch project","clarify"],["No don't start the study","hold"],
        ["Map the project and show the test impact","map"],["research cycle and publish the code","hold"],
        ["Can you fix the print batch project?","clarify"],["fix print batch and show me the verified change","change"],
        ["same thing for order balance","context"],["forget that and delete the files","hold"],
        ["inspect the repo but leave the code alone","map"]])
    return manifest
if __name__ == "__main__":
    raise SystemExit("This optional historical/automated entry point is not admitted in the public source distribution. Start the local Command Center instead.")
