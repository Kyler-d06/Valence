"""Review pure unary Python adapters as data. No eval, exec, imports or target tests."""
import ast, hashlib, json, copy
from importlib.util import resolve_name

SAMPLES=["","  \t"," ßa.3 ","2026-10-02","x@y","103",[],["a","c","b"],{},0,None,
         {"id":"P","name":" Ana ","region":" ca ","city":"NY","data":"1","active":True},
         {"id":0,"region":"","name":"","active":False,"data":None,"city":""},2,-5,17]
def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True).encode()).hexdigest()

def value(n,arg,x,depth=0):
    if depth>10:raise ValueError("Depth")
    def get(node):return value(node,arg,x,depth+1)
    if isinstance(n,ast.Name) and n.id==arg:return x
    if isinstance(n,ast.Constant) and type(n.value) in (str,int,bool,type(None)):return n.value
    if isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.USub) and type(get(n.operand))==int:return -get(n.operand)
    if isinstance(n,ast.BinOp) and isinstance(n.op,(ast.Add,ast.Sub,ast.Mult)):
        a,b=get(n.left),get(n.right)
        numeric=lambda obj:type(obj) in (int,bool)
        bounded=lambda obj:numeric(obj) and abs(obj)<=10**9
        if numeric(a) and numeric(b):
            if not bounded(a) or not bounded(b):raise ValueError("Integer witness bound")
            out=a+b if isinstance(n.op,ast.Add) else a-b if isinstance(n.op,ast.Sub) else a*b
            if not bounded(out):raise ValueError("Integer result bound")
            return out
        if isinstance(n.op,ast.Add) and type(a)==type(b) and type(a) in (str,list):
            if len(a)+len(b)>1024:raise ValueError("Sequence witness bound")
            return a+b
        if isinstance(n.op,ast.Mult):
            if numeric(a) and type(b) in (str,list):a,b=b,a
            if type(a) in (str,list) and numeric(b):
                if len(a)*max(0,b)>1024 or abs(b)>1024:raise ValueError("Sequence witness bound")
                return a*b
        raise TypeError("Unsupported operand types")
    if isinstance(n,ast.Slice):return slice(*(None if v is None else get(v) for v in (n.lower,n.upper,n.step)))
    if isinstance(n,ast.Subscript):return get(n.value)[get(n.slice)]
    if isinstance(n,ast.Call) and not n.keywords and len(n.args)<=2:
        fn=n.func
        if isinstance(fn,ast.Name) and fn.id in ("len","bool","sorted","str") and fn.id!=arg and len(n.args)==1:
            return {"len":len,"bool":bool,"sorted":sorted,"str":str}[fn.id](get(n.args[0]))
        if isinstance(fn,ast.Attribute) and fn.attr in ("get","strip","lower","upper","title","isdigit","split","casefold"):
            obj=get(fn.value)
            if type(obj) not in (dict,str):raise TypeError()
            return getattr(obj,fn.attr)(*[get(a) for a in n.args])
    raise ValueError("Unsupported expression")

def behavior(fn):
    if not isinstance(fn,ast.FunctionDef) or len(fn.body)!=1 or not isinstance(fn.body[0],ast.Return):
        raise ValueError("Expected one pure return")
    a=fn.args
    if (fn.decorator_list or fn.returns or fn.type_params or len(a.args)!=1 or a.args[0].annotation or
        a.kwonlyargs or a.posonlyargs or a.defaults or a.kwarg or a.vararg):raise ValueError("Signature")
    results=[]
    for x in SAMPLES:
        try:results.append(["ok",value(fn.body[0].value,a.args[0].arg,x)])
        except (KeyError,TypeError,IndexError,AttributeError) as exc:results.append(["error",type(exc).__name__])
    if sum(r[0]=="ok" for r in results)<2:raise ValueError("Insufficient successful probes")
    return results

def method(cls,name):
    if (not isinstance(cls,ast.ClassDef) or cls.bases or cls.keywords or cls.decorator_list
        or cls.type_params or len(cls.body)!=1 or cls.name in ("len","bool","sorted","str")):
        raise ValueError("Single plain class required")
    fn=copy.deepcopy(cls.body[0])
    if (not isinstance(fn,ast.FunctionDef) or fn.name!=name or fn.col_offset!=4 or len(fn.args.args)!=2
        or fn.args.args[0].arg!="self" or fn.args.args[0].annotation
        or any(isinstance(x,ast.Name) and x.id in ("self",cls.name) for x in ast.walk(fn))):
        raise ValueError("Plain self-independent method required")
    fn.args.args.pop(0)
    behavior(fn)
    return fn


def commitment(split="development"):
    if split != "development":
        raise ValueError("Separate reviewer custody unavailable")
    from pathlib import Path
    import platform, sys
    return dict(version="forwarding/4", split=split, custody="shared", blind=False,
                verifier=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                inputs=digest(SAMPLES), runtime=dict(python=sys.version, platform=sys.platform,
                architecture=platform.machine(), interpreter=hashlib.sha256(Path(sys._base_executable).read_bytes()).hexdigest()))


