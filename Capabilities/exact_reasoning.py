"""Deterministic exact arithmetic ported from Quantum Lab Round 13; no model/code execution."""
import json,hashlib,math
from fractions import Fraction as Q
from pathlib import Path
BASE=Path(__file__).resolve().parent.parent
LAB=BASE/"Laboratory"/"Quantum"
PORT=LAB/"Declarative Review Portfolio.json"
PACK=LAB/"Frozen Declarative Confirmation.json"
PORT_SHA="59782b5f7930f75877469dc48afbe3b974384a28ab1225b83ab28592bbdd2f96"
PACK_SHA="d41c496156b9410a58942b4cb08c0bd921dbf6bba40c608db8eb2acd57bcac80"
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
OPS={"add":2,"sub":2,"mul":2,"div":2,"mod":2,"min":2,"max":2,"lt":2,"le":2,"eq":2,"if":3,"and":2,"or":2,"not":1,"abs":1,"ceil":1,"floor":1}
def validate_tree(expr,variables):
 n=0
 def check(x,depth=0):
  nonlocal n;n+=1
  if n>96 or depth>16:raise ValueError("tree limit")
  if type(x) is int:
   if abs(x)>100000:raise ValueError("constant limit")
  elif isinstance(x,str):
   if x not in variables:raise ValueError("unknown variable")
  elif isinstance(x,list):
   if not x or not isinstance(x[0],str) or x[0] not in OPS or len(x)!=OPS[x[0]]+1:raise ValueError("unknown operator or arity")
   for a in x[1:]:check(a,depth+1)
  else:raise ValueError("invalid expression")
 check(expr)
def execute(expr,values):
 validate_tree(expr,values)
 def num(v):
  if type(v) is bool:raise ValueError("expected numeric")
  return Q(v)
 def boolean(v):
  if type(v) is not bool:raise ValueError("expected boolean")
  return v
 def visit(x):
  if type(x) is int:return Q(x)
  if isinstance(x,str):return Q(values[x])
  op=x[0]
  if op=="if":return visit(x[2] if boolean(visit(x[1])) else x[3])
  if op=="and":return boolean(visit(x[1])) and boolean(visit(x[2]))
  if op=="or":return boolean(visit(x[1])) or boolean(visit(x[2]))
  if op=="not":return not boolean(visit(x[1]))
  a=num(visit(x[1]))
  if op in ("abs","ceil","floor"):
   z=abs(a) if op=="abs" else Q(math.ceil(a) if op=="ceil" else math.floor(a))
  else:
   b=num(visit(x[2]))
   if op=="add":z=a+b
   elif op=="sub":z=a-b
   elif op=="mul":z=a*b
   elif op=="div":z=a/b
   elif op=="mod":
    if a.denominator!=1 or b.denominator!=1 or b<=0:raise ValueError("mod requires integers, positive divisor")
    z=a%b
   elif op=="min":z=min(a,b)
   elif op=="max":z=max(a,b)
   elif op=="lt":return a<b
   elif op=="le":return a<=b
   elif op=="eq":return a==b
   else:raise ValueError("unimplemented")
  if z.numerator.bit_length()>128 or z.denominator.bit_length()>128:raise ValueError("numeric bit bound")
  return z
 result=visit(expr)
 if type(result) is bool:raise ValueError("expected numeric result")
 return str(result)

ARITY={"shipping":5,"restock":5,"tiered":4,"bayes":6,"weighted":4,"clock":3,"reward":5,"batches":4,"balance":3,"plans":6,"same_color":2,"eligibility":5}
def input_values(name,values):
    if name not in ARITY or type(values) is not dict or set(values)!=set("abcdef"[:ARITY[name]]) or any(type(v) is not int or abs(v)>100000 for v in values.values()):raise ValueError("Unregistered operation or invalid bounded integer input")
    a=[values[v] for v in "abcdef"[:ARITY[name]]]
    nonnegative=range(len(a))
    if name=="weighted":nonnegative=(1,3)
    if name=="balance":nonnegative=(1,2)
    if any(a[i]<0 for i in nonnegative):raise ValueError("Input outside supported domain")
    if name=="clock" and a[2]==0 or name=="batches" and a[1]==0:raise ValueError("Positive divisor required")
    if name=="reward" and (a[3] not in (0,1) or a[4]>100):raise ValueError("Invalid discount contract")
    if name=="bayes" and (a[0]+a[1]==0 or a[2]+a[3]==0 or a[4]+a[5]==0 or a[0]*a[2]*(a[4]+a[5])+a[1]*a[4]*(a[2]+a[3])==0):raise ValueError("Undefined probability")
    return a
