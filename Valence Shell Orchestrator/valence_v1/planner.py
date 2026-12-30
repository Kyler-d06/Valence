"""Explicit compiler from advisory intent to reviewable registered local plans."""
import json,re
from pathlib import Path
import campaign as c,work_compiler
import intent_runtime as intent,repository_flow,deliverables,unattended

DENY=re.compile(r"(?i)\b(?:halt|abort|quit|cease|suspend|stop|cancel|don’t|can't|cannot|avoid|refuse|forbid|except|hold|disallow|discard|revoke|erase|transfer|purchase|contact|post|merge|share)\b")

def guard_text(q):
    """Guard policy sees directives, not path values in a complete Records contract."""
    import record_flow
    spec=record_flow.parse(q)
    if not spec:
        return q
    names=set(spec["inputs"]+spec["outputs"])
    chars=list(q)
    for span in spec["spans"]:
        if span["text"] in names or span in spec.get("guard_clauses",[]):
            chars[span["start"]:span["end"]]=" "*(span["end"]-span["start"])
    return "".join(chars)

def blocked(q):
    text=guard_text(q)
    return bool(intent.BLOCK.search(text) or DENY.search(text))


def unbound(q):
    """The legacy catalog must not discard a qualifier or retarget a specific file."""
    if re.search(r"(?i)\bwhile accepting legacy input\b",q):
        return "Legacy input compatibility needs a reader contract and old/new examples. A field copy alone cannot verify it."
    if re.match(r"(?i)^(?:combine |copy |plan stock |convert |(?:set|change|update) [\w-]+ from )",q) and re.search(r"(?i)\.(?:py|json|csv|html)\b",q):
        return "Unsupported or missing required detail. Choose an exact Records example and use distinct root-level file names."
    if q.lower().startswith(("workflow ","engineer {","search ","find evidence ","ideas ","brainstorm ")):
        return ""
    if re.search(r"(?i)\b(?:wait|later|until|once|after|when|while|before|afterwards|followed by|restarting|restart|shutdown|reboot|automatically|tomorrow|tonight)\b",q):
        return "I can preview a job now. I can’t bind that timing condition."
    if re.search(r"(?i)\b(?:excluding|exclude|apart from|other than|excepting|omit|leaving out|but not|restrict to|limited to)\b",q):
        return "I can’t verify that exclusion. Specify the allowed targets in a scoped workflow."
    if re.search(r"(?i)\b(?:that|this|those|these|other|previous|different)\s+(?:one|ones|job|task|repo|repository|project|file|folder|module|workspace|plan)\b",q):
        return "Choose the workspace and name the exact target, or select a number from Options."
    if re.search(r"(?i)(?:[a-z]:[\\/]|\\\\|(?:^|\s)(?:/|~[\\/]|\.{1,2}[\\/]))",q):
        return "Choose a registered workspace and use paths relative to that repository."
    if (not q.lower().startswith(("alias ","rename ","inspect project for ")) and
        re.search(r"(?i)(?:[\w.-]+[\\/][\w.-]+|\b[\w.-]+\.(?:pyi?|json|cfg|md|toml|js|html|txt|csv|ya?ml)\b)",q)):
        return "A project-wide workflow would drop your file constraint. Use Repair a function or Inspect project for a specific target."
    return ""


