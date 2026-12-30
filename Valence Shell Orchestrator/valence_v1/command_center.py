"""Valence command API. Only server-held plans can be started."""
import json, threading, time, re, sys, uuid, sqlite3
from contextlib import closing
from pathlib import Path
import campaign as c
from campaign import e,f,BASE,graph
from capacity import meters,inventory
from capacity import choose
import pilot_evidence as pilot
import conversation, selected_input, selected_members, selected_member_study, project_review
import planner, intent_runtime, unattended, advice_worker, auto_routing
import guided_review
import result_shelf
import working_copy

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None


LOCK=threading.Lock()
UI=selected_input.SCHEMA+selected_members.SCHEMA+project_review.SCHEMA+"""create table if not exists dialog(role,text,at,meta);
create table if not exists drafts(id primary key,plan,pins,seconds,priority,expires);
create table if not exists settings(name primary key,value);
create table if not exists conversations(id text primary key,title,updated,settings);
create table if not exists dialogue_events(thread,workspace,category,reference,at);

"""
def interpret(text,previous=None):
    q=text.casefold().strip()
    if q in ("system review","reasoning review","coding review","research review","desktop review","budget review","research discovery"):
        return q.replace(" ","-")
    if re.search(r"\b(don't|dont|never|do not|without|instead of|delete|deploy|publish|install|send|email|push|except|unless)\b",q):
        return "clarify"
    if re.match(r"^(search|look up|find evidence|show evidence)\b",q):return "search"
    if q in ("unattended repair shift","repair shift","scan and repair"):return "shift"
    if re.match(r"^(ideas|brainstorm)\b",q):return "ideas"
    routes={"repair":r"\b(repair|regression|warnings?|diagnostics?|scan)\b",
            "performance":r"\b(speed|performance|benchmark|faster|optimi[sz]e)\b",
            "reuse":r"\b(reuse|related notes)\b",
            "research":r"\b(research.to.code|research progress|redundant reads?|reporting helper)\b"}
    matches=[route for route,pat in routes.items() if re.search(pat,q)]
    if len(matches)==1:return matches[0]
    if not matches and q in ("continue","try again","resume the plan","same again") and previous:return previous
    return "clarify"

def spaces(root):
    return f.boundary.spaces(root)

def talk(db,role,text,meta=None,thread="main"):
    with db:
        db.execute("insert into dialog values(?,?,?,?)",(role,text[:6000],time.time(),json.dumps(dict(meta or {},bounded=True,thread=thread))))
        db.execute("""delete from dialog where rowid in (select rowid from dialog
            where coalesce(json_extract(meta,'$.thread'),'main')=? and json_extract(meta,'$.bounded')=1
            order by rowid desc limit -1 offset 80)""",(thread,))
        if role=="user":
            db.execute("update conversations set title=coalesce(title,?),updated=? where id=?",
                       (text[:56],time.time(),thread))

def post(s,db,role,text,meta=None):
    talk(db,role,text,meta,getattr(s,"thread","main"))

def last_turn(db,s):
    row=db.execute("""select rowid from dialog where coalesce(json_extract(meta,'$.thread'),'main')=?
        order by rowid desc limit 1""",(getattr(s,"thread","main"),)).fetchone()
    return row[0] if row else None

def worker_notice(s,text,anchor):
    # A stale asynchronous notice must not become the latest contextual turn.
    with TURN,closing(s.connect()) as db:
        if last_turn(db,s)!=anchor:return
        last=state(db,s)["history"][-1:]
        meta=last[0]["meta"] if last else {}
        # Preserve read-only frame only, never duplicate a draft/grant or execution request.
        safe={k:meta[k] for k in ("space","workspace_id","frame") if k in meta}
        post(s,db,"assistant",text,safe)

def work(s,seconds):
    if not LOCK.acquire(False):return
    try:
        with TURN,closing(s.connect()) as db:anchor=last_turn(db,s)
    except BaseException:
        LOCK.release();raise
    def run():
        try:
            report=c.shift(s,seconds,steps=100)
            if report["events"]:
                with TURN,closing(s.connect()) as db:
                    # Read current focus and append atomically against chat/start/explicit inspect turns.
                    # A shift can advance other threads. Never append their summaries here.
                    last=state(db,s)["history"][-1:]
                    meta=last[0]["meta"] if last else {}
                    jobs=meta.get("frame",{}).get("jobs",[])
                    advanced=set(x["job"] for x in report["events"])
                    if jobs and 0<=time.time()-meta.get("frame",{}).get("since",0)<600 and advanced.intersection(jobs):
                        names=[]
                        for j in jobs:
                            if j not in advanced:continue
                            row,runs=s.read(db,j)
                            names.append(f"{j[:10]} · {row['state']} · {row['reason']}")
                        post(s,db,"assistant","\n".join(names),{k:meta[k] for k in ("space","workspace_id","frame")})
        except Exception as exc:
            worker_notice(s,"Shift stopped. "+type(exc).__name__,anchor)
        finally:LOCK.release()
    threading.Thread(target=run,daemon=True).start()

def study(s,key,seconds):
    if not LOCK.acquire(False):raise ValueError("A shift is active. Resume this cycle after it finishes.")
    try:
        with TURN,closing(s.connect()) as db:anchor=last_turn(db,s)
    except BaseException:
        LOCK.release();raise
    def run():
        try:
            r=unattended.resume(s,key,seconds)
            message=[r["stop"]+f" · {r['elapsed']:.1f}s"]
            for item in r["objectives"]:
                result=json.loads(item["observation"])
                if result:
                    message.append(f"{item['family']} · {result['baseline']} → {result['candidate']} · {result['losses']} regressions")
            worker_notice(s,"\n".join(message),anchor)
        except Exception as exc:
            worker_notice(s,"Study held. "+str(exc)[:160],anchor)
        finally:LOCK.release()
    threading.Thread(target=run,daemon=True).start()

def state(db,s):
    rows=[dict(row) for row in db.execute("""select id,revision,state,reason,deadline,
        json_extract(plan,'$.objective') objective, json_array_length(plan,'$.tasks') total,
        (select count(*) from runs where job=jobs.id and state='verified') done
        from jobs order by created desc limit 50""")]
    messages=[dict(role=r,text=t,meta=json.loads(m),at=at) for r,t,m,at in db.execute(
         "select role,text,meta,at from dialog where coalesce(json_extract(meta,'$.thread'),'main')=? order by rowid desc limit 40",
         (getattr(s,"thread","main"),))]
    if messages and (draft:=messages[0]["meta"].get("draft")):
        if not db.execute("select 1 from drafts where id=? and expires>?",(draft,time.time())).fetchone():
            messages[0]["meta"].pop("draft")
            messages[0]["text"]+="\nPreview expired or superseded. Describe the goal again."
    settings=conversation.settings(db,s)
    selected=selected_input.current(db,s,settings.get("workspace"))
    return dict(jobs=rows,history=messages[::-1],busy=LOCK.locked(),spaces=list(spaces(s.root)),
                models={},settings=settings,
                input_selection_available=True,input_selection=selected,members_available=True,member_set=selected_members.state(db,s,settings.get("workspace"),selected),
                guided_review_available=True,guided_review=guided_review.current(db,s),
                conversation=getattr(s,"thread","main"),threads=[dict(r) for r in db.execute(
                    "select id,coalesce(title,'New conversation') title from conversations order by updated desc limit 80")],
                available=meters(s.root,False),capabilities=list(s.actions),routing_available=False,
                femto_trial_available=False)

