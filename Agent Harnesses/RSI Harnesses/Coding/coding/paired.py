"""Compact stock 27B path for a matched two-function contract."""
import json
import subprocess
from . import factory
from .repair import check,delta,verify,sha,REFUSAL,HERE
from .models import FLAGS,PINS,PROFILES
from .diagnostics import diagnose


def prompt(signatures,spec,feedback):
    return (f"Write pure JS bodies for {signatures}.\n{spec}\n"
            'Output JSON ["return ...;","return ...;"] only. No declarations of functions. '
            "Enforce each requirement on inputs and results. Use strict equality. "+feedback)


def witness(task,bodies,checks):
    key=next(k for k,v in checks.items() if not v)
    i,j=map(int,key.split(":"))
    unit=task["units"][i]
    values,want=unit["public"][j]
    request=dict(body=bodies[i],args=unit["args"],values=values)
    observed=json.loads(subprocess.check_output(
        ["node","--expose-internals","--max-old-space-size=96",str(HERE/"witness.mjs")],
        input=json.dumps(request).encode(),timeout=6,creationflags=FLAGS))
    case={"input":values,"want":want,**observed}
    return "Last failed check: "+json.dumps(case)+"\n"+diagnose(case)


def build(task,lane,folder):
    factory.validate(task)
    units=task["units"]
    if len(units)!=2:
        raise ValueError("Need exactly two functions")
    signatures=", ".join(f"{u['name']}({','.join(u['args'])})" for u in units)
    original=bodies=[u["body"] for u in units]
    public=check(task,bodies)
    profile="27b"
    events=[]
    feedback=""
    for _ in range(3):
        if all(public.values()):
            break
        request=prompt(signatures,task.get("spec") or " ".join(u["goal"] for u in units),feedback)
        if len(request.encode())>2600:
            raise ValueError("Context budget exceeded")
        lane.load(profile)
        raw=lane.request("/v1/chat/completions",dict(model=profile,temperature=0,seed=42,max_tokens=520,
            cache_prompt=False,reasoning_effort="medium",chat_template_kwargs={"enable_thinking":False},
            messages=[dict(role="user",content=request)]))
        choice=raw["choices"][0]
        text=choice["message"].get("content") or ""
        event=dict(unit=signatures,model=profile,usage=raw["usage"],pins=[PINS[p] for p in PROFILES[profile] if p],
                   prompt_sha=sha(request.encode()),reply_sha=sha(text.encode()))
        events.append(event)
        if REFUSAL.match(text.strip().replace("’","'")):
            event["result"]="refusal"
            if profile=="27b-alt":
                break
            profile="27b-alt"
            continue
        try:
            proposal=json.loads(text.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60"))
            if choice["finish_reason"]!="stop" or type(proposal)!=list or len(proposal)!=2 or any(
                    type(b)!=str or len(b)>570 for b in proposal):
                raise ValueError()
            tested=check(task,proposal)
        except (ValueError,subprocess.TimeoutExpired):
            feedback="Invalid response. Return exactly two strings inside one JSON array."
            event["result"]="invalid"
            continue
        fixed,lost=delta(public,tested)
        event.update(fixed=fixed,lost=lost)
        if fixed and not lost:
            event["result"]="accepted"
            bodies,public=proposal,tested
        else:
            event["result"]="regression" if lost else "no_gain"
        if not all(public.values()):
            feedback=witness(task,bodies,public)
    result=verify(task,bodies)
    repo=folder/"repo"
    repo.mkdir(parents=True,exist_ok=False)
    factory.git(repo,"init","-q","--template=")
    for name,text in factory.render(task,original).items():
        (repo/name).write_bytes(text.encode())
    factory.git(repo,"add","--all")
    factory.git(repo,"commit","-qm","Isolated baseline")
    files=factory.render(task,bodies)
    for name,text in files.items():
        (repo/name).write_bytes(text.encode())
    diff=factory.git(repo,"diff","--no-ext-diff","--no-textconv","HEAD")
    if not diff:
        result["unchanged"]=True
    return dict(bodies=bodies,events=events,result=result,
                hashes={k:sha(v.encode()) for k,v in files.items()}),diff