def routes(q,history,space,legacy):
    if blocked(q):return ["clarify"]
    import record_flow
    if record_flow.parse(q):return ["records"]
    if q.lower().startswith("workflow "):return ["mission"]
    if q.lower().startswith("engineer {"):return ["feature"]
    if unbound(q):return ["clarify"]
    if re.search(r"""['"\x60“”‘’]|(?:^|\s)>{1,3}\s|^quote\b|\b(?:quoted|said|example|maybe|possibly|if|but|or)\b""",q,re.I):
        return ["clarify"]
    if ("?" in q or re.match(r"(?i)^(can|could|what|where|when|why|how|would|should|is|are)\b",q)) and not q.lower().startswith(("search","find evidence","what next","what can you do")):
        return ["clarify"]
    if q.lower().startswith(("search ","find evidence ")):return ["search"]
    if q.lower().startswith(("ideas ","brainstorm ")):return ["ideas"]
    choice=re.fullmatch(r"(?:(?:pick|use|choose|go with|select) )?(?:option )?#?(\d{1,3})(?:\s*(?:and|,|\+)\s*#?(\d{1,3})(?:\s*(?:and|,|\+)\s*#?(\d{1,3}))?)?",q,re.I)
    if choice:
        selected=[intent.choose(n,history,space,legacy)[0] for n in choice.groups() if n]
        if "clarify" in selected or len(set(selected))!=len(selected):return ["clarify"]
        return selected
    import mission_intake
    if mission_intake.unbound_sequence(q):return ["clarify"]
    if re.search(r"\bthen\b",q,re.I):
        return ["mission"] if work_compiler.sequence(q) else ["clarify"]
    if re.search(r"(?:[;\n]|\b(?:and also|plus|also)\b)",q,re.I):
        return ["clarify"]
    if work_compiler.interpret(q):
        if re.search(r"\band\b",q,re.I) and not re.search(r"\band (?:show (?:the )?)?(?:test )?impact\b",q,re.I):
            return ["clarify"]
        return ["mission"]
    if deliverables.parse(q):return ["deliver"]
    if q.lower()=="scan and repair":return ["shift"]
    return intent.choose(q,history,space,legacy)

def compile_goal(s,q,route,repo,profile):
    if route not in ("deliver","system-review","reasoning-review","budget-review"):
        raise ValueError("That scheduler workflow requires a reviewed capability not active in this public release. Selected-file review is available separately.")
    if route=="records":return [work_compiler.compose(s,[work_compiler.node("records",q)],repo)]
    if route=="mission":return [work_compiler.compose(s,work_compiler.interpret(q),repo)]
    if route in ("map","imports"):
        return [repository_flow.plan(repo,"Map repository" if route=="map" else "Diagnose unresolved imports",scan=route=="map")]
    if route=="feature":
        spec=json.loads(q[q.index("{"):])
        if set(spec)=={"goal","specs","routing_scope","adaptive"} and spec["adaptive"] is True and isinstance(spec["goal"],str):
            return [repository_flow.plan(repo,spec["goal"],profile,spec["specs"],routing_scope=spec["routing_scope"],adaptive_mode=True)]
        if set(spec) not in ({"goal","specs"},{"goal","specs","routing_scope"}) or not spec["specs"] or not isinstance(spec["goal"],str):raise ValueError("Provide goal and specs")
        if "routing_scope" in spec and not isinstance(spec["routing_scope"],str):raise ValueError("Select an explicit routing scope")
        return [repository_flow.plan(repo,spec["goal"],profile,spec["specs"],routing_scope=spec.get("routing_scope"))]
    if route=="deliver":return [deliverables.plan(q)]
    if route=="cycle":
        plan=unattended.proposal({})
        plan["study"]=unattended.manifest(s)
        return [plan]
    if route in ("repair","shift"):
        c.f.compute.admit(s.root)
        candidates=c.options(s,repo)
        if not candidates:raise ValueError("No new compiler diagnostics in the bounded, clean Git sample.")
        return [c.e.plan(p) for score,p in candidates[:5 if route=="shift" else 1]]
    if route in ("performance","research","reuse"):
        return [{"performance":c.e.performance,"research":c.f.research,"reuse":lambda:c.e.consume(s)}[route]()]
    return [dict(version=1,**c.f.recipe(route))]

def acceptance(plan):
    if "acceptance" in plan:
        return plan["acceptance"] if isinstance(plan["acceptance"],str) else plan["acceptance"]["gate"]
    if plan["name"]=="repository":
        if len(plan["tasks"])==2:return "Recompute symbols, imports and skipped files from the pinned Git revision."
        if not plan["tasks"][-1]["params"]["specs"]:return "Static patches stay held until independent behavior tests are available."
        return "Pass every frozen example and regression. Change only the selected functions."
    return {"lookup-benchmark":"Match reference answers and improve median latency across five pairs.",
        "compiler-repair":"Clear warnings with identical AST and bytecode at three optimization levels.",
        "research-progress":"Verify outcomes for 27 read batches and all helper tests."}.get(plan["name"],
        "Replay each registered verifier against the pinned input and dependency receipts.")

