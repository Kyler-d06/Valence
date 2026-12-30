"""A dialogue decision is advice or input to the existing compiler, never authority."""
import dialogue_language as language
import x_chat_evidence as grounded
import json, re, time, zipfile
import boundary, capacity, discovery, chat_evidence as facts
from chat_evidence import search
from goal_engine import digest

def settings(db,s):
    row=db.execute("select settings from conversations where id=?",(getattr(s,"thread","main"),)).fetchone()
    return json.loads(row[0]) if row else dict(db.execute("select name,value from settings"))

def context(history,scope):
    if not history:return {}
    last=history[-1]
    frame=last["meta"].get("frame",{})
    if last["meta"].get("workspace_id")!=scope or not 0<=time.time()-frame.get("since",0)<600:
        return {}
    return frame.copy()

def safe_history(history,scope,thread="main"):
    import ordinary_advice_prompt
    items=[]
    for turn in reversed(history[-6:]):
        m=turn["meta"]
        if (not 0<=time.time()-turn["at"]<600 or m.get("workspace_id")!=scope
                or m.get("thread","main")!=thread):
            break
        if m.get("plans"):
            items.append(dict(role="assistant",text="A local review plan was discussed. Its private inputs are withheld."))
            break
        if (m.get("evidence") or m.get("frame",{}).get("paused") or m.get("frame",{}).get("project")
                or m.get("frame",{}).get("repair") or not ordinary_advice_prompt.history_allowed(turn.get("text"))
                or turn.get("role") not in ("user","assistant")):
            break
        items.append(dict(role=turn["role"],text=turn["text"]))
    return items[::-1]


def record(db,s,m):
    category=("correction" if m.get("correction") or m["resolution"]=="correct" else
              "verified" if m.get("verified") else "unresolved" if m.get("unresolved") else None)
    if not category:return
    with db:
        db.execute("insert into dialogue_events values(?,?,?,?,?)",
            (s.thread,m['workspace_id'],category,digest([m.get("message"),m.get("resolution"),m.get("frame")]),time.time()))
        db.execute("delete from dialogue_events where rowid in (select rowid from dialogue_events order by rowid desc limit -1 offset 500)")

def canonical(q,planner,compose=True):
    import auto_routing, work_compiler as wc, operations
    normal=auto_routing.normalize(q,planner)
    # Search is not a note query when it unambiguously asks about Valence itself
    # or names a local project to discover. Preserve the exact named subject.
    if q.casefold().startswith("search ") and not planner.blocked(q):
        rest=q[7:]
        if language.system_topic(language.normalize(rest).casefold()) or language.target(language.normalize(rest),None):
            if language.system_topic(language.normalize(rest).casefold()) or re.search(r"(?i)\b(?:project|repo|archive|folder|zip|files|downloads|workspace)\b",rest):
                return rest

    if re.fullmatch(r"(?:please |(?:can|could|would) you (?:please )?)analy[sz]e [-0-9., ]+[?]?",q,re.I):
        normal="Analyze "+re.split(r"analy[sz]e ",q,flags=re.I)[1].removesuffix("?")
    # A named archive or explicit project is a discovery target, never a note query.
    if (q.casefold().startswith("search for ") and not planner.blocked(q)
            and (candidate:=language.target(language.normalize(q),None))
            and (candidate.medium or re.search(r"\b(?:repo|repository|project|archive|folder|zip)\b",q,re.I))):
        return "Find "+q[len("search for "):]
    if normal!=q or planner.blocked(q) or q.lower().startswith(("engineer ","workflow ","search ")):
        return normal
    if repair:=repair_request(q):
        return "Engineer "+json.dumps(repair)
    # Explicit CPU retains its existing native composition and recipe semantics.
    # The shared front door above normalizes only exact, whole requests.
    if not compose:return q
    # Compose only full, typed clauses. Unsupported modifiers go back to normal admission.
    pieces=re.split(r" (then if successful|in parallel with|and then|then) ",q.rstrip("?.").lower())
    titles={label.lower():key for key,label in wc.RECIPES.items()}
    titles.update({"check the reasoning":"reasoning","reasoning review":"reasoning",
                   "map repository and test impact":"impact","review the repair evidence":"audit"})
    if len(pieces)>11:return q
    nodes=[]
    for i,part in enumerate(pieces[::2]):
        part=auto_routing.normalize(part,planner).lower()
        if part in titles:
            name=titles[part]
            arg="exchange 41" if name in operations.RECIPES else "tests" if name=="impact" else ""
            if name not in {"reasoning","estimator","research","audit","interruption","residual","impact",*operations.RECIPES}:
                return q
        elif match:=re.fullmatch(r"analyze ([-.,\d ]+)",part):
            name,arg="data",match[1]
        else:return q
        link=pieces[i*2-1] if i else ""
        nodes.append(wc.node(name,arg,-1 if link=="in parallel with" else i-1,
                             "passed" if link=="then if successful" else "always"))
    if len(nodes)>1 or nodes[0]["recipe"] in (*operations.RECIPES,"impact"):
        return "Workflow "+json.dumps(nodes)
    return q

