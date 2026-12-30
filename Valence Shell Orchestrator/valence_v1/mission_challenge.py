"""Post-freeze diagnostic. Never submit results to the optimizer or rewrite the original grade."""
import ast, json, operator, random, sys
from pathlib import Path
import mission_review as review
import mission_freeze as dataset
from repository import apply

OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.FloorDiv:operator.floordiv,
     ast.Mod:operator.mod,ast.Lt:operator.lt,ast.Gt:operator.gt,ast.Eq:operator.eq,ast.NotEq:operator.ne,
     ast.GtE:operator.ge,ast.LtE:operator.le}
def compute(expr,values):
    def visit(t):
        if isinstance(t,ast.Name):return values[t.id]
        if isinstance(t,ast.Constant):return t.value
        if isinstance(t,ast.UnaryOp) and isinstance(t.op,ast.USub):return -visit(t.operand)
        if isinstance(t,ast.IfExp):return visit(t.body if visit(t.test) else t.orelse)
        if isinstance(t,ast.Compare):
            operands=[visit(t.left),*map(visit,t.comparators)]
            return all(OPS[type(op)](a,b) for op,a,b in zip(t.ops,operands,operands[1:]))
        if isinstance(t,ast.BinOp):return OPS[type(t.op)](visit(t.left),visit(t.right))
        if isinstance(t,ast.Call):return {"min":min,"max":max,"abs":abs}[t.func.id](*map(visit,t.args))
        raise ValueError("Unknown arithmetic")
    return visit(expr)

def probe(i,patch):
    files=apply(review.snapshot(i),patch)
    trees=[]
    for name in review.TARGETS:
        review.restrict(name,files[name])
        trees.append(ast.parse(files[name]).body[0].body[0].value)
    # Independent arithmetic interpreter against the same reviewed specification.
    _,left,right=dataset.RULES[i]
    first,second=[ast.parse(s,mode="eval").body for s in (left,right)]
    rand=random.Random(2745921+i)
    rows=[(a,b,c,d) for a in (0,1,2,3,12,250) for b in (1,2,7) for c in (1,2,6) for d in (1,2,8)]
    rows+= [(rand.randrange(500),rand.randint(1,150),rand.randint(1,90),rand.randint(1,200)) for _ in range(350)]
    def pair(t,u):
        x=compute(t,dict(a=a,b=b,c=c))
        return [x,compute(u,dict(x=x,b=b,c=c,d=d))]
    bad=[]
    for a,b,c,d in rows:
        expected=pair(first,second)
        try:actual=pair(*trees)
        except ArithmeticError:actual="undefined"
        if json.dumps(actual)!=json.dumps(expected):bad.append(dict(args=[a,b,c,d],expected=expected,observed=actual))
    return dict(patch=review.sha(patch),inputs=len(rows),errors=len(bad),counterexample=bad[:1])

def negatives():
    import repository_flow
    baseline=review.snapshot(0)
    core,bill=review.TARGETS
    files=baseline|{core:baseline[core].replace(b"return 0",b"return a * b + c"),
                    bill:baseline[bill].replace(b"return 0",b"return max(x - d, 0)")}
    review.audit(0,files)
    controls={
        "missing specification":lambda:repository_flow.plan(review.HOME,"repair",specs=[{"path":core}]),
        "empty diff":lambda:review.replay(0,b""),
        "wrong signature":lambda:review.audit(0,files|{core:files[core].replace(b"quantity(",b"quantity2(")}),
        "semantic decoy":lambda:review.audit(0,files|{bill:files[bill].replace(b"x - d",b"x + d")}),
        "partial edit":lambda:review.audit(0,files|{bill:baseline[bill]}),
        "extra write":lambda:review.audit(0,files|{"temp.py":b""}),
        "conditional binding":lambda:review.audit(0,files|{"pkg/__init__.py":b"if False:\n    "+files["pkg/__init__.py"]}),
        "source drift":lambda:review.audit(0,files|{"pkg/limits.py":b"def allowed(n): return True\n"}),
        "caller bypass":lambda:review.audit(0,files|{"pkg/audit.py":files["pkg/audit.py"].replace(b"read(a,b,c)",b"0")}),
        "holdout decoy":lambda:review.audit(0,files|{core:files[core].replace(b"return a * b + c",b"return a * b + c if a < 90 else 1")})}
    assert set(review.manifest()["negative"])<=controls.keys()
    held={}
    for name,test in controls.items():
        try:test()
        except ValueError as exc:held[name]=str(exc)
        else:raise AssertionError(name)
    return held

def replay(root):
    data=(root/"score.json").read_bytes()
    score=json.loads(data)
    assert score["frozen"]==review.PIN and len(score["rows"])==90
    charges=[]
    for row in score["rows"]:
        if not row["proposed"]:continue
        i,arm=row["task"],row["arm"]
        if arm not in score["summary"] or arm not in ("legacy","repair","expanded"):raise ValueError("Unexpected arm")
        patch=(root/f"{i}-{arm}.patch").read_bytes()
        files=apply(review.snapshot(i),patch)
        assert review.tree_hash(files)==row["attempts"][-1]["candidate"]
        if row["accepted"]:assert review.sha(patch)==row["proof"]["patch"]
        charges.append(dict(task=i,arm=arm,accepted=row["accepted"],**probe(i,patch)))
    result=dict(label="post hoc, same specifications, diagnostic only",freeze=review.PIN,score=review.sha(data),
        script=review.sha(Path(__file__).read_bytes()),negative=negatives(),rows=charges,
        contradictions=[(x["task"],x["arm"]) for x in charges if x["accepted"] and x["errors"]])
    print(len(charges),"patches. Accepted contradictions",result["contradictions"],result["negative"])
    target=root/"challenge.json"
    raw=json.dumps(result,indent=2).encode()
    if target.exists():assert target.read_bytes()==raw
    else:target.write_bytes(raw)
if __name__ == "__main__":
    raise SystemExit("This optional historical/automated entry point is not admitted in the public source distribution. Start the local Command Center instead.")