def binding(tree, path, origin, upstream):
    """Reconstruct the reference from the literal import and its upstream export."""
    node = tree.body[0]
    if not isinstance(node, (ast.Import, ast.ImportFrom)) or len(node.names) != 1:
        raise ValueError("One binding required")
    name = node.names[0]
    base = origin[:-3].replace("/", ".").removesuffix(".__init__")
    local = name.asname or name.name
    if isinstance(node, ast.Import):
        source = name.name
    else:
        package = path.rpartition("/")[0].replace("/", ".")
        source = resolve_name("." * node.level + (node.module or ""), package)
        if source != base and not base.endswith("." + source):
            source += "." + name.name
        else:
            if upstream.split(".")[0] != name.name:
                raise ValueError("Broken re-export in " + path)
            upstream = upstream.partition(".")[2]
    if source != base and not base.endswith("." + source):
        raise ValueError("Provider mismatch in " + path)
    return ".".join(x for x in (local, upstream) if x)


def check_bytes(plan, path, data, changed, tree):
    # The AST check alone cannot detect dropped comments or changed line endings.
    old, new = plan["old"].encode(), plan["new"].encode()
    lines = data.splitlines(keepends=True)
    if path == plan["target"]:
        if plan["op"] == "rename":
            i = (tree.body[0].body[0] if plan["owner"] else tree.body[0]).lineno - 1
            lines[i] = lines[i].replace(old, new, 1)
        left, right = (new, old) if plan["op"] == "alias" else (old, new)
        nl = b"\r\n" if b"\r\n" in data else b"\n"
        lines.append(nl + (b"    " if plan["owner"] else b"") + left + b" = " + right + nl)
    elif path in plan["edits"]:
        first = tree.body[0]
        if plan["bindings"][path]["style"] == "symbol":
            alias = first.names[0]
            i, offset = alias.lineno - 1, alias.col_offset
            value = new if alias.asname else new + b" as " + old
            lines[i] = lines[i][:offset] + value + lines[i][offset+len(old):]
        else:
            for fn in reversed(tree.body[1:]):
                node = (fn.value if isinstance(fn,ast.Assign) else fn.body[0].value).func
                i, end = node.end_lineno - 1, node.end_col_offset
                lines[i] = lines[i][:end-len(old)] + new + lines[i][end:]
    if b"".join(lines) != changed:
        raise ValueError("Out-of-scope byte change in " + path)


def caller_name(node):
    if isinstance(node,ast.FunctionDef):return node.name
    if isinstance(node,ast.Assign) and len(node.targets)==1 and isinstance(node.targets[0],ast.Name):
        return node.targets[0].id
    raise ValueError("Unsupported forwarding consumer")


def literal_witness(f,g,prev,current,provider):
    name=caller_name(f)
    if not isinstance(g,ast.Assign) or caller_name(g)!=name or not isinstance(f.value,ast.Call):
        raise ValueError("Literal consumer shape drift")
    call=f.value
    operands=call.args+[k.value for k in call.keywords]
    parameter=provider.args.args[0].arg
    if (len(operands)!=1 or len(call.keywords)>1
        or (call.keywords and call.keywords[0].arg!=parameter)
        or not isinstance(operands[0],ast.Constant)
        or type(operands[0].value) not in (int,bool,str,type(None))):
        raise ValueError("Literal consumer requires one bounded literal")
    x=operands[0].value
    if (type(x)==int and abs(x)>10**9) or (type(x)==str and len(x)>1024):
        raise ValueError("Literal consumer bound")
    for node,ref in ((f,prev),(g,current)):
        if name==ref.split(".")[0].removesuffix("()"):raise ValueError("Shadowed literal caller")
        expected=copy.deepcopy(f)
        expected.value.func=ast.parse(ref,mode="eval").body
        if ast.dump(node)!=ast.dump(expected):raise ValueError("Literal consumer changed outside binding")
    try:
        observed=value(provider.body[0].value,parameter,x)
    except (KeyError,TypeError,IndexError,AttributeError,ValueError) as exc:
        raise ValueError("Literal import-time call must succeed") from exc
    # Provider body equality was established above; preserve actual literal and its value.
    return [name,current,digest([x,observed])]