def suspend(frame):
    """Persist a bounded read-only focus across interruptions. No requests or draft tokens."""
    anchor = frame.get("paused", frame)
    if not (anchor.get("project") or anchor.get("jobs") or anchor.get("preview")):
        return {}
    depth = frame.get("interruptions",0)+1
    if depth>4:
        return {}
    allowed = ("project","jobs","objective","approach","trial","since","medium","preview","project_history")
    return dict(paused={k:anchor[k] for k in allowed if k in anchor},
                interruptions=depth,since=anchor["since"])


def interrupted(meta,frame):
    if meta["resolution"] in ("search","ideas","clarify","advice") and "frame" not in meta:
        meta["frame"]=suspend(frame)
    if meta.get("unresolved"):
        meta.setdefault("frame",{}).setdefault("since",time.time())


def overview(item, text):
    first=item["sources"][0]
    if re.search(r"\b(?:briefly|one (?:line|sentence)|short|in brief)\b",text):
        return item["name"]+" · "+item["summary"]
    body=discovery.describe(item)
    examples=", ".join(k+" — "+v for k,v in first["examples"].items())
    if examples:body+="\nExamples from the inventory include "+examples+"."
    if first.get("version_labels"):body+=" Filename version labels include "+", ".join(first["version_labels"])+"."
    return body


def options(item):
    first=item["sources"][0]
    tool=first["examples"].get("tooling")
    detail=" Check the requirements listed in "+tool+" separately." if tool else ""
    return ["Review its documentation and write a compatibility checklist."+detail,
            "Test the documented requirements against a separate synthetic example, without copying code."]


