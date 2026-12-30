"""Language-aware editing and bounded, test-directed model turns."""
import ast
import json
from pathlib import Path
import re
import subprocess
import sys
from .models import FLAGS, PINS, PROFILES
from .repair import REFUSAL, next_profile
from .snapshot import digest,plain
from .contracts import validate_cases,observed_types

HERE=Path(__file__).parent


def child(language,payload):
    cmd=([sys.executable,"-I","-S","-B",str(HERE/"pycheck.py")] if language=="python" else
         ["node","--expose-internals","--max-old-space-size=96",str(HERE/"native.mjs")])
    p=subprocess.run(cmd,input=json.dumps(payload).encode(),capture_output=True,
                     timeout=6,creationflags=FLAGS)
    if p.returncode or len(p.stdout)>1_048_576:
        raise ValueError("Syntax, signature or operation outside the pure-function profile")
    return json.loads(p.stdout)


def locate(code,name,language):
    if language=="javascript":
        return child(language,dict(code=code,name=name))
    nodes=[n for n in ast.parse(code).body if isinstance(n,ast.FunctionDef) and n.name==name]
    if len(nodes)!=1 or nodes[0].decorator_list:
        raise ValueError("Expected one top-level function")
    fn=nodes[0]
    lines=code.splitlines(keepends=True)
    start=sum(map(len,lines[:fn.lineno-1]))
    source=ast.get_source_segment(code,fn)
    return dict(start=start,end=start+len(source),source=source,args=[a.arg for a in fn.args.args])


def assess(item,language,name,cases):
    rows=child(language,dict(code=item["source"],name=name,inputs=[c[0] for c in cases]))
    def match(x,y):
        if type(x) in (int,float) and type(y) in (int,float):
            return x==y
        return json.dumps(x,sort_keys=True)==json.dumps(y,sort_keys=True)
    return ["value" in r and match(r["value"],c[1]) for r,c in zip(rows,cases,strict=True)]


def answer(lane,model,instruction,text,limit=1100,schema=None):
    if len(text.encode())+len(instruction.encode())>2600:
        raise ValueError("Reduce task scope to fit the 4K context")
    lane.load(model)
    params=dict(model=model,temperature=0,seed=42,max_tokens=limit,cache_prompt=False,
        chat_template_kwargs={"enable_thinking":False},reasoning_effort="none",
        messages=[dict(role="system",content=instruction),dict(role="user",content=text)])
    if schema:
        params["response_format"]=dict(type="json_schema",json_schema=dict(name="plan",strict=True,schema=schema))
    response=lane.request("/v1/chat/completions",params)
    choice=response["choices"][0]
    output=(choice["message"].get("content") or "").strip()
    status="truncated" if choice["finish_reason"]!="stop" else "refusal" if REFUSAL.match(output.replace("’","'")) else "proposed"
    event=dict(model=model,result=status,usage=response["usage"],prompt_sha=digest(json.dumps(params).encode()),
               reply_sha=digest(output.encode()),pins=[PINS[p] for p in PROFILES[model] if p])
    output=re.sub(r"^\x60{3}\w*\s*|\s*\x60{3}$","",output).strip()
    return output,event


def repair(root,job,lane):
    path=plain(root,job["file"])
    raw=path.read_bytes()
    code=raw.decode("utf-8")
    language={".js":"javascript",".mjs":"javascript",".cjs":"javascript",".py":"python"}[path.suffix]
    name=job["symbol"]
    old=locate(code,name,language)
    cases=job["tests"]
    validate_cases(cases,len(old["args"]))
    # Holdouts are independently checked for contradictory data, never sent to the coder.
    validate_cases(cases+job.get("holdout",[]),len(old["args"]),maximum=128)
    types=observed_types(old["args"],cases)
    try:
        initial=assess(old,language,name,cases)
    except ValueError:
        if not job.get("new"):
            raise
        initial=[False]*len(cases)
    events=[]
    model=job.get("first","9b")
    feedback=""
    retried=False
    instruction=f"Output only a complete {language} function named {name} with identical parameters. No markdown, imports, external calls or other code."
    if old.get("arrow"):
        instruction+=" Output ONLY the arrow expression, e.g. x => x + 1, no declaration or semicolon."
    prompt=job["goal"]+"\nObserved argument types: "+types+" (based on public examples).\n"+old["source"]+"\nExamples [arguments, expected]: "+json.dumps(cases[:3],separators=(",",":"))
    while model and (not all(initial) or job.get("new")):
        text,event=answer(lane,model,instruction,prompt+feedback)
        event["unit"]=name
        event["proposal"]=text
        events.append(event)
        if event["result"]=="proposed":
            try:
                if old.get("arrow"):
                    text=text.removesuffix(";")
                    text=re.sub(r"^(const|let|var)\s+"+re.escape(name)+r"\s*=\s*","",text)
                    wrapped=f"const {name} = {text};"
                else:
                    wrapped=text
                item=locate(wrapped,name,language)
                if item["args"]!=old["args"] or item["source"]!=text or bool(item.get("arrow"))!=bool(old.get("arrow")):
                    raise ValueError("Signature changed")
                passed=assess(item,language,name,cases)
                event["passed"]=sum(passed)
                if all(passed):
                    if b"\r\n" in raw:
                        text=text.replace("\r\n","\n").replace("\n","\r\n")
                    updated=code[:old["start"]]+text+code[old["end"]:]
                    locate(updated,name,language)
                    path.write_bytes(updated.encode())
                    event["result"]="accepted"
                    break
                event["result"]="regression" if any(a and not b for a,b in zip(initial,passed)) else "incomplete"
                feedback="\nRecheck this failing example: "+json.dumps(cases[passed.index(False)])
                if not retried and model=="27b" and len(text)<900:
                    retried=True
                    prompt=job["goal"]+"\nObserved argument types: "+types+"\nPrevious proposal:\n"+text
                    feedback+="\nFix this failure. Preserve all other working behavior."
                    continue
            except (SyntaxError,ValueError,subprocess.TimeoutExpired):
                event["result"]="invalid"
                feedback="\nUse the exact syntax and parameter list of the original function."
        model=next_profile(model,event["result"])
    final=assess(locate(path.read_bytes().decode(),name,language),language,name,cases)
    return dict(file=job["file"],symbol=name,events=events,before=sum(initial),after=sum(final),
                total=len(cases),base=digest(raw),artifact=digest(path.read_bytes()))
