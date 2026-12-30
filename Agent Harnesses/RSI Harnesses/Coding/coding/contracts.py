"""Host-owned test consistency checks and public argument-shape hints."""
import json
import math

def key(value):
    # JSON booleans are not numbers; numerically equal JSON numbers are
    # conservatively treated as equivalent (JS and ordinary Python equality).
    if value is None:return ("null",)
    if type(value) is bool:return ("boolean",value)
    if type(value) in (int,float):
        if type(value) is float and not math.isfinite(value):raise ValueError("Non-finite example")
        return ("number",value)
    if type(value) is str:return ("string",value)
    if type(value) is list:return ("array",tuple(map(key,value)))
    if type(value) is dict:return ("object",tuple((k,key(v)) for k,v in sorted(value.items())))
    raise ValueError("Expected JSON data")

def validate_cases(cases,arity=None,minimum=1,maximum=64,unique=False):
    if not isinstance(cases,list) or not minimum<=len(cases)<=maximum:raise ValueError("Invalid number of cases")
    seen={}
    for pair in cases:
        if not isinstance(pair,list) or len(pair)!=2 or not isinstance(pair[0],list):
            raise ValueError("Expected [[args,expected],...]")
        args,want=pair
        if arity is not None and len(args)!=arity:raise ValueError("Example arity must match arguments")
        k,w=key(args),key(want)
        if k in seen:
            if seen[k]!=w:raise ValueError("Contradictory expected answers for the same input")
            if unique:raise ValueError("Provide distinct example inputs, not duplicates")
        seen[k]=w
    if len(seen)<minimum:raise ValueError("Not enough distinct case inputs")
    return cases

def observed_types(names,cases):
    def typename(v):
        return {type(None):"null",bool:"boolean",int:"integer",float:"number",str:"string",list:"array",dict:"object"}[type(v)]
    return ", ".join(n+": "+"/".join(sorted({typename(case[0][i]) for case in cases})) for i,n in enumerate(names))