def respond(s,db,q,original,space,frame,inspect,planner):
    import record_flow, improvement_dialogue, education_dialogue
    clean=language.normalize(q)
    text=clean.casefold()
    def matches(pattern):return re.fullmatch(pattern,text)
    def answer(kind,body,evidence=None,**extra):
        if kind in ("models","capabilities","limits","learning","discuss"):
            paused=suspend(frame)
            if paused or frame.get("paused"):
                if frame.get("topic"):paused["topic"]=frame["topic"]
                frame.clear()
                frame.update(paused)
        frame.setdefault("since",time.time())
        return body,dict(resolution=kind,unresolved=kind=="clarify",evidence=evidence or [],
            frame=frame,message=digest(original),confidence="low" if kind=="clarify" else "high",
            explanation=("Bound to current local evidence." if evidence else "Read-only conversational response. No job started."),**extra)
    scope=digest([space,boundary.spaces(s.root)[space]])
    if re.search(r"(?i)(?:[a-z]:[\\/]|\\\\|(?:^|\s)[~/]|\.\.[\\/])",q):
        frame.clear()
        return answer("hold","No file access was authorized. Use an approved workspace and a project name.")
    focus=frame.get("paused",frame)
    blocked_original=planner.blocked(original) or language.prohibited(language.normalize(original).casefold())
    if not blocked_original:
        if advice:=improvement_dialogue.advise(s,db,space,original,frame):
            return advice
    if not blocked_original and (q.lower().startswith(("workflow ","engineer {","search ","find evidence ","ideas ","brainstorm ")) or record_flow.parse(q)):
        return
    if matches(r"what (?:can't|cannot|can not) you do(?: here| locally)?"):
        return answer("limits",*facts.describe_system(s,db,space,"limits"))
    policy_question=matches(r"(?:does|will|can|do) (?:you|valence) (?:ever )?(?:automatically )?(?:send|upload|share|transfer) (?:messages?|data|anything|files|on its own|automatically)")
    if policy_question:
        return answer("limits","This release stays local. It does not send messages or upload files to external services.")
    from discourse_reference import contrast_subjects
    contrast=contrast_subjects(clean)
    if contrast and contrast!=contrast_subjects(language.normalize(original)):contrast=None
    # The exact closed read-only contrast grammar treats "not" as the
    # separation between two subjects, not as an execution instruction.
    guarded=" ".join(contrast) if contrast else q
    if ((blocked_original and not contrast) or language.prohibited(language.normalize(original).casefold())
            or planner.blocked(guarded) or language.prohibited(text)):
        frame.clear()
        body="I cleared the pending preview. No new action was authorized. Use the job controls to pause or cancel running work."
        if re.search(r"\b(?:upload|send)\b",text):
            body+=" This local release does not send or upload data."
        if re.search(r"teacher|recording",text):body+=" Only approved teaching packs can enter transfer review."
        if re.search(r"archive|zip|installer",text):body+=" Archive discovery is read-only."
        return answer("hold",body)
    if terms:=education_dialogue.concept(original):
        return answer("discuss",education_dialogue.describe(terms))
    focus=frame.get("paused",frame)
    ref=language.reference(q,focus)
    topic,name=ref.topic,ref.name
    system=language.system_topic(text)
    metrics=grounded.metric_names(text)
    status=grounded.status_question(text)
    if metrics or status:
        if focus.get("preview"):
            return answer("result","The current preview did not start a job. It has no measured result.")
        if len(focus.get("jobs",[]))!=1:
            return answer("clarify","There is no single current job in this conversation to check. Select a job from this workspace.")
        # An explicit read-only question may resume the one known job, never a global latest job.
        frame=focus.copy()
        topic,name,system="result",None,None
    cap=grounded.capability_subject(language.normalize(original).casefold())
    if cap:
        import work_compiler
        entry=work_compiler.capability_manifest(s).get(cap)
        if not entry:return answer("capabilities","I don't see that tool in the current registry.")
        body=(f"{cap} is registered locally. Its declared inputs are {', '.join(entry['inputs']) or 'none'}; "
              f"its outputs are {', '.join(entry['outputs']) or 'none'}. Its verifier is {entry['verifier']}. "
              "That describes the tool, not a completed job.")
        return answer("capabilities",body,[dict(source="Live capability registry",tool=cap,entry=entry)])
    if system and not name and not (topic=="describe" and focus.get("project")):
        if system=="models":return answer(system,*facts.model_report(s,db))
        if system=="learning":return answer(system,*facts.lessons(s,db,scope))
        return answer(system,*facts.describe_system(s,db,space,system))
    if matches(r"(?:hello|hi|hey|good (?:morning|evening|afternoon))(?: there| valence)?"):
        return answer("greet","Hello. What would you like to figure out or work on?")
    if matches(r"(?:thanks|thank you|great|nice)(?: valence)?"):
        return answer("greet","You're welcome. We can pick up the last objective here.")
    if matches(r"(?:why (?:use|write|run|do we need)|what (?:is|are)|explain) (?:a |an )?(?:regression |unit )?(?:tests?|testing)(?: for me)?") or (
            frame.get("topic")=="testing" and matches(r"(?:why does that matter|give (?:me )?an example|tell me more)")):
        frame.update(topic="testing")
        return answer("discuss","A regression test checks that a change hasn't broken behavior that worked before. "
                      "For example, after fixing a total for two items, test the empty basket too. It should still total zero.")
    if matches(r"(?:what|which) (?:tests?|checks?) (?:failed|passed|ran)"):
        topic="result"
    if matches(r"(?:what is|what's|calculate) [-0-9.]+ (?:times|plus|minus|divided by|[+*-]) [-0-9.]+"):
        from fractions import Fraction
        m=re.fullmatch(r"(?:what is|what's|calculate) (-?\d{1,12}(?:\.\d{1,8})?) (times|plus|minus|divided by|[+*-]) (-?\d{1,12}(?:\.\d{1,8})?)",text)
        if m:
            x,y=Fraction(m[1]),Fraction(m[3])
            if not y and m[2]=="divided by":return answer("discuss","Division by zero is undefined.")
            value=x+y if m[2] in ("plus","+") else x-y if m[2] in ("minus","-") else x/y if m[2]=="divided by" else x*y
            return answer("discuss",f"{m[1]} {m[2]} {m[3]} = {value}.")
    if matches(r"(?:fix|repair) [a-z_]\w* in [\w.-]+\.py"):
        target=clean.split()
        frame.clear()
        frame.update(repair=dict(function=target[1],path=target[3]))
        return answer("clarify",f"What should {target[1]} return? Give two examples, one behavior to preserve and a separate test. For example, 2 gives 6, 5 gives 15, keep 0 giving 0, test 7 gives 21.")
    if frame.get("advisory") and matches(r"(?:what (?:evidence|information|details) (?:do you|would we|will you) need|how would you (?:do|check|verify|test) (?:it|that)|what should i provide|what would that involve)"):
        key=frame["advisory"]
        detail={
            "experiment":"For each version, record the same inputs, elapsed time, peak memory and pass count. Count failures as well as successes. An improvement needs a paired baseline.",
            "research":"I need a specific claim and a local topic. I'll check the current document hashes and point out missing or conflicting evidence. A historical note alone cannot verify a result.",
            "repair":"Start with a failing example and the expected output. A separate regression case should still pass on the unchanged version. The independent check uses a case outside the public examples.",
            "build":"A useful acceptance check names the input, expected output and one boundary case. Tell me what existing behavior to preserve.",
            "clarify":"A minimal example is enough. If something failed, tell me what happened and what you expected. If you're exploring, tell me which decision the evidence should help you make."
        }[key]
        return answer("discuss",detail,[dict(source="Registered actions",actions=ADVICE[key][0])])
    if topic=="ambiguous":
        # Only current scoped and freshly revalidated project labels are useful
        # choices. No historic global search, private paths or stale receipts.
        import semantic_context
        try:
            packet,_=semantic_context.prepare(s,db,space,frame)
        except (ValueError,OSError,TypeError,KeyError,RuntimeError):
            packet={"slots":[]}
        labels=[row["label"] for row in packet["slots"] if row["kind"]=="project"]
        if labels:
            return answer("clarify","Which single project do you mean: "+", ".join(labels)+"? Name one or specify the folder/archive so I can check its current sources.")
        frame.clear()
        return answer("clarify","Which single project or task do you mean? No unique current reference in this conversation and workspace. Name an approved project or open a job; references expire after ten minutes.")
    if topic and not name and ref.explicit:
        if ((re.search(r"\b(?:project|repository|repo|archive|zip|folder)\b",text) and not focus.get("project"))
                or (re.search(r"\bjob\b",text) and not focus.get("jobs"))):
            return answer("clarify","No current reference of that type. Name the project or open the job in this workspace.")
    if "paused" in frame and topic and not name:
        typed_job=focus.get("jobs") and topic in ("result","measure") and re.search(r"\b(?:results?|baseline|output|replay)\b",text)
        if not (ref.explicit or typed_job):
            return answer("clarify","Do you mean the earlier task? Say resume or name the project or job.")
        frame=focus.copy()
    if topic=="resume" and ref.option is not None:
        history=focus.get("project_history",[])
        if not 0<=ref.option<len(history):
            return answer("clarify","Which earlier project do you mean? No revalidated project exists at that position.")
        chosen=history[ref.option]
        name=chosen["query"]
        ref=language.Reference("discover",name,medium=chosen.get("medium",""),explicit=True)
    if frame.get("preview") and topic and not name:
        if topic in ("resume","result"):
            return answer(topic,"The earlier preview was for "+frame["objective"]+
                          ". It did not start a job. Request a fresh preview to review the current inputs.")
        return answer("clarify","That preview has no execution result. Request a fresh plan to review before starting it.")
    if not name and not topic:
        if matches(r"(?:make it (?:better|nicer)|improve that|fix it|do that one|use the other one)"):
            return answer("clarify","Which project and expected result do you mean?")
        return
    if name or (frame.get("project") and topic):
        # Only carry identity receipts within the current scoped frame. Never
        # infer a project path or reuse stale identity when returning by ordinal.
        history=list(focus.get("project_history",[]))[-4:]
        remembered=None
        if name:
            matches_history=[h for h in history if name.casefold() in (h["query"].casefold(),h["name"].casefold()) and (not ref.medium or h.get("medium","")==ref.medium)]
            returning=topic=="resume" or bool(re.match(r"(?i)^(?:actually )?(?:go back|back|return|revisit) to ",clean))
            if returning and len(matches_history)==1:remembered=matches_history[0]
            elif returning and len(matches_history)>1:return answer("clarify","Which earlier project version or medium do you mean?")
            frame.clear()
        previous=frame.get('project')
        try:
            medium=ref.medium or (remembered or {}).get("medium","") or frame.get("medium","")
            item=discovery.find(s.root,space,name or previous["query"],medium)
        except discovery.Ambiguous as exc:
            frame.clear()
            if name:frame.update(choices=name)
            return answer("clarify",str(exc)[:280])
        except (ValueError,OSError,zipfile.BadZipFile,RuntimeError,TypeError,AttributeError) as exc:
            frame.clear()
            return answer("clarify","Discovery held. "+str(exc)[:240])
        identity=dict(query=item['query'],name=item['name'],pin=digest(item))
        prior=remembered or previous
        if prior and {k:prior[k] for k in ("query","name","pin")}!=identity:
            frame.clear()
            return answer("hold","Project sources or approval changed. Find the project again before using this context.")
        recent=dict(identity,medium=medium,archive=item["archive"])
        # Upgrade the type of a legacy receipt without renumbering its ordinal.
        ordinal=next((i for i,r in enumerate(history)
                      if {k:v for k,v in r.items() if k!="archive"}==dict(identity,medium=medium)),None)
        if ordinal is None:history.append(recent)
        else:history[ordinal]=recent
        frame.update(project=identity,medium=medium,objective="Review "+item["name"],project_history=history[-4:])
        label=item["name"]
        evidence=item['sources']
        if name or topic in ("describe","resume"):
            body=overview(item,text)
            if topic=="resume" and "approach" in frame:
                body+="\nSelected approach · "+options(item)[frame["approach"]]
                if frame.get("trial"):body+="\nLast documentation check · "+frame["trial"]
            return answer("discover" if name else topic,body,evidence)
        if topic in ("proposal","correct","next"):
            if topic=="correct" and "approach" not in frame:
                return answer("clarify",f"Which two approaches should I compare for {label}?")
            n=frame.get("approach",0)
            if topic=="correct":
                n=ref.option if ref.option is not None else 1-n
                if n!=frame["approach"]:frame.pop("trial",None)
            frame["approach"]=n
            choices=options(item)
            return answer(topic,f"{label} · Option 1. {choices[0]} Option 2. {choices[1]} "
                          f"Selected option {n+1}. I can first check the documentation inventory.",evidence)
        if topic=="trial" and "approach" in frame:
            examples=evidence[0]["examples"]
            body=(f"Documentation test found {len(evidence)-1} files. "
                  +("Tooling metadata includes "+examples["tooling"]+"." if "tooling" in examples
                    else "No recognized build manifest in this sample.")
                  +" Compatibility still needs a separate trusted fixture.")
            frame.update(trial=body)
            return answer(topic,f"{label} · "+body,evidence)
        if frame.get("trial") and topic in ("result","measure"):
            return answer(topic,label+" · "+frame["trial"]+" No program ran. There is no execution failure or paired baseline.",evidence)
        return answer("clarify",f"Which job or test for {label}? Discovery alone has no execution result or improvement baseline.")
    jobs=frame.get("jobs",[])
    if len(jobs)==1 and topic in ("result","measure","next","resume","trial","describe"):
        if topic=="describe":topic="result"
        if not grounded.owner(db,s.thread,scope,jobs[0]):
            frame.clear()
            return answer("hold","This job is not bound to this conversation and workspace.")
        try:
            body,refs,verified=facts.job_answer(s,db,jobs[0],topic,inspect,metrics=metrics,status=status)
        except (ValueError,OSError,KeyError,TypeError,TimeoutError):
            return answer("hold","Replay unavailable or stale. Check the job inputs and authorization before resuming.")
        return answer(topic,body,refs,verified=verified)
    if topic=="next":
        return answer(topic,"Start with a project name and a specific outcome. I can inspect approved documentation or preview a repository map.")
    return answer("clarify","Which project, job or plan do you mean? I have no unique current reference in this workspace. Name the project again or open a job. References expire after ten minutes.")