def inspect(db,s,j):
    row,runs=s.read(db,j)
    verified=False
    if row["state"] in ("review","approved_for_review_copy"):
        verified=c.publish(s,db,j)
    files=f.boundary.destination(s.root,s.root/"artifacts"/j)
    outputs=[json.loads(r["output"] or "{}") for r in runs]
    patches={}
    if verified:
        plan,out,_,_=s.audit(row,runs)
        if "records" in out:
            for name,pin in out["records"]["files"].items():
                patches[name]=pilot.read_artifact(s,j,name,pin).decode()
        for name,pin in pilot.patch_pins(out).items():
            data=pilot.read_artifact(s,j,name,pin)
            if len(data)<=200000:patches[name]=data.decode(errors="replace")
        f.boundary.authorize(s.root,plan)
    notes=[]
    for r,x in zip(runs,outputs):
        if "index" in x:
            index=x["index"]
            notes.append(f"Indexed {len(index['symbols'])} modules, {len(index['edges'])} dependency edges, {len(index['issues'])} possible errors and {len(index['skipped'])} skipped files.")
        if "summary" in x:notes.append(x["summary"])
        if "hypothesis" in x:notes.append("Hypothesis · "+x["hypothesis"])
        if isinstance(x.get("protocol"),dict) and "hypotheses" in x["protocol"]:notes.extend(x["protocol"]["hypotheses"])
        if "proposal" in x:notes.append("Hypothesis · "+x["proposal"].get("hypothesis","See evidence"))
        if "studies" in x:notes.extend(a["question"] for a in x["studies"])
        if "states" in x:
            for name,states in x["states"].items():
                unresolved=[k for k,v in states.items() if v!="gain"]
                notes.append(f"{name} · inspect "+(", ".join(unresolved) or "all classes for transfer"))
        for event in x.get("exploration",[]):
            if "study" in event:
                notes.append(event["study"]["question"])
                if example:=event["first_counterexample"]:
                    notes.append(f"Public counterexample · {example['args']} should give {example['expected']}")
            notes.append(f"{event['function']} · {event['strategy']} · {event['hypothesis']}")
        report=x.get("report")
        if isinstance(report,dict) and isinstance(report.get("checks"),list) and all(
            isinstance(check,dict) and {"function","before","after"}<=check.keys() for check in report["checks"]):
            for check in report["checks"]:
                n=len(check["after"])
                notes.append(f"{check['function']} · passed {sum(check['after'])}/{n} local checks, previously {sum(check['before'])}/{n}")
        elif report:notes.append(report.get("reason","See detailed results") if isinstance(report,dict) else str(report)[:400])
        if r["error"]:notes.append(r["error"])
    document=next((x["document"] for x in reversed(outputs) if "document" in x),None)
    finish=max((r["ended"] or time.time() for r in runs),default=row["created"])
    timeline=dict(created=row["created"],deadline=row["deadline"],last_step_end=finish,
        queue_seconds=round(min((r["started"] for r in runs),default=time.time())-row["created"],3),
        overrun=max(0,finish-row["deadline"]),revision=row["revision"],inspection=s.inspection,
        decisions=[dict(x) for x in db.execute("select step,decision,at from decisions where job=?",(j,))])
    return dict(job=j,state=row["state"],reason=row["reason"],independent_replay=verified,
                document=document,notes=notes,tokens=sum(x.get("tokens",0) for x in outputs),
                calls=sum(len(x.get("calls",[])) for x in outputs),
                plan=json.loads(row["plan"]),timeline=timeline,attempts=[dict(step=r["step"],state=r["state"],error=r["error"],started=r["started"],ended=r["ended"],
                seconds=round((r["ended"] or time.time())-r["started"],3),seal=r["seal"],resources=json.loads(r["meters"]),result=json.loads(r["output"] or "{}")) for r in runs],
                artifacts=str(files) if verified and files.exists() else None,patches=patches)

def focus_job(db,s,d,result):
    """Explicit UI selection may establish a read-only conversational reference only."""
    space=d.get("workspace")
    approved=spaces(s.root)
    scope=e.digest([space,approved[space]]) if type(space) is str and space in approved else None
    requested=d["job"]
    # Bind only a native Start record in this thread and exact still-current workspace.
    # Old/global jobs remain inspectable; absence of ownership is not authority to infer context.
    owner=db.execute("""select meta from dialog where coalesce(json_extract(meta,'$.thread'),'main')=?
        and json_extract(meta,'$.workspace_id')=? and json_extract(meta,'$.space')=?
        and exists(select 1 from json_each(dialog.meta,'$.started_jobs') where value=?)
        order by rowid desc limit 1""",(s.thread,scope,space,requested)).fetchone() if scope else None
    if not owner or result.get("job")!=requested:
        # Explicit ambiguous selection must not silently preserve an unrelated job frame.
        post(s,db,"assistant","I cannot bind this job to the current conversation and workspace. Open it in its original conversation or name the current task. No work started.",
             dict(space=space,workspace_id=scope,resolution="clarify",unresolved=True,frame=dict(since=time.time())))
        return False
    title=str(result["plan"].get("objective","Selected job"))[:180]
    post(s,db,"assistant","Selected job "+requested[:10]+" for read-only follow-ups. No work started.",
         dict(space=space,workspace_id=scope,resolution="job_focus",unresolved=False,
              frame=dict(jobs=[requested],objective=title,since=time.time())))
    return True

TURN=threading.RLock()

def command(root,d):
    if d.get("op") in ("chat","start","new-thread","locations-clear","locations-folder","locations-zip","input-selection","input-select-file","input-select-folder","input-remove",*selected_members.OPS,*guided_review.OPS,*result_shelf.OPS,*working_copy.OPS) or d.get("op")=="inspect" and d.get("focus") is True:
        with TURN:return dispatch(root,d)
    return dispatch(root,d)

