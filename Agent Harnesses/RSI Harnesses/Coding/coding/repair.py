"""Typed issue -> one bounded function at a time -> independent composed checks."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time

from .models import Lane, FLAGS, PINS, PROFILES

HERE = Path(__file__).parent
TASKS = {}  # Private task/calibration records are not distributed.
DEFAULT = {"first":"9b","examples":2}
REFUSAL = re.compile(r"^(?:sorry[,! ]*|i(?:'m| am) sorry[,! ]*)?(?:i (?:cannot|can't|won't|will not|am unable to)|i must decline|i refuse)\b",re.I)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check(task, bodies, private=False):
    units = [{"args":u["args"],"tests":u["public"]+(u["hidden"] if private else [])}
             for u in task["units"]]
    payload = dict(units=units,bodies=bodies,chains=task["chains"] if private else [])
    p = subprocess.run(["node","--expose-internals","--max-old-space-size=96",str(HERE/"check.mjs")],
        input=json.dumps(payload).encode(), capture_output=True, timeout=8, creationflags=FLAGS)
    if p.returncode:
        raise ValueError("Unsupported syntax, runtime error or evaluator disagreement")
    return json.loads(p.stdout)


def extract(text,unit):
    text=text.strip()
    fenced=re.fullmatch(r"\x60{3}(?:js|javascript)?\s*([\s\S]+?)\s*\x60{3}",text)
    if fenced:
        text=fenced[1].strip()
    fn=re.fullmatch(r"(?:export\s+)?function\s+(\w+)\s*\(([^)]*)\)\s*\{([\s\S]*)\}\s*;?",text)
    if fn:
        if fn[1]!=unit["name"] or [a.strip() for a in fn[2].split(",")]!=unit["args"]:
            raise ValueError("Signature change")
        text=fn[3].strip()
    if not text or len(text)>2300 or "return" not in text:
        raise ValueError("Missing function body")
    return text


def source(u,body):
    return "export function "+u["name"]+"("+", ".join(u["args"])+") {\n"+body+"\n}\n"


def delta(before,after):
    if before.keys()!=after.keys():
        raise ValueError("Test identities changed")
    lost=[k for k in before if before[k] and not after[k]]
    fixed=[k for k in before if not before[k] and after[k]]
    return fixed,lost


def next_profile(profile,reason):
    if reason=="refusal" and not profile.endswith("-alt"):
        return profile+"-alt"
    if profile.startswith("9b"):
        return "27b"
    return None


def solve(task,lane,policy=None,force=False):
    policy=policy or DEFAULT
    bodies=[u["body"] for u in task["units"]]
    public=check(task,bodies)
    events=[]
    for i,u in enumerate(task["units"]):
        profile=policy["first"]
        feedback=""
        while profile:
            failing=[case for k,case in enumerate(u["public"]) if not public[f"{i}:{k}"]]
            if not failing and not force:
                break
            examples=(failing+u["public"])[:policy["examples"]]
            prompt=(u["goal"]+"\nCurrent code:\n"+source(u,bodies[i])+
                    "Input arguments and expected values: "+json.dumps(examples)+
                    "\nUse pure JS with let/const, comparisons, arithmetic, Math.min/max/ceil/floor/abs/round. "+
                    "No imports, I/O or helper calls. "+feedback)
            if policy.get("spec_first"):
                tests="\n".join(f"{u['name']}({', '.join(map(json.dumps,x))}) === {json.dumps(y)}"
                                for x,y in u["public"][:policy["examples"]])
                prompt=(f"Implement function {u['name']}({', '.join(u['args'])}) from scratch. "
                        f"{u['goal']}\nAll these checks must pass:\n{tests}\n"
                        "Consider rounding, sign and inclusive boundaries. Use simple JavaScript arithmetic "
                        "and Math functions. Return only code for inside the function.")
            start=time.monotonic()
            text,finish,usage=lane.ask(profile,prompt)
            event=dict(unit=u["name"],model=profile,usage=usage,finish=finish,
                       pins=[PINS[p] for p in PROFILES[profile] if p],
                       prompt_sha=sha(prompt.encode()),reply_sha=sha(text.encode()),
                       elapsed_ms=round((time.monotonic()-start)*1000))
            if finish=="length":
                reason="truncated"
            elif REFUSAL.match(text.strip().replace("’","'")):
                reason="refusal"
            else:
                try:
                    candidate=bodies.copy()
                    candidate[i]=extract(text,u)
                    if candidate==bodies:
                        reason="unchanged"
                    else:
                        tested=check(task,candidate)
                        fixed,lost=delta(public,tested)
                        event.update(fixed=fixed,lost=lost)
                        if lost:
                            reason="regression"
                        elif not fixed and not force:
                            reason="no_gain"
                        else:
                            public,bodies=tested,candidate
                            reason="accepted"
                except (ValueError,subprocess.TimeoutExpired):
                    reason="invalid"
            event.update(result=reason,passed=sum(public.values()))
            events.append(event)
            if reason=="accepted" and all(public[f"{i}:{k}"] for k in range(len(u["public"]))):
                break
            feedback="Previous attempt: "+reason+". Recheck boundary cases."
            profile=next_profile(profile,reason)
    return bodies,events


def verify(task,bodies):
    results=check(task,bodies,True)
    return dict(passed=sum(results.values()),total=len(results),failed=[k for k,v in results.items() if not v])