def lesson_input(q):
    m=re.fullmatch(r"(?:calculate |check )?(?:classifier )?precision and recall (?:for |with )?(?:synthetic )?tp[ =]+(\d{1,6}),? fp[ =]+(\d{1,6}),? (?:and )?fn[ =]+(\d{1,6})[?.]?",q,re.I)
    return dict(zip(("tp","fp","fn"),map(int,m.groups()))) if m else None

def lesson_plan(s,data):
    """Only a previously admitted synthetic calculator lesson. No chat teaching grant."""
    import transfer_student as student, capability_goal as cg
    goal=student.CLASSIFIER_GOAL
    try:
        key,body=student.lookup(s,goal)
    except ValueError as exc:
        raise ValueError("No current approved classifier lesson. Review two trusted synthetic demonstrations first.") from exc
    if max(data.values())>100000 or min(data["fp"],data["fn"])+data["tp"]==0:
        raise ValueError("Use bounded counts with nonzero denominators")
    binding=dict(library=str(s.root.resolve()),lesson=key,goal=goal,body=digest(body))
    student.binding_current(binding,body["policy"])
    task=cg.task("replay",body["capability"],dict(data=data,policy=body["policy"],binding=binding))
    bundle=cg.check_bundle(dict(name="manifest-review",objective=goal,tasks=[task]))
    return dict(version=1,lessons=[key],**bundle)

