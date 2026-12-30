"""Reviewer-owned criteria. No target imports, no candidate-supplied commands."""
import ast, json, warnings, integer_contract
from collections import defaultdict
from coding import workshop

def import_contract(files,issues):
    if not issues:raise ValueError("No demonstrated missing binding")
    grouped=defaultdict(list)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for issue in issues:
            p=issue["path"]
            old,new=issue["old"],issue["new"]
            src=ast.parse(files[p])
            provider=issue["provider"]
            target=ast.parse(files[provider])
            exports=[getattr(n,"name",None) for n in target.body]
            matches=[n for n in ast.walk(src) if isinstance(n,ast.ImportFrom) and n.module
                     and provider.endswith("/"+n.module.split(".")[-1]+".py") or
                     isinstance(n,ast.ImportFrom) and n.module and provider==n.module.split(".")[-1]+".py"]
            aliases=[a for n in matches for a in n.names if a.name==old and not a.asname and
                     (a.lineno,a.col_offset)==(issue["line"],issue["col"])]
            loads={n.id for n in ast.walk(src) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
            if len(aliases)!=1 or exports.count(new)!=1 or old in exports or new not in loads or old in loads:
                raise ValueError("Static binding evidence inconclusive")
            grouped[p].append(issue)
    return dict(grouped)

def check_imports(before,after,contract):
    if not contract or set(before)!=set(after) or {p for p in before if before[p]!=after[p]}!=set(contract):return False
    for path,changes in contract.items():
        expected=ast.parse(before[path],type_comments=True)
        for e in changes:
            match=[n for n in ast.walk(expected) if isinstance(n,ast.alias) and n.name==e["old"]
                and (n.lineno,n.col_offset)==(e["line"],e["col"])]
            if len(match)!=1:return False
            match[0].name=e["new"]
        if ast.dump(expected)!=ast.dump(ast.parse(after[path],type_comments=True)):return False
        compile(after[path],path,"exec",dont_inherit=True)
    return True

def evaluate(source,spec):
    checks=spec["examples"]+spec["regressions"]+spec.get("holdout",[])
    if not spec["examples"] or not spec["regressions"] or len(checks)>100:raise ValueError("Need examples and regressions")
    if "requirement" in spec:
        validate_rule(spec)
        return typed_evaluate(source,spec,checks+requirement_rows(spec["requirement"]))
    return integer_contract.evaluate(source,checks)

def functions(before,after,specs):
    if not 1<=len(specs)<=4 or set(before)!=set(after):raise ValueError("Function scope")
    expected=dict(before)
    results=[]
    for spec in specs:
        path=spec["path"]
        name=spec["function"]
        code=expected[path].decode()
        if "requirement" in spec:
            if b"coding:" in expected[path][:250] or b"coding=" in expected[path][:250]:
                raise ValueError("Encoding requires review")
            for blob in (expected[path],after[path]):
                body=ast.parse(blob.decode()).body
                if len(body)!=1 or not isinstance(body[0],ast.FunctionDef):raise ValueError("Isolated function module required")
                compile(blob,path,"exec",dont_inherit=True)
        old=workshop.locate(code,name,"python")
        new=workshop.locate(after[path].decode(),name,"python")
        def signature(item):
            fn=ast.parse(item["source"]).body[0]
            fn.body=[]
            return ast.dump(fn)
        if "requirement" in spec and old!=new:
            def around(item):
                src=item["source"].encode().splitlines(True)
                node=ast.parse(item["source"]).body[0].body[-1]
                if not isinstance(node,ast.Return) or not node.value or node.value.lineno!=node.value.end_lineno:
                    raise ValueError("Single expression required")
                i=node.value.lineno-1
                return (src[:i],src[i][:node.value.col_offset],src[i][node.value.end_col_offset:],src[i+1:])
            if around(old)!=around(new):raise ValueError("Only the final expression may change")
        if "requirement" in spec and before!=after:
            prove_expression(new["source"],spec["requirement"])
        if signature(old)!=signature(new):raise ValueError("Signature change")
        expected[path]=(code[:old["start"]]+new["source"]+code[old["end"]:]).encode()
        baseline=evaluate(old["source"],spec)
        candidate=evaluate(new["source"],spec)
        if not all(baseline[len(spec["examples"]):len(spec["examples"])+len(spec["regressions"])]):raise ValueError("Invalid regression baseline")
        results.append(dict(path=path,function=name,before=baseline,after=candidate))
    if expected!=after:raise ValueError("Unauthorized edit outside frozen functions")
    return results


def prove_expression(source,rule):
    """Finite examples alone cannot authorize an arbitrary fitted expression."""
    fn=ast.parse(source).body[0]
    params=[a.arg for a in fn.args.args]
    kind=rule["kind"]
    if len(params)!=(1 if kind in ("rate","text") else 2):raise ValueError("Rule arity")
    x=params[0]
    y=params[-1]
    if kind=="rate":expr=f"max({rule['floor']},{x}*{rule['rate']})"
    elif kind=="text":expr=f"{x}.strip().lower()"
    elif kind=="packs":expr=f"({x}+{y}-1)//{y}"
    elif kind=="clamp":expr=f"max(0,min({x},{y}))"
    elif kind=="lesser":expr=f"min({x},{y})"
    else:raise ValueError("Unknown rule")
    last=fn.body[-1]
    if (not isinstance(last,ast.Return) or not last.value or
        ast.dump(last.value)!=ast.dump(ast.parse(expr,mode="eval").body)):
        raise ValueError("Result outside reviewed expression family")


def requirement_rows(rule):
    """Independent boundary observations. Don’t disclose these to the solver."""
    kind=rule["kind"]
    if kind=="text":
        inputs=[[" A@EXAMPLE.ORG  "],["\rÅβ "],["\u2003É\u2003"],["Z"],["a B C  "],[""]]
    elif kind=="rate":
        inputs=[[n] for n in [-37,-2,0,1,3,11,17,99,10000,rule["floor"]//rule["rate"]+1]]
    else:
        inputs=[[n,c] for c in (3,7,21,89) for n in range(41,74)]
        if kind!="packs":inputs.extend([[-3,4],[-2,0],[14,0],[0,0]])
    return [dict(args=a,expected=reference(rule,a)) for a in inputs]


def reference(rule,values):
    kind=rule["kind"]
    if kind=="text":
        if len(values)!=1 or type(values[0])!=str or len(values[0])>512:raise ValueError("Text input")
        return values[0].lstrip().rstrip().lower()
    if any(type(v)!=int or abs(v)>10**9 for v in values):raise ValueError("Invalid integer")
    x=values[0]
    if kind=="rate":
        if len(values)!=1:raise ValueError("Rate arity")
        scaled=x*rule["rate"]
        return rule["floor"] if scaled<rule["floor"] else scaled
    if len(values)!=2:raise ValueError("Expected two arguments")
    y=values[1]
    if kind=="packs":
        if y<=0 or x<0:raise ValueError("Positive unit and nonnegative quantity required")
        whole,rem=divmod(x,y)
        return whole+int(rem!=0)
    if kind=="clamp":
        if y<0:raise ValueError("Negative capacity")
        if x<0:return 0
    if kind not in ("lesser","clamp"):raise ValueError("Unknown rule")
    return y if x>=y else x


def validate_rule(spec):
    rule=spec["requirement"]
    if type(rule)!=dict or rule.get("kind") not in ("text","rate","packs","lesser","clamp"):
        raise ValueError("Unknown public requirement")
    if rule["kind"]=="rate":
        if (set(rule)!={"kind","rate","floor"} or any(type(rule[k])!=int for k in ("rate","floor"))
            or not 1<=rule["rate"]<=1000 or not 0<=rule["floor"]<=100000):raise ValueError("Rate bounds")
    elif set(rule)!={"kind"}:raise ValueError("Unknown field")
    if spec.get("preparation","cold") not in ("cold","reuse"):raise ValueError("Preparation")
    for r in spec["examples"]+spec["regressions"]+spec["holdout"]:
        if type(r["args"])!=list or not r["args"]:raise ValueError("Invalid arguments")
        value=reference(rule,r["args"])
        if type(r["expected"])!=type(value) or r["expected"]!=value:raise ValueError("Observations conflict with public contract")


def typed_evaluate(source,spec,checks):
    rule=spec["requirement"]
    fn=ast.parse(source).body[0]
    args=[x.arg for x in fn.args.args]
    if not args or len(args)!=len(checks[0]["args"]) or (set(args)|{fn.name})&{"min","max","abs"}:
        raise ValueError("Ambiguous signature")
    if fn.decorator_list or fn.returns or any(a.annotation for a in fn.args.args):
        raise ValueError("Ambiguous signature")
    if len(fn.body)==2:
        if rule["kind"]!="rate":raise ValueError("Unsupported branch")
        guard=ast.parse(f"if {args[0]} < 0: return 0").body[0]
        if rule["floor"]!=0 or ast.dump(fn.body[0])!=ast.dump(guard):raise ValueError("Early return must preserve zero floor")
        if not isinstance(fn.body[1],ast.Return):raise ValueError("Return required")
        fn.body=[ast.Return(ast.IfExp(guard.test,guard.body[0].value,fn.body[1].value))]
        source=ast.unparse(ast.fix_missing_locations(fn))
    if rule["kind"]!="text":return integer_contract.evaluate(source,checks)
    x=args[0]
    for suffix,op in (("",lambda v:v),(".strip()",str.strip),(".lower()",str.lower),(".strip().lower()",lambda v:v.strip().lower())):
        shape=ast.parse(f"def {fn.name}({x}): return {x}{suffix}").body[0]
        if ast.dump(fn)==ast.dump(shape):return [op(r["args"][0])==r["expected"] for r in checks]
    raise ValueError("Unsupported text transform")
