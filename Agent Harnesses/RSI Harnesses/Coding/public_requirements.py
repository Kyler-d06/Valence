"""Public specification only. No oracle, receipt or challenge access."""
import ast
import integer_contract as integers
import residual_design
from coding import workshop


def witnesses(rule):
    kind=rule["kind"]
    if kind=="text":
        pairs=[([v],v.strip().lower()) for v in (" TEsT ","\tİd\n","", "ßΣ","X Y"," x")]
    elif kind=="rate":
        floor,rate=rule["floor"],rule["rate"]
        edge=floor//rate
        pairs=[([n],max(floor,n*rate)) for n in sorted({-11,-1,0,1,2,edge,edge+1,edge+2,32,103})]
    else:
        pairs=[]
        for cap in (1,2,5,13):
            for n in (-19,-1,0,1,cap-1,cap,cap+1,2*cap+1,29):
                if kind=="packs":
                    if n<0:continue
                    value=(n+cap-1)//cap
                elif kind=="clamp":value=max(0,min(n,cap))
                elif kind=="lesser":value=min(n,cap)
                else:raise ValueError("Unregistered requirement")
                if ([n,cap],value) not in pairs:pairs.append(([n,cap],value))
    return [dict(args=a,expected=v) for a,v in pairs]


def expression(args,rule):
    x=args[0]
    kind=rule["kind"]
    if kind=="rate":return f"max({rule['floor']}, {x} * {rule['rate']})"
    if kind=="text":return f"{x}.strip().lower()"
    y=args[1]
    return {"lesser":f"min({x}, {y})","clamp":f"max(0, min({x}, {y}))",
            "packs":f"({x} + {y} - 1) // {y}"}[kind]


def repair(before,public,search,guard,log,assess):
    """Counterexample-directed revision before any private check. At most two patches."""
    direct=dict(before)
    obligations=[]
    for spec in public:
        guard()
        path,name,rule=spec["path"],spec["function"],spec["requirement"]
        item=workshop.locate(before[path].decode(),name,"python")
        fn=ast.parse(item["source"]).body[0]
        extra=witnesses(rule)
        cause="unsupported shape"
        bad=[]
        if len(fn.body)==1 and rule["kind"]!="text":
            try:
                answer=search({path:before[path]},[spec],guard,log)
                proposed=workshop.locate(answer[path].decode(),name,"python")
                passed=integers.evaluate(proposed["source"],extra)
                direct[path]=answer[path]
                bad=[r for r,ok in zip(extra,passed) if not ok]
                if bad:cause="public disagreement"
                elif ast.dump(ast.parse(proposed["source"]).body[0].body[0].value)==ast.dump(ast.parse(expression(item["args"],rule),mode="eval").body):
                    # Use the original bytes whenever the public fit is already canonical.
                    expr=ast.parse(proposed["source"]).body[0].body[0].value
                    direct[path]=splice(before[path],item,fn,ast.unparse(expr))
                    continue
            except ValueError as exc:
                if not str(exc).startswith("Public search exhausted"):raise
        evidence=bad[:6] or extra[:6]
        study=residual_design.successor(residual_design.identity([spec,item["source"]]),cause,evidence,[],remaining=1)
        if not study:raise ValueError("No novel revision")
        obligations.append((spec,study,extra))
    if obligations and before!=direct:
        assess(direct)
    revised=dict(direct)
    for spec,study,extra in obligations:
        guard()
        path,name,rule=spec["path"],spec["function"],spec["requirement"]
        item=workshop.locate(before[path].decode(),name,"python")
        candidate=expression(item["args"],rule)
        fn=ast.parse(item["source"]).body[0]
        revised[path]=splice(before[path],item,fn,candidate)
        if revised[path]==direct[path]:raise ValueError("Repeated proposal")
        log.append(dict(path=path,function=name,strategy="public rule",explored=len(extra),
            hypothesis=candidate,study=study,first_counterexample=study["observations"][0] if study["cause"]=="public disagreement" else None))
    return revised


def splice(blob,item,fn,candidate):
    node=fn.body[-1].value
    source=item["source"].encode().splitlines(True)
    if node.lineno!=node.end_lineno:raise ValueError("Multiline expression requires review")
    i=node.lineno-1
    source[i]=source[i][:node.col_offset]+candidate.encode()+source[i][node.end_col_offset:]
    text=blob.decode()
    return (text[:item["start"]]+b"".join(source).decode()+text[item["end"]:]).encode()