def structured(s,db,q,space,frame,inspect,planner,seconds):
    """Existing validation and memory gates apply even to read-only intent proposals."""
    import pilot_evidence, advice_worker
    if len(q)>600 or re.search(r'[{}:/\\]|holdout|regressions|(?:run|start|fix|execute|modify)\b',q,re.I):
        return
    if re.match(r"(?i)^(?:i(?:'d| would) (?:like|love) to|i (?:want|need|am trying) to|my |we (?:need|want) to|help me )",q) and len(q.encode())<=1100:
        return advisory(s,q)
    try:
        profile=capacity.choose("intent",pilot_evidence.scores())
        if not profile:return
        capacity.admit(s.root,True)
    except (ValueError,OSError,capacity.resources.Occupied):
        return
    # No generated arguments, action names or free text can reach a planner.
    choices={"capabilities":"What can you do?","limits":"What are your limits?",
             "models":"Which local models are available?","learning":"How do you learn?"}
    prompt=('Classify this question. Return only JSON {"topic":"one label"}. Labels: '+
            ", ".join(choices)+", unknown. Question: "+q)
    try:
        result=advice_worker.reply(profile,"Ask",prompt,[],seconds)
    except (ValueError,TimeoutError,OSError):
        return
    try:
        if result.get("advice_status","answer")!="answer":raise ValueError()
        parsed=json.loads(result["text"])
        if type(parsed)!=dict or set(parsed)!={"topic"}:raise ValueError()
        decision=respond(s,db,choices[parsed["topic"]],q,space,frame,inspect,planner)
        if not decision:raise ValueError()
        body,m=decision
    except (ValueError,KeyError,TypeError):
        body="Which task or capability would you like to discuss?"
        m=dict(resolution="clarify",unresolved=True)
    m.update({k:result[k] for k in ("model","tokens","pin","prompt")})
    m.update({k:result[k] for k in ("prompt_schema","prompt_content_sha","prompt_transport_sha","advice_status","finish_reason","reply_sha") if k in result})
    m.update(confidence="tentative",explanation="Local structured classification only. No generated action or argument was accepted.")
    return body,m