def envelope(plan,q,seconds,priority):
    model=plan.get("model","CPU")
    count=len(plan["tasks"][-1]["params"].get("specs",[])) if model!="CPU" else 0
    if plan["tasks"][-1]["capability"]==repository_flow.adaptive.ACTION:
        pin,ram,vram=repository_flow.adaptive.policy(model)
    else:
        pin,ram,vram=(c.f.compute.inventory()[model]["pin"],7400,7000) if count else (None,2560,0)
    return dict(version="work/1",intent=intent.evidence(q),requirements=[acceptance(plan)],
        grant=dict(mode="review_copy",external=False,live_writes=False),
        budget=dict(seconds=seconds,priority=priority,calls=count*2,tokens=count*8192,
            ram_free_mib=ram,vram_free_mib=vram),
        request=dict(model=model,pin=pin),
        recovery=dict(interrupt_limit=2,retry="only declared steps",checkpoint="verified step"),
        evidence="pinned DAG and local replay")

def preview(plans,space,seconds):
    lines=[]
    for i,p in enumerate(plans,1):
        budget=p["contract"]["budget"]
        if spec:=p.get("mission",{}).get("spec"):
            lines.extend([spec["objective"],"Inputs • "+", ".join(spec["inputs"]),
                "Review outputs • "+", ".join(spec["outputs"]),
                "CPU · exact data contract · 0 calls · 0 tokens · base "+p["tasks"][0]["params"]["revision"][:12]])
        lines.extend([f"{i}. {p['objective']}"," → ".join(t["capability"] for t in p["tasks"]),
                      "Pass when • "+acceptance(p)])
        for t in p["tasks"]:
            if t["capability"]=="coding.routing_shadow.v1":
                if p["tasks"][-1]["capability"]==repository_flow.adaptive.ACTION:
                    if p["model"]=="femto":
                        lines.append("FEMTO Mini 1.0 26B explicit trial - "+repository_flow.adaptive.runtime.femto_trial.HOLD+". No inference or CPU fallback will be claimed.")
                    else:
                        lines.append("Adaptive repair · "+t["params"]["scope"]+" · shadow ranking only · CPU first · "+
                            ("deterministic only" if p["model"]=="CPU" else "manual fallback "+p["model"]+" · 384 then 1024 completion tokens on public failure"))
                else:lines.append("Routing shadow: "+t["params"]["scope"]+"; CPU only, no model dispatch")
            if t["capability"]!="coding.repository.v1":continue
            detail=t["params"]
            for spec in detail["specs"]:
                rule=spec.get("requirement")
                if not rule:continue
                title={"clamp":"clamp to 0 through capacity","lesser":"lesser of two integers",
                       "packs":"round up to whole packs","text":"strip whitespace then lowercase",
                       "rate":f"multiply by {rule.get('rate')} with minimum {rule.get('floor')}"}[rule["kind"]]
                lines.append(f"{spec['path']} · {spec['function']} · {title}")
                lines.append(f"Base {detail['revision'][:12]} · {len(spec['examples'])} examples · "
                    f"{len(spec['regressions'])} preserved · {len(spec['holdout'])} local checks · "
                    f"{spec.get('preparation','cold')} Git preparation")
        if p.get("model")=="femto":lines.append("FEMTO reviewed budget ceiling only; current trusted-runtime hold permits zero calls.")
        elif budget["calls"]:lines.append(f"{p['model']} · up to {budget['calls']} local calls · {budget['tokens']} tokens")
        if "mission" in p:lines.append("Review files • "+", ".join(p["mission"]["artifacts"]))
    if "study" in plans[0]:
        lines.append("Run up to four linked CPU studies. After buffer reuse, test batch sizing if a case regresses, then check dependency reachability and repeated reads. Save findings locally. Stop when the queue is empty.")
        lines.append(f"One shared {seconds}s deadline. The same study resumes existing evidence.")
        return "\n".join(lines)
    scope=space if any("revision" in t["params"] for p in plans for t in p["tasks"]) else "Pinned local inputs"
    lines.append(f"{scope} · {seconds}s per job · review copies only")
    if len(plans)>1:lines.append("Independent jobs. A hold on one job does not cancel the others.")
    return "\n".join(lines)
