"""Typed, opt-in record coding adapter. No dispatch or live deployment authority."""
import ast,json,subprocess
NUM=(int,float)
def expression(text,fields,kind=None):
    if type(text)!=str or len(text)>220:raise ValueError("Expression too long or non-string")
    def visit(n,depth=0):
        if depth>8:raise ValueError("Expression too deep")
        def v(x):return visit(x,depth+1)
        if isinstance(n,ast.Name) and n.id in fields:
            i,k=fields[n.id];return f"r[{i}]",k
        if isinstance(n,ast.Constant) and type(n.value) in (str,bool,int,float):
            if type(n.value)==str and len(n.value)>60:raise ValueError("Literal too long")
            if type(n.value) in NUM and abs(n.value)>1000000000:raise ValueError("Number out of range")
            return repr(n.value),type(n.value)
        if isinstance(n,(ast.List,ast.Tuple)) and 0<len(n.elts)<=16 and all(isinstance(x,ast.Constant) and type(x.value)==str for x in n.elts):
            return repr(tuple(x.value for x in n.elts)),tuple
        if isinstance(n,ast.UnaryOp):
            a,k=v(n.operand)
            if type(n.op)==ast.Not and k==bool:return f"(not {a})",bool
            if type(n.op)==ast.USub and k in NUM:return f"(-{a})",k
        if isinstance(n,ast.BinOp):
            a,k=v(n.left);b,j=v(n.right)
            if k in NUM and j in NUM:
                if type(n.op)==ast.Div:return f"(({a}/{b}) if {b} != 0 else 0)",float
                if type(n.op) in (ast.Sub,ast.Add):return f"({a}{'-' if type(n.op)==ast.Sub else '+'}{b})",float if float in (k,j) else int
        if isinstance(n,ast.BoolOp) and type(n.op) in (ast.And,ast.Or):
            xs=[v(x) for x in n.values]
            if all(k==bool for a,k in xs):return "(" + (" and " if type(n.op)==ast.And else " or ").join(a for a,k in xs)+")",bool
        if isinstance(n,ast.Compare) and len(n.ops)==len(n.comparators)==1:
            a,k=v(n.left);b,j=v(n.comparators[0]);op=type(n.ops[0]);ops={ast.Eq:"==",ast.NotEq:"!=",ast.Lt:"<",ast.LtE:"<=",ast.Gt:">",ast.GtE:">=",ast.In:"in",ast.NotIn:"not in"}
            if op in ops and ((op in (ast.In,ast.NotIn) and k==str and j==tuple) or (op not in (ast.In,ast.NotIn) and ((k==j and k in (str,bool,int,float)) or(k in NUM and j in NUM)))):
                return f"({a} {ops[op]} {b})",bool
        raise ValueError("Unsupported expression")
    a,k=visit(ast.parse(text,mode="eval").body)
    if kind is not None and k not in kind:raise ValueError("Wrong expression type")
    return a

def compile_plan(t,mode,plan):
    fields=field_types(t);name=t["symbol"]
    if not name.isidentifier():raise ValueError("Invalid symbol")
    if mode=="rank":
        if set(plan)!={"where","sort","output"} or type(plan["sort"])!=list or not 1<=len(plan["sort"])<=4 or plan["output"] not in fields:raise ValueError("Invalid ranking plan")
        where=expression(plan["where"],fields,(bool,));key=[expression(x,fields,(str,int,float)) for x in plan["sort"]];idx=fields[plan["output"]][0]
        # Stable sorting: original input position breaks remaining ties; no lambda or callbacks.
        value=", ".join(key+["i",f"r[{idx}]"])
        return f"def {name}(rows):\n    items = [({value}) for i, r in enumerate(rows) if {where}]\n    return [x[-1] for x in sorted(items)]"
    if mode=="metrics":
        if set(plan)!={"metrics"} or type(plan["metrics"])!=list or not 1<=len(plan["metrics"])<=10:raise ValueError("Invalid metrics plan")
        exprs=[]
        for m in plan["metrics"]:
            if set(m)!={"value","where"}:raise ValueError("Invalid metric")
            value=expression(m["value"],fields,NUM);where=expression(m["where"],fields,(bool,))
            exprs.append(f"sum({value} for r in rows if {where})")
        return f"def {name}(rows):\n    return ["+", ".join(exprs)+"]"
    raise ValueError("Unknown mode")

def schema(mode,fields):
    string={"type":"string"}
    obj=lambda props:{"type":"object","properties":props,"required":list(props),"additionalProperties":False}
    if mode=="rank":return obj({"where":string,"sort":{"type":"array","items":string,"minItems":1,"maxItems":4},"output":{"type":"string","enum":list(fields)}})
    return obj({"metrics":{"type":"array","items":obj({"value":string,"where":string}),"minItems":1,"maxItems":10}})

