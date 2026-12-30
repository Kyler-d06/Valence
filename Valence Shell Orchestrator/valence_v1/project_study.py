"""Foreground multi-source reviews using the selected folder and work ledger."""
import hashlib
import json
import re
import time
from pathlib import Path

import capacity
import discovery
import selected_input as selection
import study_records
import study_referee
import work_compiler
from project_operations import require

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None



def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def bound(db,s,row):
    valid=db.execute("""select 1 from chat_selected_input where thread=? and selection_id=?
                      and scope=? and workspace=? and path=? and kind=? and identity=?
                      and selected_at=? and expires_at=? and selected_at<=? and expires_at>?""",
                     (s.thread,row["selection_id"],row["scope"],row["workspace"],row["path"],row["kind"],
                      row["identity"],row["selected_at"],row["expires_at"],time.time(),time.time())).fetchone()
    require(valid,"Selection revoked, changed or expired.")


def version_record(name,identity,sha):
    return encode(dict(schema="study-source-pin/2",name=name,identity=identity,sha256=sha)).decode()


def previous_version(db,s,row,name,identity):
    """A prior content pin is not permission to read a changed source."""
    bound(db,s,row)
    previous=db.execute("select pin from study_versions where selection_id=? and name=?",
                        (row["selection_id"],name.casefold())).fetchone()
    if previous is None:
        return
    try:
        record=json.loads(previous[0])
        require(type(record) is dict and set(record)=={"schema","name","identity","sha256"}
                and record["schema"]=="study-source-pin/2" and record["name"]==name
                and type(record["sha256"]) is str and re.fullmatch(r"[a-f0-9]{64}",record["sha256"])
                and version_record(name,record["identity"],record["sha256"])==previous[0],
                "Prior source metadata pin unavailable. Reselect the folder.")
    except (ValueError,TypeError,KeyError):
        raise ValueError("Prior source metadata pin unavailable. Reselect the folder.")
    require(encode(record["identity"])==encode(identity),"Source identity changed since its first approved read. Reselect the folder.")
    return record["sha256"]


def pin(db,s,row,identities,hashes,member_guard=None):
    with db:
        db.execute("begin immediate")
        bound(db,s,row)
        if member_guard is not None:member_guard()
        for name,sha in hashes.items():
            key=(row["selection_id"],name.casefold())
            value=version_record(name,identities[name],sha)
            db.execute("insert or ignore into study_versions values(?,?,?)",(*key,value))
            previous=db.execute("select pin from study_versions where selection_id=? and name=?",key).fetchone()
            require(previous and previous[0]==value,"Source changed since its first approved read. Reselect the folder.")
        if member_guard is not None:member_guard()


def artifact_owners(s,row,folder,info):
    """Separate current authorization epoch from durable physical owner ID."""
    root,scope=selection.workspace_scope(s.root,row["workspace"])
    require(scope==row["scope"],"Workspace grant changed. Reselect the folder.")
    root_info=selection.selection_identity(str(root),"folder",root)
    require(selection.selection_identity(str(folder),"folder",root)==info,
            "Folder identity changed. Reselect the folder.")
    owner=digest(encode(["study-artifact-owner/2",s.thread,row["workspace"],
                         str(folder),info["device"],info["inode"],
                         str(root),root_info["device"],root_info["inode"]]))
    # No historic payload inference or migration. Old owner may withdraw only
    # if the original ownership epoch still exactly matches this selection.
    legacy=digest(encode([s.thread,row["scope"],str(folder),info["device"],info["inode"]]))
    return owner,legacy,root


def pending_reference(s,row,artifact_id):
    candidate=dict(schema="study-observation/1",artifact=artifact_id,
                   transfer="fresh independent cases required",authority=False,
                   limitations="Synthetic review only. No automatic teacher admission.")
    return (artifact_id,s.thread,row["workspace"],artifact_id,encode(candidate).decode())


def store(db,s,row,owner,artifact_id,payload,legacy_owner=None,member_guard=None):
    """Compare-and-insert or tombstone both records in one transaction."""
    with db:
        db.execute("begin immediate")
        bound(db,s,row)
        if member_guard is not None:member_guard()
        prior=db.execute("select owner,payload from study_artifacts where id=?",(artifact_id,)).fetchone()
        pending=db.execute("select digest,thread,workspace,source_sha,packet from pending_project_lessons where digest=?",
                           (artifact_id,)).fetchone()
        expected=pending_reference(s,row,artifact_id)
        exact_pending=pending is not None and tuple(pending)==expected
        if payload is None:
            require(prior and prior["owner"] in (owner,legacy_owner) and prior["payload"] is not None
                    and digest(prior["payload"])==artifact_id,"No matching intact staged artifact in this ownership scope. Legacy receipt recovery may require its original grant.")
            decoded=json.loads(prior["payload"])
            require(type(decoded) is dict and decoded.get("schema")=="synthetic-study/1"
                    and decoded.get("owner")==prior["owner"] and decoded.get("authority") is False,
                    "Staged artifact owner binding changed. No withdrawal applied.")
            require(exact_pending,"Pending teacher reference is missing or changed. No withdrawal or repair applied.")
            db.execute("update study_artifacts set payload=null where id=?",(artifact_id,))
            require(db.execute("delete from pending_project_lessons where digest=? and thread=? and workspace=?",
                               (artifact_id,s.thread,row["workspace"])).rowcount==1,
                    "Pending teacher reference changed. No withdrawal applied.")
        elif prior:
            require(prior["owner"]==owner and prior["payload"]==payload,
                    "This receipt was withdrawn or differs. No overwrite.")
            require(exact_pending,"Pending teacher reference is missing or changed. No duplicate stage or repair applied.")
        else:
            require(pending is None,"Unexpected existing teacher reference. No staging or repair applied.")
            db.execute("insert into study_artifacts values(?,?,?)",(artifact_id,owner,payload))
            db.execute("insert into pending_project_lessons values(?,?,?,?,?)",expected)
        bound(db,s,row)
        if member_guard is not None:member_guard()


