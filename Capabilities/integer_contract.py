"""Data-only interpreter for repository contracts. No target code compilation or imports."""
import ast,operator

BINARY={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.FloorDiv:operator.floordiv,ast.Mod:operator.mod}
COMPARE={ast.Lt:operator.lt,ast.Gt:operator.gt,ast.LtE:operator.le,ast.GtE:operator.ge,ast.Eq:operator.eq,ast.NotEq:operator.ne}

def bounded(v):
    if type(v)!=int or abs(v)>10**15:raise ValueError("Bounded integers required")
    return v

def calculate(node,scope):
    def value(n):return bounded(calculate(n,scope))
    if isinstance(node,ast.Constant):return bounded(node.value)
    if isinstance(node,ast.Name) and node.id in scope:return scope[node.id]
    if isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.USub):return -value(node.operand)
    if isinstance(node,ast.BinOp) and type(node.op) in BINARY:
        return BINARY[type(node.op)](value(node.left),value(node.right))
    if isinstance(node,ast.IfExp):
        t=node.test
        if isinstance(t,ast.Compare) and len(t.ops)==1 and type(t.ops[0]) in COMPARE:
            return value(node.body if COMPARE[type(t.ops[0])](value(t.left),value(t.comparators[0])) else node.orelse)
    if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and not node.keywords and node.func.id not in scope:
        if node.func.id=="abs" and len(node.args)==1:return abs(value(node.args[0]))
        if node.func.id in ("min","max") and 2<=len(node.args)<=5:
            return (min if node.func.id=="min" else max)(map(value,node.args))
    raise ValueError("Unsupported source expression. Needs isolated manual review.")

def parse(source):
    if len(source)>8192:raise ValueError("Function size")
    tree=ast.parse(source)
    if len(tree.body)!=1 or not isinstance(tree.body[0],ast.FunctionDef):raise ValueError("One function required")
    fn=tree.body[0]
    a=fn.args
    args=[x.arg for x in a.args]
    if (fn.decorator_list or a.posonlyargs or a.defaults or a.vararg or a.kwonlyargs or a.kwarg or fn.type_params
        or len(fn.body)!=1 or not isinstance(fn.body[0],ast.Return) or not 1<=len(args)<=5
        or len(set(args))!=len(args) or len(list(ast.walk(fn.body[0])))>80):
        raise ValueError("Only simple one-return integer functions are supported")
    for n in ast.walk(fn.body[0]):
        if type(n) not in (ast.Return,ast.Name,ast.Load,ast.Constant,ast.UnaryOp,ast.USub,ast.BinOp,ast.IfExp,
                          ast.Compare,ast.Call,*BINARY,*COMPARE):raise ValueError("Unsupported syntax")
        if isinstance(n,ast.Constant):bounded(n.value)
        if isinstance(n,ast.Name) and n.id not in args+["min","max","abs"]:raise ValueError("Unknown name")
        if isinstance(n,ast.Call) and (not isinstance(n.func,ast.Name) or n.func.id in args or n.keywords or
            n.func.id not in ("min","max","abs") or not (len(n.args)==1 if n.func.id=="abs" else 2<=len(n.args)<=5)):
            raise ValueError("Unsupported call")
    return args,fn.body[0].value

def evaluate(source,tests):
    args,expr=parse(source)
    results=[]
    for t in tests:
        values=dict(zip(args,map(bounded,t["args"]),strict=True))
        expected=bounded(t["expected"])
        try:results.append(bounded(calculate(expr,values))==expected)
        except ZeroDivisionError:results.append(False)
    return results
