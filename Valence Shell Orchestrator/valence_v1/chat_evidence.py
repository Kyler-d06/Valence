"""Read-only receipts for the conversational entry point."""
import hashlib, json, re
from pathlib import Path
import capacity, evidence_graph, work_compiler

def describe_system(s, db, space, topic):
    import discovery
    manifest = work_compiler.capability_manifest(s)
    recipes = work_compiler.RECIPES
    bindings = {name:{k:row[k] for k in ('inputs','outputs','verifier','permissions','source')}
                for name,row in manifest.items()}
    catalog = dict(source="Live capability registry",tools=bindings,workflows=recipes)
    # Explicitly distinguish registration and verified local activity.
    try:
        locations = len(discovery.grants(s.root,space))
    except (OSError,ValueError,TypeError):
        locations = 0
    examples = []
    for action,desc in [("coding.map.v1","map Python dependencies in a granted Git repo"),
                        ("git.records.v1","prepare a checked file conversion"),
                        ("analysis.measure.v1","analyze numbers"),("ops.confirm.v1","audit a sample project")]:
        if action in bindings:
            examples.append(desc)
    if topic=="limits":
        text=("I can read approved project metadata and discuss it here. Starting a job needs a reviewed plan. "
              "Changing inputs invalidates approval. A verified result can be staged only after separate review. "
              "I can't deploy it or send provider messages.")
    else:
        text=("I can "+", ".join(examples[:-1])+", and "+examples[-1]+". "
              "Tell me a project name and I can look for its documentation in approved locations. "
              f"{space} has {locations} discovery grants.\n"
              f"{len(bindings)} registered local tools support {len(recipes)} workflows. "
              "I preview changes before you start them and check results before calling them verified. "
              "Registration alone doesn't establish testing or deployment.")
    return text,[catalog]

def model_report(s,db):
    import adaptive, pilot_evidence, femto_trial
    readings=adaptive.runtime.meters()
    scores=pilot_evidence.scores()
    selected=capacity.choose("intent",scores)
    history=adaptive.experience(s,db)
    rankings={scope:adaptive.rank(scope,readings,history) for scope in sorted(adaptive.routing.SCOPES)}
    files=[name for name,row in capacity.inventory().items() if row['present']]
    auto=selected or "held for insufficient validation"
    import escalation
    cpu="present, checked on each use" if (escalation.HOME/"jev.exe").is_file() else "unavailable"
    return (f"Bonsai files found locally: {', '.join(files) or 'none'}. Auto Bonsai intent inference is {auto}. "
            f"JevOS CPU intent advice is {cpu}. "
            f"Memory now: {readings['ram']} MiB RAM and {readings['vram']} MiB VRAM free. "
            "Advice needs 7,400 MiB RAM and 7,000 MiB VRAM plus the runtime checks. "
            "Neutrino-2 is restricted to explicit adaptive repair. FEMTO is held. "
            "Repair rankings include measured latency and are advisory only.",
            [dict(source="Runtime admission",meters=readings,files=files,intent=list(scores.values()),
                  adaptive=rankings,femto=femto_trial.status())])

def lessons(s,db,scope):
    import transfer_student,learning
    checked=[]
    for family in learning.GOALS:
        try:
            key,_=learning.retrieve(db,family)
            checked.append(dict(family=family,lesson=key))
        except ValueError:
            continue
    for row in db.execute("select distinct json_extract(body,'$.goal') from facts where kind='manifest_lesson' and json_valid(body) limit 10"):
        try:
            key,body=transfer_student.lookup(s,row[0])
            checked.append(dict(family=body["capability"],lesson=key))
        except (ValueError,TypeError,KeyError):
            continue
    feedback=dict(db.execute("select category,count(*) from dialogue_events where thread=? and workspace=? group by category",
                             (s.thread,scope)))
    return ("Corrections guide this conversation. I keep unresolved intent hashes for review. "
            "A reusable skill needs approved examples, source checks and transfer testing on fresh inputs. "
            f"I found {len(checked)} current lesson candidates. None is promoted by this conversation.",
            [dict(source="Teaching ledger",checked=checked,observations=feedback)])

def search(q):
    terms=list(dict.fromkeys(x for x in re.findall(r"[\w]{3,}",q.lower())
                            if x not in "find search evidence notes local about for the what does say knowledge".split()))[:6]
    if not terms:
        return "Which topic should I look for in local notes?", []
    try:
        rows,_=evidence_graph.fresh_search(capacity.BASE/"Knowledge"," ".join(terms))
    except (ValueError,OSError):
        return "Knowledge changed or exceeded its snapshot budget. Retry with a stable source set.",[]
    hits=[]
    claims=[]
    for row in rows:
        text=row['excerpt'].replace("[","").replace("]","")
        if not set(terms)<=set(re.findall(r"\w+",text.lower())):
            continue
        lines=re.split(r"(?<=[.!?])\s+|\n",text)
        claim=max(lines,key=lambda line:sum(term in line.lower() for term in terms)).strip(" #…-")
        if len(claim)<10:continue
        hits.append(dict(source=row['note'],sha=row['sha'],status="historical"))
        claims.append(claim[:230])
    if not hits:
        return "No matching evidence for all of those terms in the current local notes.",[]
    negative=[bool(re.search(r"\b(no|not|never|failed|held|rejected)\b",x,re.I)) for x in claims]
    warning="The notes may disagree. Check the cited versions." if len(set(negative))>1 else "Historical evidence only. Check a live receipt before relying on it."
    return f"{len(hits)} notes mention {' and '.join(terms)}. {hits[0]['source']} reports “{claims[0]}”. {warning}",hits

def job_answer(s,db,job,topic,inspect,*,metrics=(),status=False):
    info=inspect(db,s,job)
    verified=bool(info['independent_replay'])
    receipts=[dict(source="Job "+job[:10],job=job,state=info['state'],
                   revision=info["timeline"]["revision"],replay=verified)]
    if not verified:
        tip={"queued":"Watch the queue or pause the job.", "pressure":"Wait for resources and review the same job.",
             "paused":"Review the existing job before resuming it.",
             "review":"Check the review checkpoint and source pins before approving."}.get(
                  info["state"],"Review the job inputs and execution checkpoint.")
        return f"Job {job[:10]} is {info['state']}. There is no current independently replayed result. {tip}",receipts,False
    receipts[0].update(reason=info['reason'],artifacts=info['artifacts'],seals=[r["seal"] for r in info["attempts"]])
    if metrics:
        from x_chat_evidence import render_metrics
        return render_metrics(metrics,info),receipts,True
    if status:
        return f"The current job is {info['state']}. Its result passed local replay. No new job started.",receipts,True
    next_step=db.execute("select next_goal from outcomes where job=?",(job,)).fetchone()
    for r in info["attempts"]:
        if r["step"]=="replay" and "lessons" in info["plan"]:
            result=r["result"]["receipt"]["result"]
            if result["status"]!="review":
                return "Lesson held. Check the input counts.", receipts,False
            info["notes"].append("Precision "+str(result["precision"])+", recall "+str(result["recall"]))
    prefix=f"Verified by local replay · {job[:10]}. "
    if topic=="measure":
        checks=[note for note in info["notes"] if "previously" in note]
        return prefix+(" ".join(checks) or "There is no paired baseline for this job. A measured improvement needs the same test on both versions."),receipts,True
    if topic=="next":
        return prefix+"Review the output. "+(next_step[0] if next_step else "Check it against an independent fixture."),receipts,True
    details=(info["document"] or "\n".join(info["notes"]) or info['plan']['objective'])[:650]
    return prefix+details+"\nReview only. No live changes.",receipts,True