def reference(name,v):
    a=input_values(name,v)
    if name=="shipping":x,y,z,w,e=a;return str(Q(0 if y>=z else x+w*e))
    if name=="restock":x,y,z,w,e=a;return str(Q(min(e,max(0,w-x-y+z))))
    if name=="tiered":x,y,z,w=a;return str(Q(x*z if x<=y else y*z+(x-y)*w))
    if name=="bayes":
        x,y,z,w,e,f=a;pa=Q(x,x+y)*Q(z,z+w);pb=Q(y,x+y)*Q(e,e+f);return str(pa/(pa+pb))
    if name=="weighted":
        x,y,z,w=a;return str(Q(x*y+z*w,y+w) if y+w else Q(0))
    if name=="clock":x,y,z=a;return str(Q((y-x)%z))
    if name=="reward":
        x,y,z,w,e=a;return str(Q(x+y)*(1-Q(e,100)) if w==1 and x+y>=z else Q(x+y))
    if name=="batches":x,y,z,w=a;return str(Q((-(-x//y))*z+x*w))
    if name=="balance":x,y,z=a;return str(Q(x-y-z if y>x else x-y))
    if name=="plans":x,y,z,w,e,f=a;return str(Q(min(y+(x-w)*z if x>w else y,e+x*f)))
    if name=="same_color":
        x,y=a;n=x+y
        return str(Q(math.comb(x,2)+math.comb(y,2),math.comb(n,2)) if n>=2 else Q(0))
    if name=="eligibility":x,y,z,w,e=a;return str(Q(2*e if x>=y and z<=w else 0))
    raise ValueError("Unknown contract")
def portfolio():
    if sha(PORT)!=PORT_SHA or sha(PACK)!=PACK_SHA:raise ValueError("Original reviewed portfolio or frozen confirmation changed")
    data=json.loads(PORT.read_bytes())
    if data.get("status")!="review_only_frozen" or len(data["candidates"])!=12:raise ValueError("Wrong portfolio")
    found={}
    for c in data["candidates"]:
        name=c["id"]
        if name not in ARITY or name in found:raise ValueError("Duplicate or invalid expression")
        receipt=(LAB/c["receipt"]).resolve()
        if not receipt.is_relative_to(LAB.resolve()) or sha(receipt)!=c["receipt_sha"]:raise ValueError("Original candidate receipt changed")
        if json.loads(c["raw_expression"])!=c["expression"]:raise ValueError("Candidate expression mismatch")
        validate_tree(c["expression"],"abcdef"[:ARITY[name]])
        found[name]=c["expression"]
    return found
def calculate(name,values,expressions=None):
    input_values(name,values)
    expressions=portfolio() if expressions is None else expressions
    result=execute(expressions[name],values)
    if result!=reference(name,values):raise ValueError("Independent formula disagrees")
    return result
def confirmation():
    expressions=portfolio();data=json.loads(PACK.read_bytes());results=[]
    for task in data["tasks"]:
        for row in task["tests"]:
            actual=calculate(task["id"],row["values"],expressions)
            if actual!=row["expected"]:raise ValueError("Frozen confirmation disagrees")
            results.append({"contract":task["id"],"inputs":row["values"],"value":actual})
    if len(results)!=288:raise ValueError("Incomplete confirmation")
    return results
def verify_confirmation(results):
    data=json.loads(PACK.read_bytes());expected=[]
    for task in data["tasks"]:
        for row in task["tests"]:
            v=reference(task["id"],row["values"])
            if v!=row["expected"]:return False
            expected.append({"contract":task["id"],"inputs":row["values"],"value":v})
    return len(expected)==288 and expected==results
def trace(initial,matrices):
    if type(initial)!=list or len(initial)!=2 or any(type(x)!=int or abs(x)>100000 for x in initial) or type(matrices)!=list or not 1<=len(matrices)<=16:raise ValueError("Invalid bounded matrix task")
    state=initial[:];history=[]
    for M in matrices:
        if type(M)!=list or len(M)!=2 or any(type(row)!=list or len(row)!=2 or any(type(x)!=int or abs(x)>100000 for x in row) for row in M):raise ValueError("Invalid matrix")
        state=[sum(a*b for a,b in zip(row,state)) for row in M]
        if any(x.bit_length()>128 for x in state):raise ValueError("State overflow")
        history.append(state)
    return history
def verify_trace(initial,matrices,history):
    if len(matrices)!=len(history):return False
    # Independently accumulate matrix products, rather than repeating the vector recurrence.
    P=[[1,0],[0,1]]
    for M,actual in zip(matrices,history):
        P=[[M[i][0]*P[0][j]+M[i][1]*P[1][j] for j in range(2)] for i in range(2)]
        if actual!=[P[0][0]*initial[0]+P[0][1]*initial[1],P[1][0]*initial[0]+P[1][1]*initial[1]]:return False
    return True


PRIOR_PACKS=[LAB/"Frozen Declarative Tasks.json",LAB/"Frozen Declarative Transfer v2.json",PACK]
RANGES={
"shipping":[(0,20),(0,100),(0,100),(0,10),(0,10)],
"restock":[(0,40),(0,20),(0,40),(0,40),(0,30)],
"tiered":[(0,40),(0,30),(0,15),(0,15)],
"bayes":[(1,5),(1,5),(0,9),(0,9),(0,9),(0,9)],
"weighted":[(-10,30),(0,10),(-10,30),(0,10)],
"clock":[(0,23),(0,23),(1,24)],
"reward":[(0,100),(0,100),(0,200),(0,1),(0,50)],
"batches":[(0,80),(1,15),(0,20),(0,10)],
"balance":[(-10,70),(0,80),(0,15)],
"plans":[(0,50),(0,30),(0,9),(0,20),(0,30),(0,9)],
"same_color":[(0,15),(0,15)],
"eligibility":[(0,80),(0,80),(0,30),(0,30),(0,20)]}
def fresh_cases(seed,count):
    import random
    if type(seed)!=int or not 0<=seed<=2**31-1 or type(count)!=int or not 1<=count<=32:raise ValueError("Invalid fresh pack budget")
    rng=random.Random(seed);used={k:set() for k in ARITY}
    for f in PRIOR_PACKS:
        for t in json.loads(f.read_bytes())["tasks"]:
            cases=t["tests"] if "tests" in t else [t["primary"]]+t["transfer"]
            for row in cases:used[t["id"]].add(tuple(row["values"][v] for v in t["variables"]))
    out=[]
    for name,ranges in RANGES.items():
        accepted=0
        for _ in range(10000):
            values=tuple(rng.randint(a,b) for a,b in ranges)
            if values in used[name]:continue
            obj=dict(zip("abcdef",values))
            try:input_values(name,obj)
            except ValueError:continue
            used[name].add(values);out.append({"contract":name,"inputs":obj});accepted+=1
            if accepted==count:break
        if accepted!=count:raise ValueError("Insufficient unique bounded cases")
    return out
def fresh_transfer(seed,count):
    expressions=portfolio()
    return [case|{"value":calculate(case["contract"],case["inputs"],expressions)} for case in fresh_cases(seed,count)]
def verify_fresh(seed,count,results):
    expected=[case|{"value":reference(case["contract"],case["inputs"])} for case in fresh_cases(seed,count)]
    return len(expected)==12*count and results==expected
