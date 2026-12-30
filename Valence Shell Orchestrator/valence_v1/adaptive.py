"""Adaptive integer repair. Public observations can rank shadows, never authorize inference."""
import ast
from contextlib import closing, ExitStack
import hashlib
import json
import time

import boundary
import local_runtime as runtime
import repair_routing as routing
from engineering import digest, write_once
from coding import workshop
import repository_audit as oracle

ACTION = "coding.adaptive.v1"

# Load durations from the two repairfast Results/results.json receipts pinned
# in repair-routing-evidence.json. No target code or evaluation data imported.
COLD_SECONDS = {
    "cc89c1215b3e6298801272251a98a46daeea10ebd31e75800011d44cfd1e36f2": (21.707,),
    "055d417ddb6b451414c6fc7d352e9b351854f1430cf0149a1b9eb402436a836b": (68.313,58.132),
}


def policy(model):
    if model == "CPU":
        return None, 2560, 0
    return runtime.PINS[model], *runtime.FLOORS[model]


def enforce(plan):
    tasks = plan["tasks"]
    if not any(t["capability"] == ACTION for t in tasks):
        return
    if "contract" not in plan or [t["id"] for t in tasks] != ["knowledge","map","freeze","routing","implementation"]:
        raise ValueError("Adaptive repair requires a reviewed contract")
    last = tasks[-1]
    p = last["params"]
    scope = p["scope"]
    routing.advise(scope)
    base = {k:v for k,v in p.items() if k != "scope"}
    from flows import step
    expected = [step("knowledge","knowledge.search",params={"query":p["query"]}),
                step("map","coding.map.v1",params=base),
                step("freeze","designer.acceptance.v1",["map","knowledge"],base),
                step("routing","coding.routing_shadow.v1",["freeze"],{"scope":scope}),
                step("implementation",ACTION,["map","freeze","routing"],p)]
    if (tasks != expected or plan["model"] != p["model"] or p["model"] not in ("CPU", *runtime.PINS)
            or not 1 <= len(p["specs"]) <= 4 or any(set(x) != {"path","function","examples","regressions","holdout"}
            or not x["regressions"] or not x["holdout"] or not 2 <= len(x["examples"]) <= 32 for x in p["specs"])):
        raise ValueError("Unsupported adaptive mission")


def rank(scope, values, history, resident=None):
    advice = routing.advise(scope)
    raw = routing.EVIDENCE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != routing.SHA:
        raise ValueError("Stale routing evidence")
    evidence = json.loads(raw)
    scores = evidence["groups"][scope]["scores"]
    rows = []
    for model in runtime.CALIBRATED_PROFILES:
        prior = scores[model+"-quick"]["calibration"]
        observations = [r for r in history if r["model"] == model and r["scope"] == scope]
        n = prior["n"] + len(observations)
        rate = (prior["verified"] + sum(r["passed"] for r in observations))/n
        seconds = (prior["seconds"] + sum(r["seconds"] for r in observations))/n
        loads = [r["load"] for r in observations if r["load"]]
        if not loads:
            loads = COLD_SECONDS[evidence["receipt_sha"][model]]
        cold = sum(loads)/len(loads)
        switch = 0 if resident == model else cold
        reason = runtime.shortage(model, values, resident == model)
        if (resident or values.get("busy")) and resident != model:
            reason = "GPU lease occupied"
        rows.append(dict(model=model, rate=rate, n=n, seconds=seconds, switch=switch,
                         hold=reason, score=rate-(seconds+switch)/120))
    eligible = [r for r in rows if not r["hold"]]
    winner = max(eligible, key=lambda r:r["score"])["model"] if eligible else None
    return dict(shadow=winner, scores=rows, resident=resident, promoted=False, evidence=advice["evidence_sha"],
                reason="Public calibration and replay per family, minus latency and switching cost. Independent validation pending.")


def evaluate(source, examples, answer):
    try:
        if type(answer) != str or not answer or len(answer) > 1500:
            raise ValueError("Expression size")
        fn = ast.parse(source).body[0]
        fn.body[0].value = ast.parse(answer, mode="eval").body
        replacement = ast.unparse(fn)
        checks = oracle.integer_contract.evaluate(replacement, examples)
        if all(checks):
            return replacement, ""
        return None, "Failed public rows " + str([i for i,ok in enumerate(checks) if not ok])
    except (ValueError, SyntaxError, RecursionError, OverflowError, TypeError):
        return None, "Invalid bounded expression"


def public_prompt(p, spec, source, diagnosis):
    args,_ = oracle.integer_contract.parse(source)
    # Construct from a strict public allowlist. Never serialize the full plan or spec.
    prompt = json.dumps(dict(goal=p["query"], path=spec["path"], function=spec["function"],
                             arguments=args, original_source=source,
                             examples=spec["examples"], diagnosis=diagnosis))
    if len(prompt.encode()) > runtime.PROMPT_BYTES:
        raise ValueError("Public goal/source/examples exceed context bound; narrow the request")
    return prompt


