"""Verifier-owned acceptance for the trusted local package cohort, never upstream code."""
from pathlib import Path
import ast,json,hashlib,subprocess,sys,tempfile
import capacity
import repository

HOME=Path(__file__).resolve().parent
PIN="7da8356bd411204178b0c0673cd6a78bc94e6a57dbfe15722c91c4f10f516568"
DIR=HOME/"var/mission-freeze-v1"
TARGETS={"pkg/core.py":("quantity",["a","b","c"]),"pkg/bill.py":("adjust",["x","b","c","d"])}
def sha(b):return hashlib.sha256(b).hexdigest()
def manifest():
    raw=(HOME/"missions-v1.json").read_bytes()
    if sha(raw)!=PIN:raise ValueError("Freeze drift")
    return json.loads(raw)
def source(i,key):
    if type(i)!=int or not 0<=i<30 or key not in {"public","private"}:raise ValueError("Unknown task")
    path=DIR/f"{i}-{key}.json"
    if path.resolve()!=path:raise ValueError("Fixture link")
    data=path.read_bytes()
    if sha(data)!=manifest()["rows"][i][key]:raise ValueError("Fixture drift")
    return json.loads(data)
def snapshot(i):return {k:v.encode() for k,v in source(i,"public")["files"].items()}
def tree_hash(files):return sha(json.dumps({k:sha(v) for k,v in files.items()},sort_keys=True).encode())

def restrict(name,data):
    if len(data)>2048:raise ValueError("Size")
    t=ast.parse(data.decode("ascii"))
    func,args=TARGETS[name]
    if len(t.body)!=1 or not isinstance(t.body[0],ast.FunctionDef):raise ValueError("One function required")
    f=t.body[0]
    if (func!=f.name or f.decorator_list or f.returns or f.type_params or len(f.body)!=1 or
        not isinstance(f.body[0],ast.Return) or [x.arg for x in f.args.args]!=args or f.args.posonlyargs or
        f.args.defaults or f.args.kwonlyargs or f.args.vararg or f.args.kwarg or any(x.annotation for x in f.args.args)):
        raise ValueError("API drift")
    expr=f.body[0].value
    if expr is None or len(list(ast.walk(expr)))>42:raise ValueError("Expression budget")
    for n in ast.walk(expr):
        if type(n) not in (ast.BinOp,ast.Add,ast.Sub,ast.Mult,ast.FloorDiv,ast.Mod,ast.UnaryOp,ast.USub,
            ast.Call,ast.Name,ast.Load,ast.Constant,ast.Compare,ast.IfExp,ast.Gt,ast.GtE,ast.Lt,ast.LtE,ast.Eq,ast.NotEq):
            raise ValueError("Expression profile")
        if isinstance(n,ast.Constant) and (type(n.value)!=int or abs(n.value)>1000):raise ValueError("Integer bounds")
        if isinstance(n,ast.Name) and n.id not in args+["min","max","abs"]:raise ValueError("Unknown name")
        if isinstance(n,ast.Call) and (not isinstance(n.func,ast.Name) or n.func.id not in ("min","max","abs") or n.keywords):
            raise ValueError("Call profile")
    if (ast.unparse(t)+"\n").encode()!=data:raise ValueError("Noncanonical candidate")
    return ast.dump(expr)

SCRIPT="""import json,sys
sys.path.insert(0,sys.argv[1])
from pkg.service import run
from pkg.audit import report
from pkg.limits import allowed
rows=json.load(sys.stdin)
print(json.dumps([[run(*a),report(*a),allowed(a[0]),allowed(-1)] for a in rows],allow_nan=False))
"""
def audit(i,files,private=True):
    original=snapshot(i)
    if set(original)!=set(files) or {k for k in files if files[k]!=original[k]}!=set(TARGETS):
        raise ValueError("No-op, partial repair or additional file")
    for name in TARGETS:
        if restrict(name,files[name])==ast.dump(ast.Constant(0)):raise ValueError("No-op")
    tests=source(i,"public")["examples"]+(source(i,"private") if private else [])
    with tempfile.TemporaryDirectory(prefix="behavior-") as tmp:
        root=Path(tmp)
        for name,data in files.items():
            target=root/name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(data)
        r=subprocess.run([sys.executable,"-I","-S","-B","-c",SCRIPT,tmp],cwd=tmp,timeout=6,
            input=json.dumps([x for x,_ in tests]).encode(),capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        actual={p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob("*") if p.is_file()}
        if actual!=files or any(p.is_symlink() for p in root.rglob("*")):raise ValueError("Unexpected filesystem delta")
        if r.returncode:raise ValueError("Runtime exception")
        expected=[[pair[1],pair,True,False] for _,pair in tests]
        if json.dumps(json.loads(r.stdout))!=json.dumps(expected):raise ValueError("Behavior mismatch")
        return dict(rows=len(tests),apis=3,source=tree_hash(original),candidate=tree_hash(actual),observed_deltas=0,
            environment=sys.version.split()[0],output=sha(r.stdout),cohort=PIN)

def replay(i,patch):
    if not patch or len(patch)>12000:raise ValueError("Missing or oversize change")
    before=snapshot(i)
    after=repository.apply(before,patch)
    return audit(i,after)|dict(patch=sha(patch))
