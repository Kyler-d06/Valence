"""Foreground completion of an approved constants preview. No execution or deployment."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

import capacity
import constant_referee
import discovery
import guided_constants as constants
import guided_review
import project_operations as operations
import project_study as study
from project_study import digest,encode
import project_version_guard as versions
import resources
import result_shelf as shelf
import review_file as storage
import selected_input as selection

OPS=("copy-prepare","copy-confirm","copy-cancel","copy-open","copy-withdraw")
BASE={"op","thread","workspace","input_selection_id"}
SCHEMA="verified-constants-copy/1"
INTENT_SCHEMA="working-copy-intent/1"
try:
    LOAD=digest(Path(__file__).read_bytes())
except OSError:
    LOAD=None


def need(ok):
    if not ok:raise ValueError("Exact working copy unavailable.")


def seal(value):
    return digest(encode(value))


def pins():
    need(LOAD and storage.LOAD and digest(Path(__file__).read_bytes())==LOAD
         and digest(Path(storage.__file__).read_bytes())==storage.LOAD
         and shelf._LOAD and digest(Path(shelf.__file__).read_bytes())==shelf._LOAD)
    return seal([LOAD,storage.LOAD,shelf._LOAD,guided_review.identity(file=True)])


def remember(db,s,binding,origin,receipt):
    public=guided_review.validate_origin(origin,binding)
    need(os.name=="nt" and public["schema"]=="guided-constants-origin/1" and receipt["status"]=="review")
    result=receipt["result"]
    proof=result["verification"]
    need(result["applied"] is False and proof["matched"] is True and proof["reverse_exact"] is True
         and proof["source_unchanged"] is True and result["source"]["selection_id"]==public["parent"])
    constants.recheck(db,s,binding["snapshot"],result["source"]["sha256"])
    # Do not advertise a working-copy ticket for cloud-synced or otherwise
    # unavailable custody. The independently checked preview still exists.
    with storage.locked(s.root) as chain:
        destination(s,binding["snapshot"],chain)
    ticket=dict(schema="constants-copy-ticket/1",id=uuid.uuid4().hex,expires_at=public["expires_at"],
                plan_sha=public["plan_sha"],binding_sha=public["binding_sha"],origin_sha=public["origin_sha"],
                source_sha256=result["source"]["sha256"],candidate_sha256=result["candidate_sha256"],
                diff_sha256=proof["diff_sha256"],rollback_sha256=proof["rollback_sha256"])
    shelf.cache(s,ticket["expires_at"],dict(ticket=ticket,binding=binding,patch=result,implementation=pins()))
    return ticket


def active(db,s,d):
    state=shelf.cached(s)
    ticket=state["ticket"];binding=state["binding"];snap=binding["snapshot"]
    need(ticket["schema"]=="constants-copy-ticket/1" and state["implementation"]==pins()
         and ticket["binding_sha"]==seal(binding) and ticket["plan_sha"]==seal(binding["plan"])
         and snap["parent"]==d["input_selection_id"] and snap["thread"]==s.thread and snap["workspace"]==d["workspace"])
    constants.recheck(db,s,snap,ticket["source_sha256"])
    return state


def destination(s,snap,chain):
    root,scope=selection.workspace_scope(s.root,snap["workspace"])
    need(scope==snap["scope"] and not root.is_relative_to(s.root) and not s.root.is_relative_to(root))
    need(not any(part.lower().startswith(("onedrive","dropbox","google drive","icloud")) for part in s.root.parts))
    # Stable across an explicit reselection of the same physical source and
    # unchanged grant. A different selection token still needs fresh consent.
    owner=seal([SCHEMA,str(s.root),chain,s.thread,snap["workspace"],scope,snap["path"],snap["identity"]])
    return owner,storage.child(s.root,"review-"+owner+".py")


class Pending(ValueError):
    def __init__(self,kind,state="pending"):
        self.kind=kind
        self.state=state


def pending(db,owner):
    if not db.execute("select 1 from sqlite_master where type='table' and name='working_copy_intents'").fetchone():
        return
    row=db.execute("select kind from working_copy_intents where owner=?",(owner,)).fetchone()
    if row:
        raise Pending(row[0] if row[0] in ("publish","withdraw") else "unknown")


def intent(db,owner,kind,data):
    # Metadata only. A pending record survives an interrupted file/SQLite
    # transaction and forbids implicit retries, overwrite or deletion.
    raw=encode(dict(schema=INTENT_SCHEMA,owner=owner,kind=kind,record=data))
    need(len(raw)<=16384)
    db.execute("""create table if not exists working_copy_intents(
        owner text primary key, kind text not null, payload blob not null)""")
    db.execute("insert into working_copy_intents values(?,?,?)",(owner,kind,raw))
    return raw


def update_intent(db,owner,kind,raw,data):
    updated=encode(dict(schema=INTENT_SCHEMA,owner=owner,kind=kind,record=data))
    need(len(updated)<=16384)
    need(db.execute("update working_copy_intents set payload=? where owner=? and kind=? and payload=?",
                    (updated,owner,kind,raw)).rowcount==1)
    return updated


def finish_intent(db,owner,kind,raw):
    need(db.execute("delete from working_copy_intents where owner=? and kind=? and payload=?",
                    (owner,kind,raw)).rowcount==1)


@contextmanager
def held_source(s,snap):
    path=Path(snap["path"])
    root,scope=selection.workspace_scope(s.root,snap["workspace"])
    need(scope==snap["scope"] and path.is_relative_to(root))
    expected=json.loads(snap["identity"])
    # Lock all source ancestors against rename before opening the exact leaf.
    # The source handle permits other readers, but not write/delete operations.
    with storage.locked(path.parent),storage.opened(path,"source") as source:
        need(source.source_metadata()==expected)
        need(selection.selection_identity(str(path),"file",root)==expected)
        yield source


def free(db,owner,target):
    pending(db,owner)
    storage.absent(target)
    need(not db.execute("select 1 from study_artifacts where owner=? and payload is not null",(owner,)).fetchone())


def prepare(db,s,d):
    state=active(db,s,d)
    ticket=state["ticket"];snap=state["binding"]["snapshot"]
    need(encode(d["ticket"])==encode(ticket) and "plan" not in state)
    with storage.locked(s.root) as chain:
        owner,target=destination(s,snap,chain)
        free(db,owner,target)
        temp=storage.child(s.root,"pending-"+owner+".tmp")
        storage.absent(temp)
    plan=dict(schema="constants-copy-plan/1",owner=owner,thread=s.thread,workspace=snap["workspace"],
              input_selection_id=snap["parent"],source=snap["path"],command=state["binding"]["original"],
              target=str(target),temporary=str(temp),expires_at=ticket["expires_at"],ticket=ticket,
              original_unchanged=True,synthetic_only=True,authority=False,execution=False)
    plan["plan_sha"]=seal(plan)
    shelf.cache(s,plan["expires_at"],dict(state,plan=plan))
    return dict(status="prepared",plan=plan,authority=False)


def approval(message,guard):
    guard()
    need(discovery.PICKER.acquire(False))
    try:
        guard()
        need(selection.confirm_review(message) is True)
    finally:
        discovery.PICKER.release()
    guard()


def calculate(path,raw,slots,expected):
    goal=expected["command"].removeprefix("/project ")
    match=operations.CHANGE.fullmatch(goal)
    need(match and constants.initial(goal)==slots and digest(raw)==expected["source_sha256"])
    patch=operations.patch(path,raw,match)
    proof=constants.verify(path,raw,slots,patch)
    need(patch["candidate_sha256"]==expected["candidate_sha256"]
         and proof["diff_sha256"]==expected["diff_sha256"] and proof["rollback_sha256"]==expected["rollback_sha256"])
    candidate=constant_referee.replay(path.name,raw,patch["diff"],proof["changed_line"])
    return candidate,patch,proof


def check_copy(handle,path,raw,candidate,slots,patch,proof):
    actual=handle.read()
    need(actual==candidate and digest(actual)==patch["candidate_sha256"])
    line=proof["changed_line"]
    entries=constant_referee.assignments(raw)
    entries[slots["name"]]=(line,int(slots["expected"]))
    need(constant_referee.assignments(actual)==entries
         and constant_referee.replay(path.name,actual,patch["rollback"],line)==raw)


def final_guard(db,s,snap,row,source,raw,deadline,implementation):
    # No cleanup-capable selection.current call inside a ledger transaction.
    study.bound(db,s,row)
    root,scope=selection.workspace_scope(s.root,snap["workspace"])
    need(scope==snap["scope"] and selection.selection_identity(snap["path"],"file",root)==json.loads(snap["identity"]))
    need(db.execute("select 1 from project_version where thread=? and selection_id=? and pin=?",
                    (s.thread,snap["parent"],digest(raw))).fetchone())
    need(source.source_metadata()==json.loads(snap["identity"])
         and source.read()==raw and pins()==implementation and time.time()<deadline)


def confirm(db,s,d,state):
    plan=state["plan"];ticket=state["ticket"];binding=state["binding"];snap=binding["snapshot"]
    slots=binding["plan"]["slots"];path=Path(snap["path"])
    deadline=plan["expires_at"];implementation=state["implementation"]
    def guard():
        need(time.time()<deadline and implementation==pins())
        constants.recheck(db,s,snap,ticket["source_sha256"])
    def targets(chain):
        owner,target=destination(s,snap,chain)
        temp=storage.child(s.root,"pending-"+owner+".tmp")
        need(owner==plan["owner"] and str(target)==plan["target"] and str(temp)==plan["temporary"])
        free(db,owner,target);storage.absent(temp)
        return owner,target,temp
    with storage.locked(s.root) as chain:owner,target,temp=targets(chain)
    message=("Confirm owned synthetic constants only. Reread this exact source and retain one verified working copy "
             "in the local ledger after selection expiry? No overwrite, execution, or change to the original. "
             "Removal requires the exact receipt, unchanged source and separate confirmation.\n"+
             f"{s.thread} / {snap['workspace']} / {snap['parent']} / expires {deadline}\n"
             f"Source {path}\nSHA-256 {ticket['source_sha256']}\nTarget {target}\n"
             f"Candidate SHA-256 {ticket['candidate_sha256']}\nTemporary {temp.name}\n"
             f"Plan SHA-256 {plan['plan_sha']}\n{plan['command']}\nExact patch\n"+state["patch"]["diff"])
    approval(message,guard)
    capacity.admit(s.root)
    with storage.locked(s.root) as chain,held_source(s,snap) as source:
        owner,target,temp=targets(chain)
        guard()
        raw=source.read()
        need(source.source_metadata()==json.loads(snap["identity"]))
        candidate,patch,proof=calculate(path,raw,slots,dict(ticket,command=plan["command"]))
        need(all(encode(v)==encode(state["patch"][k]) for k,v in patch.items()))
        guard()
        row=selection._row(db,s)
        info=dict(plan_sha=plan["plan_sha"],source_sha256=digest(raw),
                candidate_sha256=digest(candidate),filename=target.name,temporary=temp.name)
        try:
            with db:
                db.execute("begin immediate")
                pending(db,owner)
                final_guard(db,s,snap,row,source,raw,deadline,implementation)
                journal=intent(db,owner,"publish",info)
        except sqlite3.Error as exc:
            # A SQLite commit error does not establish whether the pending
            # record committed. No file creation or retry is authorized.
            raise Pending("publish","outcome_uncertain") from exc
        try:
            def record_identity(identity):
                nonlocal journal
                with db:
                    db.execute("begin immediate")
                    journal=update_intent(db,owner,"publish",journal,dict(info,identity=identity))
            with storage.publish(s.root,temp,target,candidate,record_identity) as (handle,identity):
                check_copy(handle,path,raw,candidate,slots,patch,proof)
                receipt=dict(schema=SCHEMA,owner=owner,filename=target.name,identity=identity,command=plan["command"],
                             source_sha256=digest(raw),candidate_sha256=digest(candidate),diff_sha256=proof["diff_sha256"],
                             rollback_sha256=proof["rollback_sha256"],plan_sha=plan["plan_sha"],implementation=implementation,
                             created_ns=str(time.time_ns()),synthetic_only=True,authority=False,execution=False,original_unchanged=True)
                payload=encode(receipt);key=digest(payload)
                with db:
                    db.execute("begin immediate")
                    need(not db.execute("select 1 from study_artifacts where owner=? and payload is not null",(owner,)).fetchone())
                    db.execute("insert into study_artifacts values(?,?,?)",(key,owner,payload))
                    final_guard(db,s,snap,row,source,raw,deadline,implementation)
                    journal=update_intent(db,owner,"publish",journal,dict(info,identity=identity,receipt_id=key))
            # The published handle has closed successfully. Only now may the
            # durable pending intent be cleared and success returned.
            with db:
                db.execute("begin immediate")
                finish_intent(db,owner,"publish",journal)
        except (ValueError,KeyError,TypeError,RuntimeError,OSError,sqlite3.Error) as exc:
            raise Pending("publish","outcome_uncertain") from exc
    return dict(status="created",receipt_id=key,receipt=receipt,target=str(target),authority=False)


def history(db,s,d):
    key=d["receipt_id"];withdraw=d["op"]=="copy-withdraw"
    need(type(key) is str and shelf.HASH.fullmatch(key))
    snap=constants.snapshot(db,s,d["workspace"],d["input_selection_id"])
    path=Path(snap["path"]);deadline=snap["expires_at"];implementation=pins()
    with storage.locked(s.root) as chain:
        owner,target=destination(s,snap,chain)
    pending(db,owner)
    def lookup():
        record=db.execute("""select payload from study_artifacts where owner=? and id=?
                         and typeof(payload)='blob' and length(payload) between 1 and 4096""",(owner,key)).fetchone()
        need(record and digest(record[0])==key)
        return record[0]
    payload=lookup();r=json.loads(payload)
    hashes={"source_sha256","candidate_sha256","diff_sha256","rollback_sha256","plan_sha","implementation"}
    need(type(r) is dict and set(r)==hashes|{"schema","owner","filename","identity","command","created_ns",
         "synthetic_only","authority","execution","original_unchanged"})
    need(all(type(r[k]) is str and shelf.HASH.fullmatch(r[k]) for k in hashes))
    identity=r["identity"]
    need(type(identity) is dict and set(identity)=={"volume","index","created"} and type(identity["volume"]) is int
         and 0<=identity["volume"]<2**32 and all(type(n) is str and n.isascii() and n.isdecimal() and 1<=len(n)<=20
         for n in (identity["index"],identity["created"],r["created_ns"])))
    need(encode(r)==payload and r["schema"]==SCHEMA and r["owner"]==owner and r["filename"]==target.name
         and r["authority"] is False and r["execution"] is False and r["synthetic_only"] is True
         and r["original_unchanged"] is True and r["implementation"]==implementation
         and snap["prior_sha"] in (None,r["source_sha256"]))
    slots=constants.initial(r["command"])
    need(constants.compile_slots(slots,snap)["original"]==r["command"])
    def guard():
        pending(db,owner)
        constants.recheck(db,s,snap)
        need(lookup()==payload and pins()==implementation)
    action="Permanently remove only this exact retained synthetic copy" if withdraw else "Reopen and verify this retained synthetic copy"
    approval(f"{action}? Reread and check both files. Original unchanged. No execution.\n"
             f"{s.thread} / {snap['workspace']} / {snap['parent']} / expires {deadline}\n{path}\n{target}\n"
             f"Receipt {key}\n"+payload.decode(),guard)
    capacity.admit(s.root)
    with storage.locked(s.root) as chain,held_source(s,snap) as source:
        need(destination(s,snap,chain)==(owner,target))
        guard()
        raw=source.read()
        need(source.source_metadata()==json.loads(snap["identity"]))
        candidate,patch,proof=calculate(path,raw,slots,r)
        guard()
        versions.bind(db,s.thread,snap["parent"],digest(raw))
        row=selection._row(db,s)
        committed=False
        try:
            with storage.opened(target,"withdraw" if withdraw else "open") as handle:
                need(handle.identity()==r["identity"])
                check_copy(handle,path,raw,candidate,slots,patch,proof)
                with db:
                    db.execute("begin immediate")
                    pending(db,owner)
                    need(lookup()==payload)
                    final_guard(db,s,snap,row,source,raw,deadline,implementation)
                    if withdraw:
                        journal=intent(db,owner,"withdraw",dict(receipt_id=key,receipt=r))
                        need(db.execute("update study_artifacts set payload=null where owner=? and id=? and payload=?",
                                        (owner,key,payload)).rowcount==1)
                # Only a successful commit permits irreversible removal.
                if withdraw:
                    committed=True
                    handle.discard(r["identity"])
            if withdraw:
                storage.absent(target)
                with db:
                    db.execute("begin immediate")
                    finish_intent(db,owner,"withdraw",journal)
        except (ValueError,KeyError,TypeError,RuntimeError,OSError,sqlite3.Error) as exc:
            # A commit exception is ambiguous; do not attempt cleanup or
            # restore a receipt without independent reconciliation.
            if withdraw and (committed or isinstance(exc,sqlite3.Error)):
                raise Pending("withdraw","outcome_uncertain") from exc
            raise
    return dict(status="withdrawn" if withdraw else "verified",receipt_id=key,target=str(target),
                receipt=r,verification=proof,authority=False)


def manage(db,s,d):
    try:
        op=d["op"]
        fields={"copy-prepare":"ticket","copy-confirm":"plan","copy-cancel":"plan",
                "copy-open":"receipt_id","copy-withdraw":"receipt_id"}
        need(op in OPS and set(d)==BASE|{fields[op]} and d["thread"]==s.thread and not s.inspection)
        if op=="copy-prepare":return prepare(db,s,d)
        if op in ("copy-confirm","copy-cancel"):
            state=active(db,s,d)
            need(encode(state["plan"])==encode(d["plan"]))
            shelf.forget(s)
            if op=="copy-cancel":return dict(status="cancelled",authority=False)
        with storage.locked(s.root):
            lock=storage.child(s.root,"scheduler.lock")
            try:selection._plain(lock)
            except FileNotFoundError:storage.absent(lock)
        with resources.reserve(s.root,"scheduler","Verified working copy"):
            capacity.admit(s.root)
            return confirm(db,s,d,state) if op=="copy-confirm" else history(db,s,d)
    except Pending as blocked:
        return dict(status="held",authority=False,recovery=dict(kind=blocked.kind,
            state=blocked.state,automatic_cleanup=False,
            reason="An interrupted working-copy transaction needs separate exact receipt/file review. No retry or deletion."))
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,RuntimeError,OSError,sqlite3.Error,
            OverflowError,resources.Occupied):
        return dict(status="held",authority=False)
