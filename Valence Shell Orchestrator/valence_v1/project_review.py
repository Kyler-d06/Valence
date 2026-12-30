"""One-shot native consent around selected-input reviews. No durable read token."""
import json
from hashlib import sha256
from pathlib import Path
import re
import sqlite3
import time

import capacity
import discovery
import planner
import project_operations as ops
import project_version_guard as versions
from project_operations import require
import repo_intake
import resources
import selected_input as selection

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None


SCHEMA = """
create table if not exists study_versions(
    selection_id text, name text, pin text not null, primary key(selection_id,name)
);
create table if not exists study_artifacts(id text primary key,owner text not null,payload blob);
create trigger if not exists clear_study_versions after delete on chat_selected_input
begin delete from study_versions where selection_id=old.selection_id; end;
create trigger if not exists replace_study_versions after insert on chat_selected_input
begin delete from study_versions where selection_id not in (select selection_id from chat_selected_input); end;
create table if not exists project_version(
    thread text primary key, selection_id text, pin text
);
create trigger if not exists clear_project_version after delete on chat_selected_input
begin delete from project_version where selection_id=old.selection_id; end;
create trigger if not exists replace_project_version after insert on chat_selected_input
begin delete from project_version where thread=new.thread; end;
create table if not exists pending_project_lessons(
    digest text primary key, thread text, workspace text, source_sha text, packet text
);
"""