def replay_events(p, events):
    """Re-grade only public examples. Never read job acceptance or hidden failure signals."""
    if p["model"] == runtime.femto_trial.PROFILE and events:
        raise ValueError("FEMTO runtime is held; no model trace admitted")
    seen = {}
    for event in events:
        i = event["target"]
        spec = p["specs"][i]
        source = event["source"]
        model = p["model"]
        depth = event["depth"]
        if (model not in runtime.PINS or event["model"] != model or event["pin"] != runtime.PINS[model]
                or type(i) != int or i < 0 or type(depth) != int or depth not in (0,1)
                or event["limit"] != runtime.LIMITS[depth] or event["cost"] != 0
                or any(type(event[k]) not in (int,float) or not 0 <= event[k] <= 130 for k in ("seconds","load"))):
            raise ValueError("Invalid model trace")
        runtime.unpack(dict(usage=event["usage"],choices=[dict(message=dict(content=""),finish_reason="stop")]),event["limit"])
        key = digest([p["query"],spec["path"],source,spec["examples"]])
        old = seen.get(key)
        if depth != int(old is not None) or old and old["passed"]:
            raise ValueError("Unauthorized retry")
        if "prompt_sha" in event:
            expected = public_prompt(p,spec,source,old["feedback"] if old else "")
            if event["prompt_sha"] != digest(expected):
                raise ValueError("Public prompt mismatch")
        candidate, feedback = evaluate(source,spec["examples"],event["answer"])
        if feedback != event["feedback"]:
            raise ValueError("Public replay mismatch")
        seen[key] = dict(model=model,scope=p["scope"],passed=bool(candidate),
                         seconds=event["seconds"]+(old["seconds"] if old else 0),
                         load=old["load"] if old else event["load"],feedback=feedback)
    return seen


def experience(s, db):
    records = {}
    for row in db.execute("select * from jobs where plan like ? order by created desc limit 40", ("%"+ACTION+"%",)):
        try:
            if not 0 <= time.time()-row["created"] <= 30*86400:
                continue
            _, runs = s.read(db,row["id"])
            plan, out, _, _ = s.audit(row,runs)
            if plan["tasks"][-1]["capability"] != ACTION or not out.get("implementation",{}).get("calls"):
                continue
            p = plan["tasks"][-1]["params"]
            check_sources(p,out["implementation"]["calls"])
            for key, item in replay_events(p,out["implementation"]["calls"]).items():
                records.setdefault((item["model"],key),item)
        except (ValueError, KeyError, TypeError, OSError, IndexError):
            continue
    return list(records.values())


def solve(p, before, ctx, events, exploration):
    import campaign
    from repository_flow import search_edits
    guard = ctx["guard"]
    model = p["model"]
    scope = p["scope"]
    guard()
    runtime.require_admitted(model)  # Trial hold before CPU fallback or model startup.
    if ctx["parents"]["routing"] != routing.advise(scope):
        raise ValueError("Untrusted route")
    s = campaign.coordinator(ctx["root"])
    with closing(s.connect()) as db:
        history = experience(s,db)
    values = runtime.meters()
    choice = rank(scope,values,history)
    exploration.append(dict(function=scope,strategy="shadow",hypothesis=choice["reason"],
                            decision=choice,resources=values,requested=model))
    after = before.copy()
    pending = []
    for i,spec in enumerate(p["specs"]):
        public = {k:spec[k] for k in ("path","function","examples")}
        try:
            after = search_edits(after,[public],guard,exploration)
        except ValueError as exc:
            if not str(exc).startswith("Public search exhausted"):
                raise
            pending.append((i,public))
    if pending and model == "CPU":
        raise ValueError("Public search exhausted. Deterministic-only mode")
    with ExitStack() as stack:
        ask = None
        for i,spec in pending:
            path = spec["path"]
            text = after[path].decode()
            item = workshop.locate(text,spec["function"],"python")
            source = item["source"]
            feedback = ""
            for depth in range(2):
                guard()
                prompt = public_prompt(p,spec,source,feedback)
                base = ctx["root"]/"adaptive"/ctx["job"]/f"{i}-{depth}"
                ticket = boundary.destination(ctx["root"],base.with_suffix(".reserved"))
                checkpoint = boundary.destination(ctx["root"],base.with_suffix(".json"))
                if ticket.exists():
                    if not checkpoint.is_file():
                        raise ValueError("Interrupted inference. Unknown usage, no automatic replay")
                    event = json.loads(checkpoint.read_bytes())
                    if (ticket.read_text() != digest([ctx["job"],model,prompt,depth]) or event["source"] != source
                            or event["target"] != i or event["depth"] != depth
                            or event.get("prompt_sha") != digest(prompt)):
                        raise ValueError("Checkpoint mismatch")
                    answer = event["answer"]
                else:
                    if ask is None:
                        ask = stack.enter_context(runtime.session(model,guard))
                    guard()
                    ticket.parent.mkdir(parents=True,exist_ok=True)
                    with ticket.open("x") as f:
                        f.write(digest([ctx["job"],model,prompt,depth]))
                    answer,event = ask(prompt,depth)
                    event.update(target=i,source=source,answer=answer[:1501],prompt_sha=digest(prompt),
                                 resident_ranking=rank(scope,event["resources"],history,model))
                    event["feedback"] = evaluate(source,spec["examples"],answer)[1]
                    write_once(checkpoint,json.dumps(event,allow_nan=False).encode())
                events.append(event)
                replay_events(p,events)
                candidate,feedback = evaluate(source,spec["examples"],answer)
                if candidate:
                    after[path] = (text[:item["start"]]+candidate+text[item["end"]:]).encode()
                    break
            else:
                raise ValueError("Two public attempts exhausted on "+spec["function"])
    return after


def check_sources(p,events):
    from repository_flow import snapshot
    if events:
        before = snapshot(p)
        for event in events:
            spec = p["specs"][event["target"]]
            if workshop.locate(before[spec["path"]].decode(),spec["function"],"python")["source"] != event["source"]:
                raise ValueError("Public source changed")


def verify(p,r,ctx):
    from repository_flow import verify as review
    if p["model"] == runtime.femto_trial.PROFILE:
        return False  # Held trial cannot produce a review-ready result.
    replay_events(p,r["calls"])
    if r["tokens"] != sum(e["usage"]["total_tokens"] for e in r["calls"]):
        return False
    check_sources(p,r["calls"])
    return review(p,r,ctx)
