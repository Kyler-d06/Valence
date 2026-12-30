"""Constrained, typed work orders for a local 4K model."""
import json
import re
import keyword
from .workshop import answer
from .contracts import validate_cases,observed_types

def schema(fields):
    return dict(type="object",properties=fields,required=list(fields),additionalProperties=False)

STR={"type":"string"}
OP=schema(dict(name=STR,arguments=STR,goal=STR,examples=STR))
PLAN=schema(dict(title=STR,operations=dict(type="array",minItems=1,maxItems=5,items=OP)))


def examples(raw):
    cases=json.loads(raw)
    validate_cases(cases,minimum=2,maximum=16,unique=True)
    if len(json.dumps(cases,allow_nan=False))>2000:
        raise ValueError("Oversized examples")
    return cases


def design(lane,prompt,events):
    system=('Design a complete small offline application as 1-5 independent pure Python functions. '
            'Include every requested operation. Each name is lower_snake_case, arguments is comma-separated '
            'parameter names only, goal describes exact behavior, examples is a string containing a JSON array '
            'of 3 test cases [[argumentArray,expectedValue],...]. For add(a,b): [[[1,2],3],[[0,0],0],[[-1,2],1]]. '
            'Use real JSON values, no expressions. Describe argument types in the goal. All example inputs must be distinct, and calculate expected answers carefully. The host provides history, web UI and persistence.')
    feedback=""
    for _ in range(3):
        text,event=answer(lane,"27b",system,prompt+feedback,limit=1300,schema=PLAN)
        event["unit"]="architecture"
        events.append(event)
        try:
            if event["result"]!="proposed":
                raise ValueError("Incomplete plan")
            plan=json.loads(text)
            jobs=[]
            names=set()
            for op in plan["operations"]:
                name=op["name"]
                args=[x.strip() for x in op["arguments"].split(",")]
                if (not 1<=len(args)<=8 or name in names or len(set(args))!=len(args)
                    or any(not re.fullmatch("[a-z][a-z0-9_]{0,35}",x) or keyword.iskeyword(x)
                           for x in [name,*args])):
                    raise ValueError("Use unique simple Python names")
                names.add(name)
                tests=examples(op["examples"])
                validate_cases(tests,len(args),minimum=2,maximum=16,unique=True)
                if not isinstance(op["goal"],str) or not op["goal"].strip():
                    raise ValueError("Each operation needs an explicit goal")
                jobs.append(dict(file="logic.py",symbol=name,args=args,tests=tests,goal=op["goal"],
                                 new=True,first="27b"))
            if not 1<=len(jobs)<=5 or not isinstance(plan["title"],str):
                raise ValueError("Invalid plan")
            event["result"]="accepted"
            return dict(title=plan["title"][:80],jobs=jobs)
        except (ValueError,KeyError,TypeError) as e:
            feedback="\nCorrect the entire plan. "+str(e)[:150]+". Use three different input arrays and recompute each answer."
            event["result"]="invalid"
    raise ValueError("Planner failed its schema checks")