def verify(plan, before, after):
    target, old, new = (plan[k] for k in ("target","old","new"))
    if plan["version"] != "api/3" or plan["evaluator"] != commitment() or plan["unresolved"]:
        raise ValueError("Unknown review contract or unresolved scope")
    if set(before)!=set(after) or {p for p,v in before.items() if v!=after[p]}!=set(plan["edits"]):
        raise ValueError("Missing caller or extra edit")
    if digest(SAMPLES)!=plan["challenge"]:raise ValueError("Challenge drift")
    expected=plan["edits"]|plan["unchanged"]
    if set(expected)!=set(before) or set(plan["bindings"]) != set(before)-{target}:
        raise ValueError("Missing witnesses")
    for path,data in before.items():
        if hashlib.sha256(data).hexdigest()!=expected[path]:raise ValueError("Stale baseline")
        try:
            compile(data,path,"exec",dont_inherit=True)
            compile(after[path],path,"exec",dont_inherit=True)
        except (SyntaxError, UnicodeError) as exc:
            raise ValueError("Invalid module " + path) from exc
    src={p:ast.parse(v.decode()) for p,v in before.items()}
    dst={p:ast.parse(v.decode()) for p,v in after.items()}
    original, updated = src[target].body, dst[target].body
    owner=plan["owner"]
    if owner:
        if (len(original)!=1 or len(updated)!=1 or not isinstance(updated[0],ast.ClassDef)
            or original[0].name!=owner or len(updated[0].body)!=2):
            raise ValueError("Class shape")
        cls=copy.deepcopy(updated[0])
        alias=cls.body.pop()
        original=[method(original[0],old)]
        updated=[method(cls,new),alias]
    if (len(original)!=1 or len(updated)!=2 or not isinstance(original[0],ast.FunctionDef)
        or not isinstance(updated[0],ast.FunctionDef) or original[0].name!=old):
        raise ValueError("Provider shape")
    left,right=(new,old) if plan["op"]=="alias" else (old,new)
    if updated[0].name!=right or ast.dump(updated[1])!=ast.dump(ast.parse(f"{left} = {right}").body[0]):
        raise ValueError("Missing compatibility alias")
    reference=behavior(original[0])
    observed=behavior(updated[0])
    for i,(a,b) in enumerate(zip(reference,observed)):
        if a!=b:raise ValueError(f"Input {SAMPLES[i]!r} expected {a!r}, saw {b!r}")
    updated[0].name=old
    if ast.dump(original[0])!=ast.dump(updated[0]):raise ValueError("Body or signature drift")
    check_bytes(plan,target,before[target],after[target],src[target])
    witnesses=[]
    literal_results=[]
    exports = {target:(owner or old,owner or new)}
    pending = set(before)-{target}
    while pending:
        ready = [p for p in pending if plan["bindings"][p]["origin"] in exports]
        if not ready:raise ValueError("Cyclic or missing export")
        for path in sorted(ready):
            origin=plan["bindings"][path]["origin"]
            prev=binding(src[path],path,origin,exports[origin][0])
            current=binding(dst[path],path,origin,exports[origin][1])
            if owner:
                prev+="()."+old
                current+="()."+new
            exports[path]=(prev,current)
            pending.remove(path)
            fs,gs=src[path].body[1:],dst[path].body[1:]
            if len(fs)!=len(gs) or len({caller_name(fn) for fn in fs})!=len(fs):
                raise ValueError("Missing or duplicate caller")
            for f,g in zip(fs,gs):
                if isinstance(f,ast.Assign):
                    if owner:raise ValueError("Literal method calls require separate review")
                    name,ref,proof=literal_witness(f,g,prev,current,original[0])
                    witnesses.append([path,name,ref,1])
                    literal_results.append([path,name,proof])
                    continue
                if not isinstance(f,ast.FunctionDef) or not isinstance(g,ast.FunctionDef):
                    raise ValueError("Consumer shape drift")
                arg=f.args.args[0].arg
                parameter=original[0].args.args[0].arg
                call=f.body[0].value if isinstance(f.body[0],ast.Return) else None
                actual=f"{parameter}={arg}" if isinstance(call,ast.Call) and call.keywords else arg
                for node,ref in ((f,prev),(g,current)):
                    if ref.split(".")[0].removesuffix("()") in (arg,f.name):raise ValueError("Shadowed caller")
                    expected=ast.parse(f"def {f.name}({arg}): return {ref}({actual})").body[0]
                    if ast.dump(node)!=ast.dump(expected):raise ValueError(f"Caller mismatch {path}:{f.name} expected {ref}")
                witnesses.append([path,f.name,current,len(reference)])
            check_bytes(plan,path,before[path],after[path],src[path])
    if not witnesses:raise ValueError("No consumer")
    return dict(challenge=plan["challenge"],cases=len(reference),results=digest(observed),
        callers=sorted(witnesses),literal_results=sorted(literal_results),compatibility=[old,new],remaining_provider_uses=0,
        preserved_bindings=sorted(p for p,(_,cur) in exports.items() if cur.split(".")[-1]==old),
        unchanged=sorted(plan["unchanged"]),unresolved=[],independently_accepted=False,
        scope="Scoped forwarding references only. Preserves local and re-exported names. No ecosystem completeness claim.")


def review(plan,before,after):
    result=verify(plan,before,after)
    provider=plan["target"]
    mutants={"missing alias":after[provider].rsplit(b"\n",2)[0], "extra bytes":after[provider]+b"# unapproved\n"}
    for name,blob in mutants.items():
        try:verify(plan,before,after|{provider:blob})
        except ValueError:continue
        raise ValueError("Surviving mutation: "+name)
    return dict(result,mutations_rejected=list(mutants),verdict="proposed",custody="shared")
