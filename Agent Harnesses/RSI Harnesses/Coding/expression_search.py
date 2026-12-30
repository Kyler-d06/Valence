"""Bottom-up integer expression synthesis. Candidate generation sees public pairs only."""
from operator import add,sub,mul,floordiv,mod
import ast,itertools
from coding import workshop

def synthesize(args,examples):
    if not 2<=len(examples)<=32 or not 1<=len(args)<=5:raise ValueError("Need 2–32 integer examples and 1–5 arguments")
    if any(len(x["args"])!=len(args) or any(type(n)!=int or abs(n)>10**9 for n in [*x["args"],x["expected"]]) for x in examples):
        raise ValueError("Integer profile requires bounded integers")
    target=tuple(e["expected"] for e in examples)
    seen={}
    levels=[[] for _ in range(5)]
    def remember(i,v,s):
        if v not in seen and max(map(abs,v))<=10**12:
            seen[v]=s
            levels[i].append(v)
    for i,a in enumerate(args):remember(0,tuple(x["args"][i] for x in examples),a)
    for c in (0,1,2):remember(0,(c,)*len(examples),str(c))
    explored=0
    for cost in range(1,len(levels)):
        if target in seen:break
        for left in range(cost):
            for a,b in itertools.product(levels[left],levels[cost-left-1]):
                for op,fn in [("+",add),("-",sub),("*",mul),("//",floordiv),("%",mod)]:
                    explored+=1
                    if explored>60000:raise ValueError("Expression search budget exhausted")
                    try:v=tuple(map(fn,a,b))
                    except ZeroDivisionError:continue
                    remember(cost,v,f"({seen[a]} {op} {seen[b]})")
                if target in seen:break
            if target in seen:break
    if target not in seen:raise ValueError("No expression fits public examples")
    return seen[target],explored

def edit(files,contracts,guard):
    changed=dict(files)
    attempts=[]
    for spec in contracts:
        guard()
        path=spec["path"]
        source=changed[path].decode()
        item=workshop.locate(source,spec["function"],"python")
        fn=ast.parse(item["source"]).body[0]
        if not isinstance(fn.body[-1],ast.Return) or len(fn.body)!=1:raise ValueError("CPU search requires a single return")
        expression,count=synthesize(item["args"],spec["examples"])
        fn.body[0].value=ast.parse(expression,mode="eval").body
        candidate=ast.unparse(fn)
        changed[path]=(source[:item["start"]]+candidate+source[item["end"]:]).encode()
        attempts.append(dict(path=path,function=spec["function"],explored=count,hypothesis=expression))
    return changed,attempts