def normalize(text,fields):
    # Exact JSON boolean spellings and the already-defined zero-safe division convention.
    class Normalize(ast.NodeTransformer):
        def visit_Name(self,n):
            if n.id in ("true","false") and n.id not in fields:return ast.copy_location(ast.Constant(n.id=="true"),n)
            return n
        def visit_IfExp(self,n):
            n=self.generic_visit(n)
            if (isinstance(n.body,ast.BinOp) and type(n.body.op)==ast.Div and isinstance(n.test,ast.Compare)
                and len(n.test.ops)==len(n.test.comparators)==1 and type(n.test.ops[0])==ast.NotEq
                and ast.dump(n.test.left)==ast.dump(n.body.right)
                and isinstance(n.test.comparators[0],ast.Constant) and type(n.test.comparators[0].value)==int and n.test.comparators[0].value==0
                and isinstance(n.orelse,ast.Constant) and type(n.orelse.value)==int and n.orelse.value==0):
                return n.body
            return n
    if type(text)!=str or len(text)>220:raise ValueError("Invalid expression")
    tree=Normalize().visit(ast.parse(text,mode="eval"));ast.fix_missing_locations(tree)
    return ast.unparse(tree)

# Production boundary: explicit typed contracts, independent public and private cases.
import keyword, math
from . import workshop, contracts
def field_types(t):
    if type(t)!=dict or set(t)!={"symbol","goal","mode","fields","public","hidden"}:raise ValueError("Invalid contract fields")
    if type(t["symbol"])!=str or not t["symbol"].isidentifier() or keyword.iskeyword(t["symbol"]) or t["symbol"].startswith("_"):raise ValueError("Bad symbol")
    if t["mode"] not in ("rank","metrics","group","dedupe"):raise ValueError("Unknown tool mode")
    if type(t["goal"])!=str or not 1<=len(t["goal"].encode())<=1000:raise ValueError("Bad goal")
    fs=t["fields"]
    if type(fs)!=list or not 1<=len(fs)<=12 or len(set(fs))!=len(fs) or any(type(f)!=str or not f.isidentifier() or keyword.iskeyword(f) or f.startswith("_") for f in fs):raise ValueError("Invalid fields")
    if type(t["public"])!=list or type(t["hidden"])!=list or len(t["public"])<2 or len(t["hidden"])<2:raise ValueError("Independent public and holdout cases required")
    contracts.validate_cases(t["public"]+t["hidden"],1,minimum=4,maximum=64,unique=True)
    def rows(cases):
        for args,_ in cases:
            if type(args[0])!=list or len(args[0])>512:raise ValueError("Invalid rows")
            for row in args[0]:
                if type(row)!=list or len(row)!=len(fs):raise ValueError("Row shape differs")
                for v in row:
                    if type(v) not in (str,bool,int,float) or (type(v)==str and len(v)>256) or (type(v) in NUM and (not math.isfinite(v) or abs(v)>1e12)):raise ValueError("Invalid primitive")
                yield row
    public=list(rows(t["public"]));hidden=list(rows(t["hidden"]))
    if not public:raise ValueError("Public field types missing")
    ty={f:{type(r[i]) for r in public} for i,f in enumerate(fs)}
    if any(len(k)!=1 for k in ty.values()):raise ValueError("Mixed field types")
    out={f:(i,next(iter(ty[f]))) for i,f in enumerate(fs)}
    if any(type(r[i])!=kind for r in hidden for i,kind in out.values()):raise ValueError("Held-out row type differs")
    return out

def normalize_plan(t,plan):
    mode=t["mode"];fs=field_types(t)
    if type(plan)!=dict:raise ValueError("Plan must be object")
    if mode=="rank":
        if set(plan)!={"where","sort","output"} or type(plan["sort"])!=list:raise ValueError("Bad rank plan")
        return dict(plan,where=normalize(plan["where"],fs),sort=[normalize(v,fs) for v in plan["sort"]])
    if mode in ("metrics","group"):
        expected={"metrics"} if mode=="metrics" else {"group","metrics"}
        if set(plan)!=expected or type(plan["metrics"])!=list or not 1<=len(plan["metrics"])<=10:raise ValueError("Bad metrics plan")
        if any(type(m)!=dict or set(m)!={"value","where"} for m in plan["metrics"]):raise ValueError("Bad metric")
        return dict(plan,metrics=[{k:normalize(m[k],fs) for k in ("value","where")} for m in plan["metrics"]])
    if mode=="dedupe":
        if set(plan)!={"key","duplicate_by","singleton_where"}:raise ValueError("Bad duplicate plan")
        return dict(plan,singleton_where=normalize(plan["singleton_where"],fs))
    raise ValueError("Unknown mode")