def run(s, db, workspace, token, goal, original_request=None, member_binding=None, knowledge_binding=None, guided_origin=None, keep_checks=None, constant_binding=None):
    started = time.monotonic()
    receipt = dict(status="held", tool="project review", model=None, authority=False,
                   live=False, promoted=False, independently_tested=False, checks=[])
    try:
        require(not s.inspection and type(token) is str and selection.ID.fullmatch(token),
                "Select an item in this conversation and approved workspace.")
        bindings=sum(x is not None for x in (member_binding,knowledge_binding,constant_binding))
        require(bindings<=1 and (guided_origin is None or bindings==1),"Choose one exact review type.")
        approved_sha=None
        if constant_binding is not None:
            import guided_constants
            require(guided_origin is not None and constant_binding["schema"]==guided_constants.BINDING
                    and goal==constant_binding["goal"] and original_request==constant_binding["original"]
                    and original_request=="/project "+goal and ops.CHANGE.fullmatch(goal)
                    and token==constant_binding["snapshot"]["parent"] and workspace==constant_binding["snapshot"]["workspace"],
                    "Constants preview requires the exact guided plan.")
        if keep_checks is not None:
            require(member_binding is not None and member_binding["plan"]["stage"] is True and guided_origin is None,
                    "Keep requires an exact staged member plan.")
        origin_public=None
        def current():
            item = selection.current(db,s,workspace)
            require(item and item["id"]==token, "Selection expired, revoked or changed. Select again.")
            if constant_binding is not None:
                import guided_review
                guided_review.validate_origin(guided_origin,constant_binding)
                guided_constants.recheck(db,s,constant_binding["snapshot"],approved_sha)
            if member_binding is not None:
                import selected_member_study
                selected_member_study.recheck(db,s,member_binding)
                if keep_checks is not None:keep_checks.guard()
                if guided_origin is not None:
                    import guided_review
                    guided_review.validate_origin(guided_origin,member_binding)
            if knowledge_binding is not None:
                import selected_knowledge
                selected_knowledge.recheck(db,s,knowledge_binding)
                if guided_origin is not None:
                    import guided_review
                    guided_review.validate_origin(guided_origin,knowledge_binding)
            return item
        item = current()
        row = selection._row(db,s)
        path = Path(row["path"])
        require(not repo_intake._RESTRICTED.search(str(path)) and not repo_intake._RESTRICTED.search(workspace),
                "Choose a benign project for local review.")
        # The native launcher may label workspaces with absolute paths. Bind
        # static admission to the already validated mapping digest, never a label.
        scope = row["scope"]
        require(goal.isprintable() and 1<=len(goal)<=500 and (knowledge_binding is not None or not planner.blocked(goal)),
                "Use one supported local review request.")
        if knowledge_binding is not None:
            import selected_knowledge
            require(original_request==knowledge_binding["original"] and goal==original_request,
                    "Exact typed selected knowledge request changed.")
            receipt["knowledge_plan"]=selected_knowledge.preview(knowledge_binding)
            receipt["interpretation"]=dict(original=original_request,canonical=goal,authority=False,execution=False)
            if guided_origin is not None:
                import guided_review
                origin_public=guided_review.validate_origin(guided_origin,knowledge_binding)
                receipt["guided_origin"]=origin_public
                receipt["interpretation"]=dict(original=origin_public["original"],canonical=goal,
                    native_typed_request=original_request,authority=False,execution=False)
            receipt["intent_scope"]=dict(operation="knowledge_review",arguments=knowledge_binding["plan"]["sources"],
                    selection=token,workspace=workspace,thread=s.thread,expires_at=item["expires_at"],content_read=True)
        elif member_binding is not None:
            import selected_member_study
            require(original_request==member_binding["original"] and goal==member_binding["goal"],
                    "Exact selected-member request changed.")
            receipt["member_study"]=selected_member_study.preview(member_binding)
            receipt["interpretation"]=dict(original=original_request,canonical=goal,authority=False,execution=False)
            if guided_origin is not None:
                import guided_review
                origin_public=guided_review.validate_origin(guided_origin,member_binding)
                receipt["guided_origin"]=origin_public
                receipt["interpretation"]=dict(original=origin_public["original"],canonical=goal,
                    native_typed_request=original_request,authority=False,execution=False)
            receipt["intent_scope"]=dict(operation="member_study",arguments=member_binding["plan"]["sources"],
                    selection=token,workspace=workspace,thread=s.thread,expires_at=item["expires_at"],content_read=True)
        elif constant_binding is not None:
            import guided_review
            origin_public=guided_review.validate_origin(guided_origin,constant_binding)
            receipt["guided_origin"]=origin_public
            receipt["constant_plan"]=constant_binding["plan"]
            receipt["interpretation"]=dict(original=origin_public["original"],canonical=original_request,
                                            authority=False,execution=False)
            receipt["intent_scope"]=dict(operation="constant_preview",selection=token,workspace=workspace,
                    thread=s.thread,source=item["name"],expires_at=origin_public["expires_at"],content_read=False)
        elif original_request is not None:
            require(type(original_request) is str and original_request.isprintable() and
                    1<=len(original_request)<=500,
                    "Use one supported local review request.")
            import selected_language,work_compiler,dialogue_language
            proposal=selected_language.parse(original_request,item,repo_intake.FILES,work_compiler.sequence)
            require(proposal and proposal.get("goal")==goal and
                    selected_language.allowed(original_request,proposal,planner.blocked,dialogue_language),
                    "The original request does not bind this exact local operation.")
            receipt["intent_scope"]=dict(operation=proposal["kind"],arguments=proposal["arguments"],
                        selection=token,workspace=workspace,thread=s.thread,source=item["name"],
                        expires_at=item["expires_at"],content_read=proposal["content_read"])
            receipt["interpretation"]=dict(original=original_request,canonical=goal,
                                           authority=False,execution=False)

        receipt["checks"].append("current selection")
        def consent(message):
            current()
            require(discovery.PICKER.acquire(False), "Finish the native chooser first.")
            try:
                if bindings:current()
                reviewed=(f"Your request: {original_request}\nLocal operation: {goal}" if original_request is not None else f"Your request: /project {goal}\nLocal operation: {goal}")
                if origin_public is not None:
                    reviewed=("Original guided request: ["+origin_public["original"]+"]"
                        +" ("+origin_public["origin_kind"]+")\nExplicit guided choices: "+json.dumps(origin_public["slots"],ensure_ascii=False)
                        +"\nUnresolved original: "+json.dumps(origin_public["unresolved"],ensure_ascii=False)
                        +"\nExplicit narrowed review accepted: "+str(origin_public["narrowing_accepted"])
                        +"\nExact canonical native operation: "+goal+"\nGuided origin SHA-256: "+origin_public["origin_sha"])
                    if constant_binding is not None:
                        reviewed+="\nExact command: "+original_request+"\nPlan SHA-256 "+origin_public["plan_sha"]
                        reviewed+="\nSource metadata: "+json.dumps(constant_binding["plan"]["source"],sort_keys=True)
                        reviewed+="\n"+guided_constants.LIMITS
                    if member_binding is not None:
                        reviewed+="\nExact ordinal request: "+original_request+"\n"+guided_review.guided_csv.LIMITS
                if keep_checks is not None:
                    reviewed+="\nKeep synthetic review only. Prior result SHA-256 "+keep_checks.result_sha
                require(selection.confirm_review(f"{workspace} / {s.thread}\n{path}\n{reviewed}\n\n{message}\n"
                        "Only approve benign material free of credentials. No uploads or project writes.") is True,
                        "Local confirmation declined or unavailable.")
            finally:
                discovery.PICKER.release()
            current()
            capacity.admit(s.root)
            receipt["checks"].append("native confirmation")
        def bind_version(pin):
            versions.bind(db,s.thread,token,pin)
            if "selection version pinned" not in receipt["checks"]:
                receipt["checks"].append("selection version pinned")
        def folder_version():
            return versions.approved_head(path,current,bind_version)
        with resources.reserve(s.root,"scheduler","Project review"):
            receipt["available_mib"] = capacity.admit(s.root)
            if knowledge_binding is not None:
                require(item["kind"]=="folder","Select the exact folder and members.")
                receipt["tool"]="Selected knowledge review"
                result=selected_knowledge.review(s,db,row,knowledge_binding,current,consent,receipt)
                require(len(json.dumps(result))<=100000,"Review exceeds chat limit. Narrow the input.")
                held=result["knowledge"]["status"]=="held"
                receipt.update(status="held" if held else "review",result=result,
                    next="Complete evidence held. Narrow or clarify the request." if held else "Review exact cited evidence. No contents stored or work authorized.")
                return receipt
            if goal.startswith(("study ","undo study ")):
                import project_study
                require(item["kind"]=="folder","Select the exact approved folder containing the named root files.")
                receipt["tool"]="Mission Compiler / selected study"
                if member_binding is not None:
                    import work_compiler
                    require(member_binding["plan"]==work_compiler.study(goal),"Typed member plan changed.")
                    consent(selected_member_study.confirmation(member_binding))
                    receipt["checks"].append("explicit member plan confirmation")
                    def member_guard():
                        selected_member_study.recheck(db,s,member_binding)
                        if keep_checks is not None:keep_checks.guard()
                    result=project_study.review(s,db,row,goal,current,consent,receipt,
                        member_guard=current if guided_origin is not None else member_guard,
                        **({"compare_review":keep_checks.compare} if keep_checks is not None else {}))
                else:
                    result=project_study.review(s,db,row,goal,current,consent,receipt)
                receipt.update(status="review",result=result,
                    next=result.get("artifact",{}).get("undo","Review the checked values and source lines. No deployment."))
                return receipt
            if goal.startswith("plan "):
                receipt["tool"]="Mission Compiler"
                result=ops.plan(s,goal[5:])
                receipt["checks"].append("registered types and compiler pins")
            elif item["kind"]=="folder" and (migration:=ops.MIGRATION.fullmatch(goal)):
                receipt["tool"]="coding.api.v1 / review.api.v1"
                def guard():
                    current()
                    capacity.admit(s.root)
                result=ops.migrate(path,scope,migration,consent,guard,folder_version)
                receipt["checks"].append("contained transform, compatibility witnesses and mutation controls")
            elif item["kind"]=="folder":
                m=re.fullmatch(r"(review repository|prepare adapter)(?: github (\S+) at ([a-f0-9]{40}))? (.+)",goal)
                require(m,"Name the exact committed files after review repository or prepare adapter.")
                names=m[4].split(" ")
                require(1<=len(names)<=8 and all(n in repo_intake.FILES and selection._safe_component(n) for n in names)
                        and len(set(names))==len(names), "Select up to eight distinct supported root files.")
                github=None
                if m[2]:
                    github=dict(repository=m[2],commit=m[3],license="unknown",purpose="local-utility")
                    require(repo_intake.github(github)["status"]=="descriptor_only","Check the GitHub owner/project and commit.")
                receipt["tool"]="repository admission" if m[1]=="review repository" else "native adapter proposal"
                consent("Allow static local Git metadata and tree queries plus committed and working bytes of "+
                        ", ".join(names)+"? No fetch. Review results appear locally.")
                capacity.admit(s.root)
                pin=folder_version()
                result=ops.repository(path,scope,names,m[1]=="prepare adapter",github,consent,pin,folder_version)
                receipt["checks"].append("committed and working bytes matched")
            else:
                term=re.fullmatch(r"(look up|extract) (.{1,100})",goal)
                patch=ops.CHANGE.fullmatch(goal)
                lesson=goal=="review demonstrations"
                suffix=path.suffix.lower()
                if patch:
                    require(suffix==".py", "Select the owned Python constants module.")
                    receipt["tool"]="owned constants patch"
                    request="Confirm ownership and approve a memory-only patch and the stated integer fixture?"
                elif lesson:
                    require(suffix==".json", "Select the demonstration JSON.")
                    receipt["tool"]="teacher gateway"
                    request="Review observed digit tables and store successful observations in the local pending ledger? Removal of the selection does not erase this record."
                else:
                    require(term or goal=="summarize document", "Choose summarize document, look up a phrase or extract a field. Extra actions are held.")
                    require(suffix in (".md",".txt"),"Select a UTF-8 .txt or .md manual.")
                    receipt["tool"]="line retrieval"
                    request="Show cited text from this file locally for this turn?"
                require(item["size_bytes"]<=131072,"Choose a file of at most 128 KiB.")
                consent(request+" Read this file only.")
                if constant_binding is not None:current()
                raw=discovery.read(path,131072)
                if constant_binding is not None:receipt["intent_scope"]["content_read"]=True
                current()
                bind_version(ops.repo.sha(raw))
                if constant_binding is not None:
                    approved_sha=sha256(raw).hexdigest()
                    current()
                if patch:
                    result=ops.patch(path,raw,patch)
                    receipt["checks"].append("AST fixture and untouched constants")
                    if constant_binding is not None:
                        result["verification"]=guided_constants.verify(path,raw,origin_public["slots"],result)
                        receipt["checks"].append("Forward and reverse byte replay and independent AST comparison")
                elif lesson:
                    result=ops.lesson(raw)
                    receipt["checks"].extend(result["checks"])
                else:
                    action={"extract":"fact","look up":"lookup"}[term[1]] if term else "summary"
                    result=ops.document(raw,action,term[2] if term else None)
                    receipt["checks"].append("source line reconciliation")
                current()
                require(discovery.read(path,131072)==raw,"Source changed during review.")
                if constant_binding is not None:
                    current()
                    result["verification"]["source_unchanged"]=True
                    receipt["checks"].append("Approved source reread unchanged")
                result["source"]=dict(name=path.name,sha256=approved_sha or ops.repo.sha(raw),selection_id=token,
                                      modified_at=item["modified_at"],workspace=workspace)
            current()
            if "commit" in result:
                require(item["kind"]=="folder" and folder_version()==result["commit"],
                        "Repository revision changed before review result.")
            require(len(json.dumps(result))<=100000,"Review exceeds chat limit. Narrow the input.")
            if receipt["tool"]=="teacher gateway":
                with db:
                    db.execute("insert or ignore into pending_project_lessons values(?,?,?,?,?)",
                               (ops.repo.digest(result),s.thread,workspace,result["source"]["sha256"],json.dumps(result)))
            receipt.update(status="review",result=result,
                           next="Review the evidence. Separate approval required for changes or deployment.")
            if constant_binding is not None:
                receipt["next"]="Review the forward and reverse diffs locally. Nothing applied or saved."
            if "transfer" in result:
                receipt["next"]=result["limitation"]
    except resources.Occupied as exc:
        receipt["next"]="Resource hold. Retry when available. "+str(exc)
    except (UnicodeError,json.JSONDecodeError,RecursionError,TypeError,KeyError,AttributeError,IndexError,
            sqlite3.Error,OSError,RuntimeError,OverflowError,SyntaxError):
        receipt["next"]="Check the selected source format, access and review limits."
    except ValueError as exc:
        receipt["next"]=str(exc)[:300]
    finally:
        receipt["elapsed_ms"]=round(1000*(time.monotonic()-started))
    return receipt