def guided_note(db,s,space,requested,original,answer,*,held=False,user=False,review=None,origin=None):
    # Visible history only; no guide secrets, snapshots, draft/Start token or
    # selected contents. This review does not authorize any other workflow.
    workspace_id=e.digest([space,spaces(s.root)[space]])
    if user:
        with db:db.execute("""delete from drafts where id in (select json_extract(meta,'$.draft')
            from dialog where coalesce(json_extract(meta,'$.thread'),'main')=?)""",(s.thread,))
        post(s,db,"user",original,dict(workspace_id=workspace_id,space=space))
    meta=dict(space=space,workspace_id=workspace_id,profile="CPU",message=e.digest(original),
        resolution="hold" if held else "discuss",unresolved=held,verified=False,authority=False,frame={},
        selected_input_status=review["status"] if review else "guided_preview",
        evidence=[dict(source="Local guided review metadata",status="Private guided request withheld from model context")])
    if origin is not None:meta["guided_origin"]=origin
    meta["routing"]=auto_routing.receipt(requested,original,origin["canonical"] if origin else original,meta)
    meta["routing"]["reason"]="Local guided review only. No model or job."
    conversation.record(db,s,meta);post(s,db,"assistant",answer,meta)


def guided_response(db,s,space,status,reason="",review=None):
    result=state(db,s)
    result.update(guided_status=status,guided_reason=reason)
    # Explicit guide scope may be selected from the composer before a normal
    # chat updates its saved preferences; do not silently change those.
    if type(space) is str and space in spaces(s.root):
        item=selected_input.current(db,s,space)
        result.update(input_selection=item,member_set=selected_members.state(db,s,space,item))
    if review is not None:result["project_review"]=review
    return result