def artifact_payload(owner,review):
    return encode(dict(schema="synthetic-study/1",owner=owner,review=review,authority=False,
                       limits="Review only. Independent transfer and separate admission required."))


def review(s,db,row,goal,current,consent,receipt,member_guard=None,compare_review=None):
    folder=Path(row["path"])
    info=json.loads(row["identity"])
    owner,legacy_owner,root=artifact_owners(s,row,folder,info)
    undo=re.fullmatch(r"undo study ([a-f0-9]{64})",goal)
    location=str(s.root/"work.sqlite")+" / study_artifacts"
    if undo:
        key=undo[1]
        consent(f"Withdraw only synthetic artifact {key} and its pending teacher reference from {location}? "
                "A marker will prevent duplicate staging. Original project files stay unchanged.")
        current()
        store(db,s,row,owner,key,None,legacy_owner)
        return dict(artifact=dict(id=key,state="withdrawn"))
    plan=work_compiler.study(goal)
    receipt["contract"]=plan
    names=plan["sources"]
    if "interpretation" not in receipt:
        receipt["interpretation"]=dict(original="/project "+goal,canonical=goal,authority=False,execution=False)
        receipt["intent_scope"]=dict(operation="study",arguments=names,selection=row["selection_id"],
                                     workspace=row["workspace"],thread=s.thread,source=folder.name,
                                     expires_at=row["expires_at"],content_read=True)
    if plan["stage"]:
        require(not s.root.is_relative_to(root) and not root.is_relative_to(s.root),
                "Synthetic review output requires a ledger separate from the approved project.")
    identities={}
    for index,name in enumerate(names,1):
        current()
        identity=selection.selection_identity(str(folder/name),"file",folder)
        require(identity["size"]<=65536,"Use files up to 64 KiB each.")
        previous_version(db,s,row,name,identity)
        identities[name]=identity
        consent(f"Source {index}/{len(names)}: {folder/name}\n"
                f"Read this exact file for local calculation and verification? Size {identity['size']} bytes, "
                f"modified {identity['mtime_ns']} ns. No other paths will be searched. "
                "Output staging requires a separate decision.")
    require(sum(x["size"] for x in identities.values())<=131072,"Combined study limit is 128 KiB.")
    def snapshot():
        current()
        capacity.admit(s.root)
        data={}
        for name in names:
            current()
            path=folder/name
            for phase in ("before","after"):
                require(selection.selection_identity(str(path),"file",folder)==identities[name],
                        "Source identity changed. Select again.")
                if phase=="before":
                    old=previous_version(db,s,row,name,identities[name])
                    if member_guard is not None:member_guard()
                    data[name]=discovery.read(path,65536)
                    if member_guard is not None:member_guard()
                    require(old is None or digest(data[name])==old,
                            "Source contents changed since its first approved read. Reselect the folder.")
        current()
        return data
    raw=snapshot()
    hashes={k:digest(v) for k,v in raw.items()}
    if member_guard is not None:pin(db,s,row,identities,hashes,member_guard=member_guard)
    else:pin(db,s,row,identities,hashes)
    receipt["checks"].append("exact named source identities and SHA-256 versions")
    answer=study_records.calculate(plan,raw)
    require(set(answer)=={"values","citations"} and len(encode(answer))<=48000,"Result exceeds the local citation budget. Narrow the study.")
    again=snapshot()
    require(again==raw,"Source changed before verification.")
    verification=study_referee.verify(plan,again,answer)
    require(work_compiler.study(goal)==plan,"Compiler changed during review.")
    receipt["checks"].append("independent rational totals and source lines")
    result=dict(contract=plan,sources=hashes,verification=verification,**answer)
    if member_guard is not None:
        member_guard()
        result["member_binding"]={k:receipt["member_study"][k] for k in ("binding_sha","plan_sha","revision","sources")}
    if plan["stage"]:
        # The current member consent binding is intentionally ephemeral. Keep it
        # in the immediate result, not the durable artifact identity. The stable
        # owner, exact canonical order/plan, source hashes, verified values and
        # citations use the existing named-study payload, so reselecting cannot
        # duplicate a staged artifact or bypass its tombstone.
        durable_review={k:v for k,v in result.items() if k!="member_binding"}
        if compare_review is not None:compare_review(durable_review)
        payload=artifact_payload(owner,durable_review)
        require(len(payload)<=76000 and len(encode(answer["values"]))<=800,
                "Review too large for complete staging confirmation. Narrow the request.")
        key=digest(payload)
        consent(f"Confirm these are owned synthetic inputs. Stage one JSON review and pending teacher reference "
                f"in {location}?\nSHA-256 {key}\nTotals {encode(answer['values']).decode()}\n"
                f"Retained after selection expiry. Undo with /project undo study {key}")
        require(snapshot()==raw and work_compiler.study(goal)==plan,"Sources or implementation changed before staging.")
        if member_guard is not None:store(db,s,row,owner,key,payload,member_guard=member_guard)
        else:store(db,s,row,owner,key,payload)
        result["artifact"]=dict(id=key,state="staged",location="work.sqlite / study_artifacts",
                                undo="/project undo study "+key)
    else:
        current()
    return result
