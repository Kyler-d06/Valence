"""Valence owns admission, artifacts and decisions. Only fixed local jobs cross this bridge."""
import copy
import json
import sys
from pathlib import Path

import fixture as fx
import coding_controls as cc

ROOT = Path(__file__).resolve().parents[2]/"Agent Harnesses/RSI Harnesses/Coding"
sys.path.insert(0,str(ROOT))
from coding import evolution, factory, repair, models, paired, studio

VERIFIER = "coding.review/1"
CATALOG = ROOT/"var/catalog"
REGISTERED = {}


def refresh():
    """No automatic activation of unreviewed package catalogues in public release."""
    return None


refresh()


def task(profile):
    if profile in REGISTERED:
        return copy.deepcopy(REGISTERED[profile]["task"])
    if profile=="code_new":
        return json.loads((ROOT/"coding/health.json").read_text())
    if profile=="code_repair":
        return copy.deepcopy(repair.TASKS["shipping"])
    raise ValueError("Unregistered coding task")


def fingerprint(profile):
    if profile in REGISTERED:
        path=CATALOG/(profile+".json")
        if not path.is_file() or path.resolve()!=path or "code_"+fx.digest(path.read_bytes())!=profile:
            return "unavailable"
        if REGISTERED[profile]["mode"]=="studio":
            extra=fx.digest(Path(cc.__file__).read_bytes()) if "settings" in REGISTERED[profile]["task"] else ""
            return fx.digest((profile+studio.fingerprint()+extra).encode())
        if REGISTERED[profile]["mode"]=="pair":
            return fx.digest(profile.encode()+evolution.version().encode()+b"".join(
                (ROOT/"coding"/n).read_bytes() for n in ("paired.py","factory.py","diagnostics.py","witness.mjs")))
    return fx.digest(fx.canonical([task(profile),evolution.version(),evolution.active(),
                                 fx.digest((ROOT/"coding/factory.py").read_bytes())]).encode())


def step(profile,step,root,aid,contents,store):
    spec=task(profile)
    create=profile=="code_new" or REGISTERED.get(profile,{}).get("mode")=="create"
    folder=fx.folder_for(root,aid)
    if REGISTERED.get(profile,{}).get("mode")=="studio":
        if step=="plan":
            goals=[spec["prompt"],"Check staged files and replay acceptance cases","Inspect source hashes and diff"]
            store("plan",fx.canonical([dict(step=k,goal=v) for k,v in zip(fx.STEPS[1:],goals)]).encode())
        elif step=="execute":
            fx.checked(root,f"runs/{aid}/repo/logic.py")
            folder.mkdir(parents=True,exist_ok=True)
            lane=models.Lane()
            try:
                if "settings" in spec:cc.instrument(lane,spec["settings"],folder)
                report,diff=studio.prepare(spec,folder,lane)
            finally:
                lane.close()
            store("package",fx.canonical(report).encode())
            store("diff",diff)
        elif step=="verify":
            report=json.loads(contents["package"])
            passed,total=studio.verify(folder/"repo",report)
            lines=[f"{e['unit']} · {e['model']} · {e['result']} · {e['usage']['total_tokens']} tokens" for e in report["events"]]
            lines.append(f"CPU checks   {passed}/{total}   Local Python / Node")
            store("log",("\n".join(lines)+"\n").encode())
            return "pass" if total and passed==total and report["changed"] else "fail"
        elif step=="audit":
            return "clear" if contents["diff"] else "No effective change"
        return
    if step=="plan":
        goals=["Generate scoped modules" if create else "Repair failing functions",
               "Replay public, private and composed cases in two evaluators","Inspect the staged result"]
        store("plan",fx.canonical([dict(step=k,goal=v) for k,v in zip(fx.STEPS[1:],goals)]).encode())
    elif step=="execute":
        fx.checked(root,f"runs/{aid}/repo/index.mjs")
        folder.mkdir(parents=True,exist_ok=True)
        lane=models.Lane()
        try:
            if REGISTERED.get(profile,{}).get("mode")=="pair":
                report,diff=paired.build(spec,lane,folder)
            else:
                report,diff=factory.build(spec,lane,folder,evolution.POLICIES[evolution.active()],create)
        finally:
            lane.close()
        store("package",fx.canonical(report).encode())
        store("diff",diff)
        for name in report["hashes"]:
            store(name,(folder/"repo"/name).read_bytes())
    elif step=="verify":
        report=json.loads(contents["package"])
        passed=factory.replay(spec,folder,report)
        lines=[f"{e['unit']}   {e['model']}   {e['result']}   {e['usage']['total_tokens']} tokens" for e in report["events"]]
        result=report["result"]
        lines.append(f"CPU checks   {result['passed']}/{result['total']}   {VERIFIER}")
        store("log",("\n".join(lines)+"\n").encode())
        return "pass" if passed else "fail"
    elif step=="audit":
        return "clear" if contents["diff"] and not json.loads(contents["package"])["result"]["failed"] else "Inspect incomplete repair"
