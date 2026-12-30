"""Child process. Execute just the selected, filtered Python function on JSON data."""
import ast
import builtins
import json
import sys

request=json.load(sys.stdin)
code=request["code"]
tree=ast.parse(code)
if len(tree.body)!=1 or type(tree.body[0]) is not ast.FunctionDef:
    raise ValueError("One function required")
fn=tree.body[0]
if fn.decorator_list or fn.args.defaults or fn.args.kwonlyargs or fn.args.posonlyargs or fn.args.vararg or fn.args.kwarg:
    raise ValueError("Unsupported signature")
fn.returns=None
for a in fn.args.args:
    a.annotation=None
allowed="abs all any bool dict enumerate float int isinstance len list max min range reversed round set sorted str sum tuple type zip ValueError TypeError Exception KeyError IndexError".split()
methods="get keys items values append extend count index upper lower strip lstrip rstrip split join replace startswith endswith isdigit isalpha casefold sort copy pop add".split()
for n in ast.walk(tree):
    if isinstance(n,(ast.Import,ast.ImportFrom,ast.ClassDef,ast.Global,ast.Nonlocal,ast.AsyncFunctionDef,ast.With,ast.Lambda,ast.Yield,ast.YieldFrom)):
        raise ValueError("Unsupported statement")
    if isinstance(n,ast.Name) and n.id.startswith("__"):
        raise ValueError("Private name")
    if isinstance(n,ast.Attribute) and n.attr not in methods:
        raise ValueError("Unsupported attribute")
    if isinstance(n,ast.Call) and not (isinstance(n.func,ast.Name) and n.func.id in allowed or isinstance(n.func,ast.Attribute)):
        raise ValueError("Unsupported call")
scope={"__builtins__":{k:getattr(builtins,k) for k in allowed}}
exec(compile(tree,"candidate","exec"),scope)
results=[]
for args in request["inputs"]:
    try:
        value=scope[fn.name](*args)
        if len(json.dumps(value,allow_nan=False))>8192:
            raise ValueError()
        results.append({"value":value})
    except Exception as exc:
        results.append({"error":type(exc).__name__})
print(json.dumps(results))