def compile_tool(t,plan):
    fs=field_types(t);mode=t["mode"];name=t["symbol"];q=normalize_plan(t,plan)
    if mode in ("rank","metrics"):return compile_plan(t,mode,q)
    if mode=="group":
        key=q["group"]
        if type(key)!=str or key not in fs:raise ValueError("Bad group field")
        i=fs[key][0];exprs=[]
        for idx,m in enumerate(q["metrics"]):
            value=expression(m["value"],fs,NUM);where=expression(m["where"],fs,(bool,));exprs.append(f"        if {where}:\n            groups[k][{idx+1}] += {value}")
        return f"def {name}(rows):\n    groups = {{}}\n    for r in rows:\n        k = r[{i}]\n        if k not in groups:\n            groups[k] = [k] + [0] * {len(exprs)}\n"+"\n".join(exprs)+"\n    return [groups[k] for k in sorted(groups)]"
    if mode=="dedupe":
        key=q["key"];by=q["duplicate_by"]
        if type(key)!=str or key not in fs or type(by)!=list or not 1<=len(by)<=4 or key not in by or len(set(by))!=len(by) or any(type(x)!=str or x not in fs for x in by):raise ValueError("Bad duplicate key")
        i=fs[key][0];fields=", ".join(f"r[{fs[x][0]}]" for x in by);pred=expression(q["singleton_where"],fs,(bool,));idx=by.index(key)
        return f"def {name}(rows):\n    counts = {{}}\n    duplicates = {{}}\n    good = set()\n    for r in rows:\n        k = r[{i}]\n        d = ({fields},)\n        counts[k] = counts.get(k, 0) + 1\n        duplicates[d] = duplicates.get(d, 0) + 1\n        if {pred}:\n            good.add(k)\n    return [len(counts), sorted({{d[{idx}] for d in duplicates if duplicates[d] > 1}}), sorted([k for k in good if counts[k] == 1])]"
    raise ValueError("Unknown mode")

def plan_schema(mode,fields):
    if mode in ("rank","metrics"):return schema(mode,fields)
    string={"type":"string"};field={"type":"string","enum":list(fields)}
    def obj(props):return dict(type="object",properties=props,required=list(props),additionalProperties=False)
    if mode=="group":return obj({"group":field,"metrics":{"type":"array","items":obj({"value":string,"where":string}),"minItems":1,"maxItems":10}})
    return obj({"key":field,"duplicate_by":{"type":"array","items":field,"minItems":1,"maxItems":4},"singleton_where":string})
def propose(lane,t,model="27b"):
    fields=field_types(t);mode=t["mode"]
    instruction=("Return only JSON for a typed record compiler. Use exact field names and True/False, quoted strings, numbers, "
                 "and/or/not, comparisons, in/not in string lists, + - / (zero denominator yields zero). No code calls.")
    if mode=="rank":instruction+=" where selects rows, sort expressions ascending (negate numeric for descending), output is returned field."
    elif mode=="metrics":instruction+=" metrics sums value over rows meeting where; use value '1' to count, where 'True' for every row. Return specified order."
    elif mode=="group":instruction+=" group names the grouping field. Each output row starts with group key; sorted by key. metrics sums value over matching rows in each group. Count value '1', where 'True' for all."
    else:instruction+=" key counts distinct keys. duplicate_by lists fields whose identical combination counts as duplicate, including key. singleton_where qualifies only keys with exactly one input row. Return [distinct key count, sorted duplicate keys, sorted qualified singleton keys]."
    info=t["goal"]+"\nFields: "+", ".join(f"{k}:{v[1].__name__}" for k,v in fields.items())+"\nPublic cases: "+json.dumps(t["public"],separators=(",",":"))
    raw,event=workshop.answer(lane,model,instruction,info,limit=650,schema=plan_schema(mode,fields))
    result=dict(state=event["result"],passed=0,checks=len(t["public"]+t["hidden"]),raw=raw,proposal="",usage=event["usage"],prompt_sha=event["prompt_sha"],reply_sha=event["reply_sha"])
    if event["result"]=="proposed":
        try:
            code=compile_tool(t,json.loads(raw));item=workshop.locate(code,t["symbol"],"python")
            if item["source"]!=code or item["args"]!=["rows"]:raise ValueError("Unexpected compiled function")
            passed=sum(workshop.assess(item,"python",t["symbol"],t["public"]+t["hidden"]))
            result.update(proposal=code,passed=passed,state="verified" if passed==result["checks"] else "incorrect")
        except (ValueError,TypeError,KeyError,SyntaxError,subprocess.TimeoutExpired) as exc:result.update(state="invalid",reason=str(exc))
    return result