def dispatch(root,d):
    op=d.get("op")
    if op in ("operations","session-start","session-status","session-stop","operation-evidence",
              "observatory","pilot","save_flow","worksheet","machine"):
        return dict(status="held",authority=False,reason="This optional historical or specialist workflow is not available in this local release.")
    if op=="chat" and d.get("model") not in ("CPU","auto"):
        return dict(status="held",authority=False,reason="This local release uses deterministic CPU tools only.")
    s=c.coordinator(root)
    with closing(s.connect()) as db:
        db.executescript(UI)
        op=d["op"]
        if op in ("locations","locations-clear","locations-folder","locations-zip"):
            import discovery
            if op=="locations-clear":
                s.thread="main";guided_review.invalidate(s,all_threads=True);result_shelf.forget(s,True)
            return discovery.manage(s,d)
        s.thread=d.get("thread","main")
        if op=="new-thread":
            result_shelf.forget(s,True)
            guided_review.invalidate(s,all_threads=True)
            s.thread=uuid.uuid4().hex
            with db:db.execute("insert into conversations values(?,null,?,?)",(s.thread,time.time(),"{}"))
        if s.thread!="main" and not db.execute("select 1 from conversations where id=?",(s.thread,)).fetchone():
            if op in result_shelf.OPS or op in working_copy.OPS:return dict(status="held",authority=False)
            raise ValueError("Unknown conversation")
        if op in working_copy.OPS:return working_copy.manage(db,s,d)
        if op in result_shelf.OPS:return result_shelf.manage(db,s,d)
        if op in ("chat","start","guided-begin","guided-confirm","input-add-members","input-remove-member",
                  "input-select-file","input-select-folder","input-remove"):
            result_shelf.forget(s)
        if op in selected_members.OPS:
            if op!="input-members":guided_review.invalidate(s)
            return selected_members.manage(s,db,d)
        if op in ("input-selection","input-select-file","input-select-folder","input-remove"):
            if op=="input-selection":
                guided_review.invalidate_workspace(s,d.get("workspace"))
                selected=selected_input._row(db,s)
                if not selected or selected["workspace"]!=d.get("workspace"):result_shelf.forget(s)
            else:guided_review.invalidate(s)
            return selected_input.manage(s,db,d)
        if op in guided_review.OPS:
            space=d.get("workspace")
            try:
                status,value=guided_review.manage(db,s,d)
                if op=="guided-begin":
                    original=d["request_text"] or ("Review a constants change" if "input_selection_id" in d else "Use selected files")
                    guided_note(db,s,space,conversation.settings(db,s).get("model","CPU"),original,
                        "Choose the exact local review in the guided card. No selected contents read.",user=True)
            except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,sqlite3.Error):
                return guided_response(db,s,space,"held","Use the current exact guided review and supported choices. No contents read or work authorized.")
            if status!="confirmed":return guided_response(db,s,space,status)
            # Confirmation was consumed. From this point a native review may
            # have read consented contents. Never report zero reads merely
            # because result delivery/history encountered a later exception.
            review=None
            try:
                binding=value["binding"];raw=binding["original"];origin=value["origin"]
                public=guided_review.validate_origin(origin,binding)
                study=public["schema"]=="guided-study-origin/2"
                constants=public["schema"]=="guided-constants-origin/1"
                review=project_review.run(s,db,space,binding["snapshot"]["parent"],binding["goal"] if study or constants else raw,
                    original_request=raw,knowledge_binding=None if study or constants else binding,
                    member_binding=binding if study else None,guided_origin=origin,
                    **({"constant_binding":binding} if constants else {}))
                held=review["status"]=="held"
                if constants and not held:
                    try:review["working_copy"]=working_copy.remember(db,s,binding,origin,review)
                    except (ValueError,KeyError,TypeError,IndexError,OSError,RuntimeError,sqlite3.Error):
                        review["next"]="Working copy unavailable. Preview only."
                if study and not held:
                    try:review["shelf"]=result_shelf.remember(db,s,binding,origin,review)
                    except (ValueError,KeyError,TypeError,IndexError,OSError,RuntimeError,sqlite3.Error):
                        review["next"]="Result shelf unavailable. Start a fresh review."
                summary=("Selected knowledge review held. Check the local result." if held else
                         "Selected knowledge review complete. Read the cited local result. No changes applied.")
                if study:summary="CSV study held. Check the local result." if held else "CSV study checked. See exact values and contributing lines below. No changes applied."
                if constants:summary="Constants preview held. Check the local result." if held else "Reversible constants preview verified in memory. Source unchanged."
                summary+="\nOriginal guided request: ["+public["original"]+"] ("+public["origin_kind"]+")."
                summary+="\nExact confirmed native plan: "+raw
                if public["unresolved"]:summary+="\nYou explicitly accepted the bounded review; unaccounted parts of the original are not claimed complete."
                guided_note(db,s,space,conversation.settings(db,s).get("model","CPU"),public["original"],summary,
                            held=held,review=review,origin=public)
                return guided_response(db,s,space,"confirmed",review=review)
            except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,sqlite3.Error):
                reason=("The confirmed local review returned, but reporting could not complete. Check its receipt; no new work authorized."
                        if review is not None else
                        "The confirmed local review could not be fully reported. Its read/result status is unknown; no new work authorized.")
                return guided_response(db,s,space,"held",reason,review=review)
        if op in ("state","new-thread"):return state(db,s)
        if op=="observatory":
            import adaptive
            values=adaptive.runtime.meters()
            history=adaptive.experience(s,db)
            recent=[]
            for row in db.execute("select * from jobs where plan like ? order by created desc limit 20",("%"+adaptive.ACTION+"%",)):
                _,runs=s.read(db,row["id"])
                p=json.loads(row["plan"])["tasks"][-1]["params"]
                if "scope" not in p:continue
                end=max((r["ended"] or time.time() for r in runs),default=row["created"])
                events=[]
                status="pending"
                decision=None
                why=row["reason"]
                try:
                    _,out,_,_=s.audit(row,runs)
                    result=out.get("implementation")
                    if result:
                        decision=next((x["decision"] for x in result["exploration"] if "decision" in x),None)
                        why=result["report"].get("reason",why)
                        events=result["calls"]
                        status="public attempts only"
                        if row["state"] in ("review","approved_for_review_copy") and result["accepted"]:
                            s.audit(row,runs,True)
                            status="passed"
                        elif not result["accepted"]:status="failed"
                except (ValueError,OSError,KeyError,TypeError,IndexError,TimeoutError):
                    status="stale"
                recent.append(dict(scope=p["scope"],requested=p["model"],state=row["state"],status=status,
                    reason=why,shadow_at_start=decision,seconds=round(end-row["created"],2),cost=0,
                    execution="manual fallback after public search" if events else "no recorded model call",
                    attempts=[{k:x[k] for k in ("model","depth","limit","usage","seconds","load","feedback","resources")} for x in events]))
            return dict(resources=values,recent=recent,rankings={scope:adaptive.rank(scope,values,history)
                for scope in adaptive.routing.SCOPES})
        if op=="portfolio":
            import mission_status
            return mission_status.view(s,db)
        if op=="save_flow":
            import work_compiler
            name=d["name"].strip()
            if not re.fullmatch(r"[\w -]{1,60}",name):raise ValueError("Choose a short workflow name")
            work_compiler.compose(s,d["nodes"],Path(spaces(root)[d.get("workspace","Agentic System")]))
            with db:db.execute("insert into workflow_library values(?,1,?,?)",(name,json.dumps(d["nodes"]),time.time()))
            return {"saved":name}
        if op=="machine":return dict(resources=meters(root),lookup=e.foundry(s),manifest=e.lookup.MANIFEST,
            intent_model=choose("intent",pilot.scores()) or "CPU only. No checkpoint passed the full-intent quality gate.")
        if op=="pilot":return pilot.replay(db)
        if op=="worksheet":
            # Only the fixed, reviewed offline template can be exported.
            job=d["job"]
            folder=Path(pilot.release(s,db,job))
            row,runs=s.read(db,job)
            _,out,_,_=s.audit(row,runs)
            if not out.get("worksheet"):raise ValueError("No reviewed worksheet")
            name="Time budget.html"
            data=pilot.read_artifact(s,job,name,out["worksheet"]["files"][name])
            if f.boundary.destination(s.root,folder/name).read_bytes()!=data:raise ValueError("Copy drift")
            return dict(html=data.decode())
        if op=="stage":return {"path":pilot.release(s,db,d["job"])}
        if op=="graph":
            graph.index(db)
            return dict(facts=graph.browse(db,d["query"]),notes=graph.search(db,d["query"]))
        if op=="inspect":
            if "focus" in d and type(d["focus"]) is not bool:raise ValueError("Explicit job focus must be true or false")
            explicit=d.get("focus") is True
            if explicit:
                # A selection is a new turn, even when the requested job is absent or not owned.
                # Historical tokens are not usable after a change of focus.
                with db:db.execute("""delete from drafts where id in (select json_extract(meta,'$.draft')
                    from dialog where coalesce(json_extract(meta,'$.thread'),'main')=?)""",(s.thread,))
            try:
                result=inspect(db,s,d["job"])
            except (ValueError,KeyError,TypeError,OSError,TimeoutError):
                if explicit:focus_job(db,s,d,{})
                raise
            if explicit:result["context_bound"]=focus_job(db,s,d,result)
            return result
        if op=="control":
            s.control(d["job"],d["command"],d["revision"])
            if d["command"] in ("resume","approve"):
                db.executescript(unattended.SCHEMA)
                chain=db.execute("select session from objectives where job=? and state='scheduled'",(d["job"],)).fetchone()
                if chain and not LOCK.locked():study(s,chain[0],300)
                else:work(s,300)
            return state(db,s)
        if op=="wake":
            db.executescript(unattended.SCHEMA)
            chain=db.execute("""select session from objectives join jobs on job=jobs.id
                where objectives.state='scheduled' and jobs.state='queued' limit 1""").fetchone()
            if chain and not LOCK.locked():study(s,chain[0],300)
            else:work(s,300)
            return state(db,s)
        if op=="start":
            row=db.execute("select * from drafts where id=?",(d["id"],)).fetchone()
            if not row or time.time()>row["expires"]:raise ValueError("Draft expired. Preview again.")
            owner=db.execute("""select role,meta from dialog where
                coalesce(json_extract(meta,'$.thread'),'main')=? order by rowid desc limit 1""",(s.thread,)).fetchone()
            if not owner or owner["role"]!="assistant" or json.loads(owner["meta"]).get("draft")!=d["id"]:
                raise ValueError("Preview is not the latest owning assistant draft in this conversation. Preview again.")
            source=json.loads(owner["meta"])
            if source["workspace_id"]!=e.digest([source["space"],spaces(root).get(source["space"])]):
                raise ValueError("Workspace changed. Preview again.")
            plans=json.loads(row["plan"])
            if type(plans)!=list or [s.pins(p) for p in plans]!=json.loads(row["pins"]):
                raise ValueError("Inputs changed. Preview again.")
            allowed=set(spaces(root).values())
            for plan in plans:
                f.boundary.authorize(root,plan)
                if plan["name"]=="compiler-repair":
                    p=plan["tasks"][1]["params"]
                    repo=Path(p["path"]).parents[len(Path(p["name"]).parts)-1]
                    if str(repo) not in allowed or e.coding.git(repo,"rev-parse","HEAD").decode().strip()!=p["revision"]:
                        raise ValueError("Workspace grant or revision changed")
            with db:
                if not db.execute("delete from drafts where id=?",(row["id"],)).rowcount:
                    raise ValueError("Preview superseded")
            if len(plans)==1 and "study" in plans[0]:
                key=unattended.authorize(s,plans[0]["study"],row["seconds"],row["priority"])
                study(s,key,row["seconds"])
                return state(db,s)
            jobs=[s.submit(plan,row["seconds"],row["priority"]-i) for i,plan in enumerate(plans)]
            post(s,db,"assistant","Recorded "+", ".join(j[:10] for j in jobs)+". Check the queue for current status.",
                 dict(started_jobs=jobs,space=source["space"],workspace_id=source["workspace_id"],
                      frame=dict(jobs=jobs,objective=plans[0]["objective"][:180],since=time.time())))
            work(s,row["seconds"])
            return state(db,s)
        if op!="chat":raise ValueError("Unknown command")
        q=d["text"].strip()
        had_guide=guided_review.active(s)
        guided_review.invalidate(s)
        guide_generic=had_guide and q.casefold().strip(" .?!") in ("yes","confirm","go ahead","okay","ok","do it","continue","start","run it","approve")

        seconds=d["seconds"]
        requested=d["model"]
        profile="CPU" if requested=="auto" else requested
        original=q
        project_request=original.casefold().startswith("/project")
        member_request=selected_member_study.mentions(original)
        # The documented bare CSV editor entry is not a typed study command.
        # Only an exact current all-CSV selection may disambiguate it. Malformed
        # typed requests, stale/foreign scope and non-CSV remain typed holds.
        if member_request and re.fullmatch(r"study selected sources[.!?]?",original,re.I|re.ASCII):
            try:
                if not s.inspection and type(d.get("member_set_revision")) is int:
                    bare_snapshot=selected_members.snapshot(db,s,d["workspace"],d.get("input_selection_id"))
                    bare_names=guided_review.names_for(bare_snapshot)
                    if (d["member_set_revision"]==bare_snapshot["revision"] and
                            all(name.endswith(".csv") for name in bare_names)):
                        member_request=False
            except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,sqlite3.Error):
                pass
        # A definite typed knowledge prefix never falls through to a model or job.
        knowledge_request=original.casefold().startswith("knowledge selected sources")
        import selected_language
        input_request=guide_generic or project_request or member_request or knowledge_request or "input_selection_id" in d or selected_input.mentions(original) or selected_language.mentions(original)
        guide_candidate=False;csv_entry=None;guide_item=None
        if not (project_request or member_request or knowledge_request):
            guide_item=selected_input.current(db,s,d["workspace"]) if "input_selection_id" in d else None
            csv_entry=guided_review.guided_csv.ENTRY.fullmatch(original)
            guide_candidate=(bool(csv_entry) or guided_review.mentions(original)) and (
                "member_set_revision" in d or guide_item and guide_item["kind"]=="folder")
        import repo_intake
        repo_request=repo_intake.intent(original)
        if guide_candidate and not csv_entry and guide_item and d.get("input_selection_id")==guide_item["id"]:
            # Preserve an already complete native selected-language route and
            # metadata/foreign-target handling before the new guided fallback.
            import work_compiler
            legacy=selected_language.parse(original,guide_item,repo_intake.FILES,work_compiler.sequence)
            if legacy is None or legacy.get("scope_conflict") or (legacy.get("goal") and
                    selected_language.allowed(original,legacy,planner.blocked,conversation.language)):
                guide_candidate=False
        if repo_request:guide_candidate=False
        input_request=input_request or guide_candidate or bool(csv_entry)
        import improvement_dialogue, numeric_intake, education_dialogue
        numeric_spec=numeric_intake.parse(original) if not planner.blocked(original) else None
        import quantitative_intake
        quantity_spec=(quantitative_intake.parse(original) if not numeric_spec and not planner.blocked(original)
                       and not conversation.language.prohibited(conversation.language.normalize(original).casefold()) else None)
        space=d["workspace"]
        if (not 1<=len(q)<=5000 or type(seconds)!=int or not 15<=seconds<=3600 or space not in spaces(root)
            or profile!="CPU" or d["priority"] not in (10,80)):
            raise ValueError("Select a workspace, 15–3600 seconds and a local model.")
        if requested=="auto":q=conversation.canonical(q,planner)
        elif requested=="CPU":q=conversation.canonical(q,planner,compose=False)
        if numeric_spec:q=numeric_spec["canonical"]
        history=state(db,s)["history"]
        workspace_id=e.digest([space,spaces(root)[space]])
        if history and (not 0<=time.time()-history[-1]["at"]<600 or history[-1]["meta"].get("workspace_id")!=workspace_id):
            history=[]
        last=history[-1]["meta"] if history and history[-1]["role"]=="assistant" else {}
        last_version=e.digest([history[-1]["at"],last.get("goal_id"),last.get("draft"),last.get("menu")]) if last else None
        same_requested=last.get("routing",{}).get("requested_model",last.get("profile"))==requested
        frame=conversation.context(history,workspace_id)
        restricted_readonly=bool(planner.blocked(original) or conversation.language.prohibited(conversation.language.normalize(original).casefold()))
        improvement_readonly=bool(improvement_dialogue.intent(original,frame) or improvement_dialogue.dependent(original,frame))
        # System self-description is a native registry answer even when a local
        # advice model is selected. Do not consume model resources for it.
        native_capabilities=bool(re.fullmatch(r"(?:search )?(?:what (?:can|could|do) (?:you|valence) do|"
            r"what are (?:your|valence's) (?:capabilities|features|strengths)|what are you capable of|who are you)"
            r"(?: here| locally)?",conversation.language.normalize(original).casefold()))
        improvement_readonly=improvement_readonly or native_capabilities or bool(education_dialogue.concept(original))
        if native_capabilities:q=conversation.canonical(original,planner,compose=False)
        if profile=="n2" and not input_request and not repo_request and not restricted_readonly and not improvement_readonly and not original.lower().startswith("engineer {"):
            raise ValueError("Neutrino requires an explicit adaptive engineer plan")
        if profile=="femto" and not input_request and not repo_request and not restricted_readonly and not improvement_readonly:
            try: trial=json.loads(original[len("engineer "):]) if original.lower().startswith("engineer {") else None
            except ValueError: trial=None
            if type(trial) is not dict or set(trial)!={"goal","specs","routing_scope","adaptive"} or trial["adaptive"] is not True:
                raise ValueError("FEMTO requires an explicit adaptive engineer trial; trusted runtime held")
        if requested in ("auto","CPU") and frame.get("repair") and same_requested:
            repair=conversation.repair_request(q,frame["repair"])
            if repair:q="Engineer "+json.dumps(repair)
        if requested in ("auto","CPU") and q.lower() in ("let's try it","let’s try it","try it","go ahead","how would you do it?","explain the plan","continue from where we left off") and last.get("draft"):
            q="continue"
        group=q.casefold() in ("all three","do all three","use all three")
        import record_flow
        revised=record_flow.correction(last,q)
        resume=group or q.lower() in ("same model","continue","same again","keep going","try again","resume the plan")
        prior=db.execute("select * from drafts where id=?",(last.get("draft"),)).fetchone() if resume or revised else None
        if revised and prior and same_requested and prior["expires"]>time.time() and (
                seconds,d["priority"],profile)==(prior["seconds"],prior["priority"],last.get("profile")):
            q=revised
        elif revised:q="Which prior record change?"
        if resume:
            if (prior and same_requested and (not group or len(last.get("routes",[]))==3 or len(last.get("clauses",[]))==3) and prior["expires"]>time.time() and last.get("request") and
                (seconds,d["priority"],profile)==(prior["seconds"],prior["priority"],last.get("profile"))):
                q=last["request"]
            else:history=[]
        with db:
            db.execute("""delete from drafts where expires<=? or id in (select json_extract(meta,'$.draft')
                from dialog where coalesce(json_extract(meta,'$.thread'),'main')=?)""",(time.time(),s.thread))
            config={k:d[k] for k in ("seconds","model","workspace","priority")}
            db.execute("""insert into conversations values(?,null,?,?) on conflict(id) do update
                set updated=excluded.updated,settings=excluded.settings""",(s.thread,time.time(),json.dumps(config)))
            for k in config if s.thread=="main" else ():
                db.execute("insert or replace into settings values(?,?)",(k,d[k]))
        post(s,db,"user",d["text"].strip(),dict(workspace_id=workspace_id,space=space))
        language_review=None
        if guide_generic:
            guided_note(db,s,space,requested,original,"Use the exact guided card to confirm a ready plan. Generic approval cannot authorize a read.",held=True)
            return guided_response(db,s,space,"held")
        if guide_candidate:
            try:
                guided_review.begin(db,s,space,d.get("input_selection_id"),d.get("member_set_revision"),d["text"],manual=False)
                guided_note(db,s,space,requested,original,"Review or complete the exact selected-source plan in the guided card. No contents read.")
                return guided_response(db,s,space,"proposal")
            except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,sqlite3.Error):
                guided_note(db,s,space,requested,original,"I cannot bind the complete request to these supported selected sources. Choose the exact files and one bounded read-only operation. No contents read.",held=True)
                return guided_response(db,s,space,"held")
        if knowledge_request:
            try:
                import selected_knowledge
                binding=selected_knowledge.prepare(db,s,space,d.get("input_selection_id"),d.get("member_set_revision"),original)
                review=project_review.run(s,db,space,d.get("input_selection_id"),original,
                    original_request=original,knowledge_binding=binding)
            except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,sqlite3.Error) as exc:
                restart=isinstance(exc,getattr(sys.modules.get("selected_knowledge"),"ImplementationDrift",()))
                review=dict(status="held",tool="Selected knowledge review",model=None,authority=False,live=False,
                    promoted=False,independently_tested=False,checks=[],elapsed_ms=0,
                    next=("Knowledge implementation changed or its load identity is unavailable. Restart Valence. No work authorized."
                          if restart else "Check the current exact member set, revision and supported typed knowledge operation. No work authorized."))
        elif member_request:
            try:
                binding=selected_member_study.prepare(db,s,space,d.get("input_selection_id"),d.get("member_set_revision"),original)
                review=project_review.run(s,db,space,d.get("input_selection_id"),binding["goal"],
                    original_request=original,member_binding=binding)
            except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,sqlite3.Error) as exc:
                review=dict(status="held",tool="Selected member study",model=None,authority=False,live=False,
                    promoted=False,independently_tested=False,checks=[],elapsed_ms=0,
                    next="Check the exact selected members, revision and typed study. No work authorized.")
        elif not project_request and "input_selection_id" in d:
            # Only current native selection metadata, never a guessed path,
            # content, prior context or replacement identifier.
            item=selected_input.current(db,s,space)
            if item and d["input_selection_id"]==item["id"]:
                import work_compiler
                proposed=selected_language.parse(original,item,repo_intake.FILES,work_compiler.sequence)
                if selected_language.allowed(original,proposed,planner.blocked,conversation.language):
                    language_review=proposed
                elif proposed:
                    language_review=selected_language.clarify("Which single supported local read do you want? Commands and external actions are held.")
        if knowledge_request or member_request or project_request or language_review and "goal" in language_review:
            if knowledge_request:goal=original
            elif member_request:
                goal=review.get("member_study",{}).get("canonical",original)
            else:
                goal=(language_review["goal"] if language_review else
                      original.removeprefix("/project ") if original.startswith("/project ") else "")
                review=project_review.run(s,db,space,d.get("input_selection_id"),goal,
                                          original_request=original if language_review else None)
            held=review["status"]=="held"
            meta=dict(space=space,workspace_id=workspace_id,profile="CPU",message=e.digest(original),
                      resolution="hold" if held else "discuss",unresolved=held,verified=False,
                      authority=False,frame={},selected_input_status=review["status"])
            meta["routing"]=auto_routing.receipt(requested,original,goal if language_review or member_request or knowledge_request else original,meta)
            meta["routing"]["reason"]="Local project review only. No model or job."
            conversation.record(db,s,meta)
            # Keep selected contents out of history, follow-up context and provider drafts.
            post(s,db,"assistant",f'{review["tool"]} | {review["status"]} | {review["elapsed_ms"]} ms. '
                 + ("Review held. Check the local result." if held else "Local review only. No changes applied."),meta)
            return dict(state(db,s),project_review=review)
        # A selected input is metadata-only, never inherited path access,
        # automatic content, tool dispatch, model context or job authority.
        # A stale/foreign/missing token cannot fall through to another route.
        if input_request:
            selection=selected_input.chat(db,s,space,d.get("input_selection_id"),original)
            complete=selection["status"]=="metadata_only"
            clarify=language_review.get("clarify") if language_review and complete else None
            meta=dict(space=space,workspace_id=workspace_id,profile="CPU",message=e.digest(original),
                      resolution="clarify" if clarify else "discuss" if complete else "hold",unresolved=not complete or bool(clarify),verified=False,authority=False,
                      frame={},selected_input_status=selection["status"],
                      evidence=[dict(source="Native selected input metadata",status="No contents read or work authorized")] if complete else [])
            # An unresolved request must not return the active chip's metadata
            # as if it belonged to the ambiguous or different requested source.
            if complete and not clarify:meta["selected_input"]=selection["selection"]
            meta["routing"]=auto_routing.receipt(requested,original,original,meta)
            meta["routing"]["reason"]="Selected input metadata only. No model, read, grant or job."
            conversation.record(db,s,meta)
            post(s,db,"assistant",clarify+" No contents or child paths were read." if clarify else selection["reason"],meta)
            return state(db,s)
        # Compound previews are deliberately not drafts: no start token exists.
        import compound_preview
        # Repository onboarding is a non-executing static receipt, never a
        # native Start token, job, path grant, adapter registration or model.
        # Exact explicit onboarding uses the currently selected workspace;
        # prior job/project context cannot add a source or authorize a change.
        if repo_request:
            if repo_request["kind"]=="held" or restricted_readonly:
                report=repo_intake.held("This request does not bind a supported benign read-only repository onboarding scope.")
            elif repo_request["kind"]=="local":
                report=repo_intake.local(root,space,repo_request.get("purpose"))
            elif repo_request["kind"]=="github":
                report=repo_intake.github(repo_request["descriptor"])
            else:
                report=repo_intake.held()
            answer=repo_intake.render(report)
            complete=report["status"] in ("review_only","descriptor_only")
            meta=dict(space=space,workspace_id=workspace_id,profile="CPU",message=e.digest(original),
                      resolution="proposal" if complete else "hold",unresolved=not complete,verified=False,authority=False,
                      frame={},repository_onboarding={k:v for k,v in report.items() if k!="answer"},
                      evidence=[dict(source="Committed metadata",source_sha256=report["source_sha"],status="static review only")]
                               if report["status"]=="review_only" else
                               [dict(source="User-supplied GitHub descriptor",status="Unverified, no repository access")] if report["status"]=="descriptor_only" else [])
            meta["routing"]=auto_routing.receipt(requested,original,original,meta)
            meta["routing"]["reason"]="Read-only repository metadata or user-supplied descriptor only; no model or job."
            conversation.record(db,s,meta)
            post(s,db,"assistant",answer,meta)
            return state(db,s)
        # Whole-request supplied-literal arithmetic is a read-only native answer,
        # not a model, approval, job, or replacement for reviewed list analysis.
        if quantity_spec and not (resume or revised or restricted_readonly or improvement_readonly):
            complete=quantity_spec["status"]=="calculated"
            answer=quantity_spec["answer"]+("\nCalculated only from the values you supplied. No job started." if complete else
                                            "\nNo calculation or job started.")
            preview=conversation.suspend(frame)
            preview.setdefault("since",time.time())
            if not complete:preview["question"]=quantity_spec["answer"]
            meta=dict(space=space,workspace_id=workspace_id,profile=profile,message=e.digest(original),
                      resolution="discuss" if complete else "clarify",unresolved=not complete,
                      verified=False,frame=preview,quantitative_request={k:v for k,v in quantity_spec.items() if k!="answer"},
                      evidence=[dict(source="Supplied literal values",input_sha256=quantity_spec["input_sha256"],
                                     status="deterministic arithmetic, not independent job replay")] if complete else [])
            meta["routing"]=auto_routing.receipt(requested,original,original,meta)
            meta["routing"]["reason"]=("Exact rational arithmetic on the supplied literal inputs; no model or job." if complete else
                                       "A quantitative operand or unit is missing or ambiguous; no model or job.")
            conversation.record(db,s,meta)
            post(s,db,"assistant",answer,meta)
            return state(db,s)
        if compound_preview.attempted(q) and not resume and not revised and not restricted_readonly:
            meta=dict(space=space,workspace_id=workspace_id,request=q,profile=profile,
                      resolution="compound_preview",unresolved=False)
            try:
                plans,batch=compound_preview.preview(s,q,space,Path(spaces(root)[space]),
                                                      profile,seconds,d["priority"])
                answer=planner.preview(plans,space,seconds)
                meta.update(plans=plans,compound=batch,acceptance=[p["contract"] for p in plans])
                answer+="\nIndependent review previews only. No start token or approval. Submit each exact clause separately for its own fresh review."
            except (ValueError,KeyError,TypeError,OSError) as exc:
                meta.update(resolution="hold",unresolved=True)
                answer="Compound held: "+str(exc)[:200]+". No partial preview or new work authorized."
            meta["routing"]=auto_routing.receipt(requested,original,q,meta)
            post(s,db,"assistant",answer,meta)
            return state(db,s)
        if improvement_readonly or restricted_readonly or (requested in ("auto","CPU") and not (resume and history) and not revised):
            decision=conversation.respond(s,db,q,original,space,frame,inspect,planner)
            if restricted_readonly and not decision:
                decision=("Request held. No new action was authorized.",dict(resolution="hold",unresolved=False,frame={},
                    message=e.digest(original),evidence=[],confidence="high",explanation="Local safety boundary; no model or job."))
            if decision:
                answer,meta=decision
                meta.update(space=space,workspace_id=workspace_id,profile=profile)
                meta["routing"]=auto_routing.receipt(requested,original,q,meta)
                meta["routing"]["reason"]=meta.pop("explanation")
                conversation.record(db,s,meta)
                post(s,db,"assistant",answer,meta)
                return state(db,s)
        routes=planner.routes(q,history,space,interpret) if not resume else (last["routes"] if history else ["clarify"])
        lesson=conversation.lesson_input(q) if requested=="auto" else None
        if lesson:routes=["lesson"]
        auto_unsupported=not lesson and requested=="auto" and not resume and not revised and not auto_routing.admitted(q,routes,planner)
        if auto_unsupported:routes=["clarify"]
        route=routes[0]
        general_unresolved=(requested=="auto" and not numeric_spec and route in ("menu","clarify") and education_dialogue.general_question(original) and
                            not resume and not revised and not planner.blocked(original))
        if general_unresolved:route="clarify"
        # Native deterministic decisions always win. The disabled-by-default bridge
        # may only replace a non-executing Auto clarification, never a plan or hold.
        if requested=="auto" and route=="clarify" and not resume and not revised and not group and not planner.blocked(q):
            import semantic_bridge
            decision=semantic_bridge.decide(s,db,original,space,frame,inspect,planner)
            if decision:
                answer,meta=decision
                meta.update(space=space,workspace_id=workspace_id,profile=profile)
                meta["routing"]=auto_routing.receipt(requested,original,q,meta)
                if meta.get("explanation"):meta["routing"]["reason"]=meta.pop("explanation")
                conversation.record(db,s,meta)
                post(s,db,"assistant",answer,meta)
                return state(db,s)
        meta=dict(space=space,workspace_id=workspace_id,previous=last_version,
                  message=e.digest(d["text"].strip()),followup=d["text"].strip() if resume else None,
                  intent=intent_runtime.evidence(planner.guard_text(q)),resolution=route,unresolved=route=="clarify")
        if planner.blocked(q):
            meta.update(resolution="hold",unresolved=False)
        if route=="menu":
            meta["menu"]=intent_runtime.MENU
            answer="Choose by number\n"+"\n".join(f"{i}. {x}" for i,x in enumerate(intent_runtime.MENU,1))
        elif route in ("search","clarify","ideas"):
            if group:
                answer="Which three? I need a current three-part preview in this workspace. No jobs started."
            elif meta["resolution"]=="hold":
                answer="I cleared the pending preview. No new action was authorized. Existing jobs have separate pause and cancel controls."
            elif general_unresolved:
                meta["unresolved_reason"]="I don't have a verified answer to that general question from my local tools. If it is about a project, name the approved project; otherwise select an installed Bonsai checkpoint for a tentative local answer."
                answer=meta["unresolved_reason"]+" No work started."
            elif auto_unsupported:
                meta["unresolved_reason"]=auto_routing.clarification(original)
                answer=meta["unresolved_reason"]+" No new work authorized."
            elif route=="clarify" and (reason:=planner.unbound(q)):
                meta["unresolved_reason"]=reason
                answer=reason+" No new work authorized."
            elif route=="search":
                answer,meta["evidence"]=conversation.search(q)
                meta["unresolved"]=False
            elif profile!="CPU" and not resume and not planner.blocked(q):
                if re.search(r'(?i)engineer\s*\{|"(holdout|regressions)"',q):
                    raise ValueError("Repair contracts cannot be sent to advice")
                safe_history=conversation.safe_history(history,workspace_id,s.thread)
                try:
                    receipt=advice_worker.reply(profile,"Ideas" if route=="ideas" else "Ask",q,safe_history,seconds,allow_resource_fallback=True)
                    if type(receipt) is not dict or set(receipt)-advice_worker.PUBLIC_FIELDS:
                        raise ValueError("Unexpected local advice result fields")
                    import advice_claim_guard
                    advice_claim_guard.check(receipt.get("text"))
                    meta.update(receipt)
                except (ValueError,TimeoutError,OSError) as exc:
                    meta.update(resolution="hold",unresolved=False,unresolved_reason=str(exc)[:180])
                    import advice_claim_guard
                    if str(exc)==advice_claim_guard.HOLD_REASON:
                        answer=advice_claim_guard.USER_MESSAGE
                    else:
                        answer="Local advice held. "+meta["unresolved_reason"]+". Retry after resources recover or use Auto for tools."
                else:
                    meta.update(resolution="advice",unresolved=False)
                    status=meta.get("advice_status","answer")
                    label={"clarification":"Local advice only (clarification)",
                           "refusal":"Local advice only (limitation)"}.get(status,"Local advice only")
                    answer=label+" · "+meta.pop("text")
                    if meta.get("resource_fallback") and meta.get("model")!=profile:
                        answer=(f"Requested Bonsai {profile.upper()} could not fit the measured resource floor; "
                                f"Bonsai {meta['model'].upper()} handled this local advice instead. "
                                f"{meta['resource_fallback']}.\n"+answer)
                    with db:graph.record(db,"advice",meta.get("model",profile),meta,"hypothesis",{})
            elif requested=="auto" and route=="clarify":
                decision=conversation.structured(s,db,original,space,frame,inspect,planner,seconds)
                if decision:
                    answer,extra=decision
                    meta.update(extra)
                else:
                    meta["unresolved_reason"]=auto_routing.clarification(original)
                    answer=meta["unresolved_reason"]+" No new work authorized."
            else:
                answer=("Try measuring repeated Knowledge reads, repairing Python warnings, or building a research reporting helper."
                    if route=="ideas" else "Which project and result should I preview? Type Options for registered choices. No new work authorized.")
        else:
            plans=[]
            try:
                for name in routes:
                    if name=="lesson":plans.append(conversation.lesson_plan(s,lesson))
                    else:plans.extend(planner.compile_goal(s,q,name,Path(spaces(root)[space]),profile))
                for i,p in enumerate(plans):
                    p["grant_revision"]=f.boundary.grant_revision(root,p)
                    p["contract"]=planner.envelope(p,q,seconds,d["priority"]-i)
                    f.validate(p,s.actions)
                    f.boundary.authorize(s.root,p)
                if resume and (plans!=json.loads(prior["plan"]) or [s.pins(p) for p in plans]!=json.loads(prior["pins"])):
                    raise ValueError("The last plan changed. Describe the goal again for a fresh preview.")
                if revised:
                    old=json.loads(prior["plan"])[0]
                    params=lambda p:{k:v for k,v in p["tasks"][0]["params"].items() if k!="request"}
                    if (params(plans[0])!=params(old) or plans[0]["grant_revision"]!=old["grant_revision"]
                        or [s.pins(plans[0])]!=json.loads(prior["pins"])):
                        raise ValueError("Source or scope changed. Name both targets again.")
                    meta["correction"]=dict(original=last["request"],decision=d["text"].strip())
            except (ValueError,KeyError,TypeError,PermissionError) as exc:
                reason=str(exc)[:200]
                if str(exc)=="Single review mission required":
                    reason="Operations need an isolated review. Preview each objective separately. No part was queued."
                meta.update(unresolved=True,resolution="clarify",unresolved_reason=reason)
                meta["routing"]=auto_routing.receipt(requested,original,q,meta)
                post(s,db,"assistant","Plan held. "+reason,meta)
                return state(db,s)
            meta["clauses"]=[dict(action=n["recipe"],target=space,after=n["after"],condition=n["gate"],
                 input=n["input"],checkpoint=n["review"]) for plan in plans for n in plan.get("mission",{}).get("nodes",[])]
            token=uuid.uuid4().hex
            with db:db.execute("insert into drafts values(?,?,?,?,?,?)",
                (token,json.dumps(plans),json.dumps([s.pins(p) for p in plans]),seconds,d["priority"],time.time()+600))
            if (history and history[-1]["meta"].get("menu")==intent_runtime.MENU and
                history[-1]["meta"].get("space")==space and len(q.split())<=6 and
                re.search(r"(?i)\b(\d+|one|two|three|four|five|first|second|third|fourth|fifth)\b",q)):
                meta.update(menu=intent_runtime.MENU,selection=q)
            meta.update(draft=token,route=route,routes=routes,plans=plans,acceptance=[p["contract"] for p in plans],
                request=q,profile=profile,goal_id=e.digest([workspace_id,routes,q]),resumed=resume)
            answer=planner.preview(plans,space,seconds)
            if numeric_spec:
                meta["numeric_request"]={k:v for k,v in numeric_spec.items() if k!="canonical"}
                answer+="\n"+numeric_intake.preview_note(numeric_spec)
            if route=="records":
                import record_experience
                meta["experience"]=record_experience.retrieve(s,db,plans[0]["mission"]["spec"]["family"])
                if meta["experience"]:answer+="\nPrevious check · "+meta["experience"][0]["lesson"]
        conversation.interrupted(meta,frame)
        if meta.get("unresolved"):
            meta["frame"].setdefault("question",answer[:300])
        if meta.get("draft"):
            meta["frame"]=dict(preview=True,objective=plans[0]["objective"][:180],since=time.time())
        meta["routing"]=auto_routing.receipt(requested,original,q,meta)
        if meta.get("explanation"):meta["routing"]["reason"]=meta.pop("explanation")
        if meta.get("resource_fallback") and meta.get("model")!=profile:
            meta["routing"]["resource_fallback"]=meta["resource_fallback"]
            meta["routing"]["reason"]=(f"Requested {profile.upper()} held for measured resource pressure; "
                                       f"used {meta['model'].upper()} for advice only. "+meta["resource_fallback"])
        conversation.record(db,s,meta)
        post(s,db,"assistant",answer,meta)
        return state(db,s)