def repair_request(text,target=None):
    """No inferred tests or dropped constraints. The repository planner checks the baseline."""
    if target is None:
        match=re.fullmatch(r"(?:please )?(?:fix|repair) ([a-z_]\w*) in ([\w.-]+\.py)[,:] (.+)",text,re.I)
        if not match:return
        target=dict(function=match[1],path=match[2])
        text=match[3]
    pair=r"(-?\d{1,7}) (?:gives|giving|returns|returning|->) (-?\d{1,7})"
    m=re.fullmatch(pair+r", "+pair+r", (?:keep|preserve) "+pair+r", (?:and )?test "+pair+r"[.]?",text,re.I)
    if not m:return
    cases=[dict(args=[int(m[i])],expected=int(m[i+1])) for i in range(1,9,2)]
    spec=dict(**target,examples=cases[:2],regressions=cases[2:3],holdout=cases[3:])
    return dict(goal="Repair "+target["function"]+" in "+target["path"],specs=[spec])


# Families point to existing adapters. A classifier result may ask for detail only.
ADVICE={
    "repair":(["coding.map.v1","coding.repository.v1"],
              "Name the committed Python file and function. Give two failing input/output examples, a behavior to preserve and a separate test. I can prepare a detached patch and compare the checks."),
    "experiment":(["experimenter.replay","experimenter.fresh_transfer"],
                  "Choose a baseline, a candidate and a metric. Keep inputs and budgets identical, then check a fresh case separately. I can preview the registered reasoning review."),
    "research":(["knowledge.search","researcher.discovery"],
                "Name the question and the local topic or approved source. I can check pinned evidence and identify claims that still need a fresh test."),
    "build":(["designer.acceptance.v1","coding.repository.v1"],
             "Describe the desired output and one example. I can preview an estimator or a small function change in a granted repository."),
    "clarify":([],"Which outcome matters most? Give me a target and an example of what success looks like.")
}

def advisory(s,q):
    import system_one, resources
    shared=capacity.SHARED
    shared.mkdir(exist_ok=True,parents=True)
    try:
        with resources.reserve(shared,"worker","JevOS routing"):
            capacity.admit(s.root)
            choice=system_one.intent(s.root,q,lambda:resources.readings(s.root),dict(ram=2048,disk=512))
    except resources.Occupied as exc:
        choice=dict(status="resource_wait",reason=str(exc),route="clarify")
    status=choice["status"]
    family=choice["route"] if status=="suggested" else "clarify"
    if family not in ADVICE or not set(ADVICE[family][0])<=s.actions.keys():
        family="clarify"
    intro=("Suggested task family · "+family+". " if family!="clarify" else
           "The local classifier was uncertain. " if status=="uncertain" else
           "Intent advice held ("+choice.get("reason",status)+"). ")
    frame=dict(advisory=family,since=time.time(),question=ADVICE[family][1])
    return intro+ADVICE[family][1],dict(resolution="clarify",unresolved=True,frame=frame,
        confidence=choice.get("confidence"),semantic=choice,
        explanation="Advisory classification only. No execution or grant.",
        evidence=[dict(source="JevOS advisory",decision=choice,actions=ADVICE[family][0])])
