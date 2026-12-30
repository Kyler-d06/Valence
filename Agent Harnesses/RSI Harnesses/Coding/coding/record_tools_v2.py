"""Typed record adapter v2: explicit operations for grouped sums/counts."""
import json,subprocess,tokenize,io
from . import record_tools as base,workshop
field_types=base.field_types
def normalize_words(text,fields):
    if type(text)!=str or len(text)>220:raise ValueError("Expression too long")
    # Only known operator tokens; strings and field names are preserved.
    words={"AND":"and","OR":"or","NOT":"not","IN":"in","TRUE":"True","FALSE":"False"}
    return tokenize.untokenize([(tok.type,words.get(tok.string,tok.string) if tok.type==tokenize.NAME and tok.string not in fields else tok.string) for tok in tokenize.generate_tokens(io.StringIO(text).readline)])
def clean(t,plan):
    fs=field_types(t)
    if type(plan)!=dict:raise ValueError("Invalid plan")
    q=dict(plan)
    for key in ("where","singleton_where"):
        if key in q:q[key]=normalize_words(q[key],fs)
    if "sort" in q:
        if type(q["sort"])!=list:raise ValueError("Invalid sort")
        q["sort"]=[normalize_words(v,fs) for v in q["sort"]]
    if "metrics" in q:
        if type(q["metrics"])!=list:raise ValueError("Invalid metrics")
        q["metrics"]=[{k:normalize_words(v,fs) if k in ("value","where") else v for k,v in m.items()} for m in q["metrics"]]
    return q
def compile_tool(t,plan):
    plan=clean(t,plan)
    if t["mode"]!="group":return base.compile_tool(t,plan)
    fs=field_types(t)
    if type(plan)!=dict or set(plan)!={"group","metrics"} or type(plan["metrics"])!=list or not 1<=len(plan["metrics"])<=10:raise ValueError("Invalid aggregate plan")
    metrics=[]
    for m in plan["metrics"]:
        if type(m)!=dict or set(m)!={"operation","field","where"}:raise ValueError("Invalid metric structure")
        op=m["operation"];f=m["field"]
        if op=="count":
            if f!="*":raise ValueError("Count must use *")
            value="1"
        elif op=="sum":
            if type(f)!=str or f not in fs or fs[f][1] not in base.NUM:raise ValueError("Sum must use numeric field")
            value=f
        else:raise ValueError("Unknown operation")
        metrics.append(dict(value=value,where=m["where"]))
    return base.compile_tool(t,dict(group=plan["group"],metrics=metrics))
def propose(lane,t,model="27b"):
    if t["mode"]!="group":
        result=base.propose(lane,t,model)
        if result["state"]=="invalid":
            try:
                code=compile_tool(t,json.loads(result["raw"]));item=workshop.locate(code,t["symbol"],"python")
                if item["source"]!=code or item["args"]!=["rows"]:raise ValueError("Unexpected function")
                count=sum(workshop.assess(item,"python",t["symbol"],t["public"]+t["hidden"]))
                result.update(proposal=code,passed=count,state="verified" if count==result["checks"] else "incorrect")
            except (ValueError,TypeError,KeyError,SyntaxError,subprocess.TimeoutExpired,tokenize.TokenError):pass
        return result
    fs=field_types(t);numeric=[f for f,(_,kind) in fs.items() if kind in base.NUM]
    props={"operation":{"type":"string","enum":["sum","count"]},"field":{"type":"string","enum":["*"]+numeric},"where":{"type":"string"}}
    metric=dict(type="object",properties=props,required=list(props),additionalProperties=False)
    schema=dict(type="object",properties={"group":{"type":"string","enum":list(fs)},"metrics":{"type":"array","items":metric,"minItems":1,"maxItems":10}},required=["group","metrics"],additionalProperties=False)
    instruction=("Return JSON only. Each group output row starts with its key, then requested metrics in order. "
                 "For summing a numeric field use operation 'sum', field name, where 'True' for all rows. "
                 "For counting rows use operation 'count', field '*', where boolean expression. "
                 "Example: {\"group\":\"region\",\"metrics\":[{\"operation\":\"sum\",\"field\":\"cost\",\"where\":\"True\"},{\"operation\":\"count\",\"field\":\"*\",\"where\":\"approved and cost > 0\"}]}. "
                 "Use exact fields, lowercase Python and/or/not, True/False, comparisons; no function calls.")
    info=t["goal"]+"\nFields: "+", ".join(f"{k}:{v[1].__name__}" for k,v in fs.items())+"\nPublic cases: "+json.dumps(t["public"],separators=(",",":"))
    raw,event=workshop.answer(lane,model,instruction,info,limit=600,schema=schema)
    result=dict(state=event["result"],passed=0,checks=len(t["public"]+t["hidden"]),raw=raw,proposal="",usage=event["usage"],prompt_sha=event["prompt_sha"],reply_sha=event["reply_sha"])
    if event["result"]=="proposed":
        try:
            code=compile_tool(t,json.loads(raw));item=workshop.locate(code,t["symbol"],"python")
            if item["source"]!=code or item["args"]!=["rows"]:raise ValueError("Unexpected function")
            passed=sum(workshop.assess(item,"python",t["symbol"],t["public"]+t["hidden"]))
            result.update(proposal=code,passed=passed,state="verified" if passed==result["checks"] else "incorrect")
        except (ValueError,TypeError,KeyError,SyntaxError,subprocess.TimeoutExpired,tokenize.TokenError) as e:result.update(state="invalid",reason=str(e))
    return result


