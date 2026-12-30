"""Lower a narrowly recognized pure-key row sort into the existing callback-free profile."""
import ast

def lower(code,name,width):
    tree=ast.parse(code)
    if len(tree.body)!=1 or type(tree.body[0])!=ast.FunctionDef:raise ValueError("One function required")
    fn=tree.body[0]
    if fn.name!=name or fn.decorator_list or ast.dump(fn.args)!=ast.dump(ast.parse("def f(rows):pass").body[0].args):raise ValueError("Signature changed")
    body=list(fn.body)
    if body and isinstance(body[0],ast.If):
        guard=body.pop(0)
        if ast.dump(guard)!=ast.dump(ast.parse("if not rows:\n    return []").body[0]):raise ValueError("Unsupported guard")
    if len(body)!=2 or type(body[0])!=ast.Assign or type(body[1])!=ast.Return:raise ValueError("Unsupported sort shape")
    a,r=body
    if len(a.targets)!=1 or type(a.targets[0])!=ast.Name:raise ValueError("Sort target")
    v=a.value
    if not isinstance(v,ast.Call) or not isinstance(v.func,ast.Name) or v.func.id!="sorted" or len(v.args)!=1 or ast.dump(v.args[0])!=ast.dump(ast.Name(id="rows",ctx=ast.Load())) or len(v.keywords)!=1 or v.keywords[0].arg!="key":raise ValueError("Unsupported call")
    lam=v.keywords[0].value
    if type(lam)!=ast.Lambda or len(lam.args.args)!=1 or lam.args.defaults or lam.args.posonlyargs or lam.args.kwonlyargs or lam.args.vararg or lam.args.kwarg:raise ValueError("Unsupported lambda")
    variable=lam.args.args[0].arg
    def expr(n,depth=0):
        if depth>8:raise ValueError("Key too deep")
        if type(n)==ast.Subscript and type(n.value)==ast.Name and n.value.id==variable and type(n.slice)==ast.Constant and type(n.slice.value)==int and 0<=n.slice.value<width:return f"r[{n.slice.value}]"
        if type(n)==ast.Constant and type(n.value)==int and abs(n.value)<=100000:return str(n.value)
        if type(n)==ast.UnaryOp and type(n.op)==ast.USub:return "(-"+expr(n.operand,depth+1)+")"
        if type(n)==ast.BinOp and type(n.op) in (ast.Add,ast.Sub,ast.Mult):
            op={ast.Add:"+",ast.Sub:"-",ast.Mult:"*"}[type(n.op)];return "("+expr(n.left,depth+1)+op+expr(n.right,depth+1)+")"
        raise ValueError("Unsupported key expression")
    values=lam.body.elts if type(lam.body)==ast.Tuple else [lam.body]
    if not 1<=len(values)<=4:raise ValueError("Key count")
    keys=[expr(n) for n in values]
    ret=r.value
    if type(ret)!=ast.ListComp or len(ret.generators)!=1:raise ValueError("Unsupported output")
    g=ret.generators[0]
    if type(g.target)!=ast.Name or type(g.iter)!=ast.Name or g.iter.id!=a.targets[0].id or g.ifs or g.is_async:raise ValueError("Unsupported output iterator")
    elt=ret.elt
    if type(elt)!=ast.Subscript or type(elt.value)!=ast.Name or elt.value.id!=g.target.id or type(elt.slice)!=ast.Constant or type(elt.slice.value)!=int or not 0<=elt.slice.value<width:raise ValueError("Unsupported selected field")
    # Original position preserves Python's stable ordering even for equal keys.
    values=", ".join(keys+["i",f"r[{elt.slice.value}]"])
    return f"def {name}(rows):\n    items = [({values}) for i, r in enumerate(rows)]\n    return [x[-1] for x in sorted(items)]"
