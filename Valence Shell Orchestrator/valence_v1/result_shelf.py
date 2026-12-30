"""Foreground projections of verified studies. No file writer, clipboard or additional durable store."""
import csv
from dataclasses import dataclass
import io
import json
from pathlib import Path
import re
import sqlite3
import time
import uuid

import guided_review
import project_review
import project_study as study
from project_study import encode,digest
import selected_input
import selected_member_study as members
import work_compiler

OPS=("study-reveal","study-keep","study-saved")
BASE={"op","thread","workspace","folder_selection_id"}
HASH=re.compile(r"[a-f0-9]{64}")
DECIMAL=re.compile(r"-?(?:0|[1-9][0-9]{0,50})(?:\.[0-9]{1,50})?")
HEADER=["group","exact_value","citations_json","sources_json"]
SUFFIX=" stage synthetic"
# Protected by command_center.TURN. Only immutable bytes, one review per thread.
_ACTIVE={}
try:
    _LOAD=digest(Path(__file__).read_bytes())
except OSError:
    _LOAD=None


def need(ok):
    if not ok:raise ValueError("Unavailable or changed review.")


def key(s):
    return (str(Path(s.root).resolve()),s.thread)


def forget(s,all_threads=False):
    target=key(s)
    for k,(expires,_,_) in list(_ACTIVE.items()):
        if expires<=time.time() or k==target or all_threads and k[0]==target[0]:
            _ACTIVE.pop(k,None)


def pins():
    need(_LOAD and digest(Path(__file__).read_bytes())==_LOAD)
    return guided_review.identity(True)


def validate(review,historical=False):
    need(type(review) is dict and set(review)=={"contract","sources","verification","values","citations"})
    plan=review["contract"]
    expected=work_compiler.study(plan["goal"])
    if historical:
        # Historical compiler hashes describe that run, not today's loaded code.
        need(HASH.fullmatch(plan["compiler"]) and set(plan["implementation"])==set(expected["implementation"])
             and all(HASH.fullmatch(v) for v in plan["implementation"].values()))
        expected.update(compiler=plan["compiler"],implementation=plan["implementation"])
    need(encode(plan)==encode(expected) and plan["stage"] is historical and plan["authority"] is False)
    sources=review["sources"]
    need(type(sources) is dict and set(sources)==set(plan["sources"]) and all(HASH.fullmatch(v) for v in sources.values()))
    check=review["verification"]
    need(type(check["matched_rows"]) is int and 1<=check["matched_rows"]<=256 and
         check==dict(matched=True,method="separate parser, nested join and rational arithmetic",
                     matched_rows=check["matched_rows"],external_review=False)
         and check["matched"] is True and check["external_review"] is False)
    values=review["values"];refs=review["citations"]
    need(type(values) is dict and type(refs) is dict and 0<len(values)<=check["matched_rows"]
         and set(values)==set(refs) and (plan["measure"]["group"] or set(values)=={"total"}))
    for group,value in values.items():
        need(type(group) is str and 1<=len(group)<=256 and DECIMAL.fullmatch(value))
        lines=refs[group]
        need(type(lines) is list and lines and lines==sorted(set(lines)))
        names=set()
        for line in lines:
            name,sep,n=line.rpartition(":L")
            need(sep and name in sources and re.fullmatch("[1-9][0-9]{0,3}",n) and int(n)<=2048)
            names.add(name)
        need(names==set(sources))
    need(len(encode(dict(values=values,citations=refs)))<=48000)


def csv_safe(group):
    # Deliberately narrow. No punctuation, whitespace, Unicode lookalikes,
    # numeric/date-like labels, spreadsheet booleans or formula prefixes.
    return bool(re.fullmatch("[A-Za-z][A-Za-z_]{0,63}",group,re.ASCII)
                and group.lower() not in ("true","false","null","na","nan","inf","infinity"))


def verify_text(review,fmt,text):
    need(type(text) is str and len(text.encode())<=262144)
    if fmt=="json":
        decoded=json.loads(text)
        need(encode(decoded)==encode(review) and text==encode(decoded).decode())
        return
    need(fmt=="csv")
    rows=csv.reader(io.StringIO(text,newline=""),strict=True)
    need(next(rows,None)==HEADER)
    seen=[]
    for row in rows:
        need(len(row)==4)
        group,value,lines,sources=row
        need(group in review["values"] and csv_safe(group) and DECIMAL.fullmatch(value) and value==review["values"][group]
             and json.loads(lines)==review["citations"][group] and lines==encode(review["citations"][group]).decode()
             and json.loads(sources)==review["sources"] and sources==encode(review["sources"]).decode())
        seen.append(group)
    need(seen==sorted(review["values"]))
    # Reject even a changed quoting or delimiter policy with the same parsed cells.
    def quoted(cells):
        return ",".join('"'+cell.replace('"','""')+'"' for cell in cells)+"\r\n"
    canonical=quoted(HEADER)+"".join(quoted([g,review["values"][g],encode(review["citations"][g]).decode(),
                                              encode(review["sources"]).decode()]) for g in seen)
    need(text==canonical)


def serialize(review,fmt):
    if fmt=="json":
        text=encode(review).decode()
    else:
        need(fmt=="csv")
        out=io.StringIO(newline="")
        writer=csv.writer(out,quoting=csv.QUOTE_ALL,lineterminator="\r\n")
        writer.writerow(HEADER)
        sources=encode(review["sources"]).decode()
        for group,value in sorted(review["values"].items()):
            need(csv_safe(group) and DECIMAL.fullmatch(value))
            writer.writerow([group,value,encode(review["citations"][group]).decode(),sources])
        text=out.getvalue()
    verify_text(review,fmt,text)
    return text


def remember(db,s,binding,origin,receipt):
    public=guided_review.validate_origin(origin,binding)
    need(receipt["status"]=="review" and public["schema"]=="guided-study-origin/2")
    members.recheck(db,s,binding)
    result=dict(receipt["result"])
    link=result.pop("member_binding")
    preview=members.preview(binding)
    need(set(link)=={"binding_sha","plan_sha","revision","sources"} and link=={k:preview[k] for k in link} and link["binding_sha"]==preview["binding_sha"]
         and encode(result["contract"])==encode(binding["plan"]))
    validate(result)
    ticket=dict(id=uuid.uuid4().hex,expires_at=public["expires_at"],revision=binding["revision"],
                plan_sha=preview["plan_sha"],binding_sha=preview["binding_sha"],result_sha=digest(encode(result)))
    cache(s,ticket["expires_at"],dict(binding=binding,review=result,ticket=ticket,implementation=pins()))
    return ticket


def cache(s,expires,record):
    """Bounded foreground bytes shared by immediate studies and constants previews."""
    raw=encode(record)
    need(len(raw)<=131072)
    forget(s)
    if len(_ACTIVE)>=16:_ACTIVE.pop(next(iter(_ACTIVE)))
    _ACTIVE[key(s)]=(expires,digest(raw),raw)


def scope(db,s,d):
    need(not s.inspection and d["thread"]==s.thread)
    item=selected_input.current(db,s,d["workspace"])
    need(item and item["kind"]=="folder" and item["id"]==d["folder_selection_id"])
    row=selected_input._row(db,s)
    need(row and row["selection_id"]==item["id"] and row["workspace"]==d["workspace"])
    study.bound(db,s,row)
    return row


def cached(s):
    expires,sha,raw=_ACTIVE[key(s)]
    if time.time()>=expires:
        forget(s)
        raise ValueError("Review expired.")
    need(digest(raw)==sha)
    data=json.loads(raw)
    need(data["ticket"]["expires_at"]==expires)
    return data


def active(db,s,d):
    row=scope(db,s,d)
    data=cached(s);ticket=data["ticket"];binding=data["binding"];result=data["review"]
    need(encode(ticket)==encode(d["ticket"]) and data["implementation"]==pins()
         and row["selection_id"]==binding["snapshot"]["parent"] and digest(encode(result))==ticket["result_sha"]
         and members.digest(binding)==ticket["binding_sha"] and members.digest(binding["plan"])==ticket["plan_sha"])
    members.recheck(db,s,binding)
    for member in binding["snapshot"]["members"]:
        name=Path(member["path"]).name
        need(study.previous_version(db,s,row,name,json.loads(member["identity"]))==result["sources"][name])
    validate(result)
    return binding,result


def historical(db,s,d):
    pins()
    artifact=d["artifact_id"]
    need(type(artifact) is str and HASH.fullmatch(artifact))
    row=scope(db,s,d)
    owner,_,_=study.artifact_owners(s,row,Path(row["path"]),json.loads(row["identity"]))
    # No enumeration or retrieval of another owner's payload.
    record=db.execute("""select a.payload,p.digest,p.thread,p.workspace,p.source_sha,p.packet
        from study_artifacts a join pending_project_lessons p on p.digest=a.id
        where a.id=? and a.owner=? and typeof(a.payload)='blob' and length(a.payload) between 1 and 76000""",
        (artifact,owner)).fetchone()
    need(record and tuple(record)[1:]==study.pending_reference(s,row,artifact))
    raw=record[0]
    need(digest(raw)==artifact)
    result=json.loads(raw)["review"]
    need(raw==study.artifact_payload(owner,result))
    validate(result,True)
    return result


@dataclass(frozen=True)
class KeepChecks:
    guard: object
    compare: object
    result_sha: str


def keep(db,s,d,binding,result):
    raw=binding["original"]+SUFFIX
    staged=members.prepare(db,s,d["workspace"],d["folder_selection_id"],binding["revision"],raw)
    need(staged["snapshot"]==binding["snapshot"] and staged["order"]==binding["order"]
         and staged["goal"]==binding["goal"]+SUFFIX and staged["plan"]["stage"] is True)
    plan=dict(staged["plan"])
    need(plan["steps"][-1]["id"]=="stage")
    plan.update(goal=binding["goal"],stage=False,steps=plan["steps"][:-1])
    need(encode(plan)==encode(result["contract"]))
    frozen=encode(result)
    def guard():
        # Safe inside the existing store transaction. Never use selection.current
        # here because expiry cleanup there can commit the caller's transaction.
        expires,sha,raw_state=_ACTIVE[key(s)]
        need(time.time()<expires and digest(raw_state)==sha)
        state=json.loads(raw_state)
        need(encode(state["ticket"])==encode(d["ticket"]) and state["implementation"]==pins()
             and encode(state["review"])==frozen)
        members.recheck(db,s,binding)
    def compare(recalculated):
        guard()
        need(encode(recalculated["contract"])==encode(staged["plan"]))
        normalized=dict(recalculated,contract=plan)
        need(encode(normalized)==frozen)
    receipt=project_review.run(s,db,d["workspace"],d["folder_selection_id"],staged["goal"],
        original_request=raw,member_binding=staged,keep_checks=KeepChecks(guard,compare,digest(frozen)))
    need(receipt["status"]=="review")
    return dict(status="staged",artifact=receipt["result"]["artifact"],authority=False,
                result_sha=digest(frozen),folder_selection_id=d["folder_selection_id"],
                thread=s.thread,workspace=d["workspace"])


def manage(db,s,d):
    try:
        op=d["op"];saved=op=="study-saved"
        need(op in OPS and set(d)==BASE|({"artifact_id"} if saved else {"ticket"})|
             (set() if op=="study-keep" else {"format"}))
        if op!="study-keep":need(d["format"] in ("json","csv"))
        if saved:
            result=historical(db,s,d)
        else:
            binding,result=active(db,s,d)
            if op=="study-keep":return keep(db,s,d,binding,result)
        fmt=d["format"]
        text=serialize(result,fmt)
        again=historical(db,s,d) if saved else active(db,s,d)[1]
        need(encode(again)==encode(result))
        verify_text(again,fmt,text)
        return dict(status="review",historical=saved,format=fmt,text=text,text_sha=digest(text.encode()),
                    thread=s.thread,workspace=d["workspace"],folder_selection_id=d["folder_selection_id"],
                    artifact_id=d.get("artifact_id"),
                    result_sha=digest(encode(result)),authority=False)
    except (ValueError,KeyError,TypeError,IndexError,AttributeError,RuntimeError,OSError,sqlite3.Error,csv.Error,OverflowError):
        return dict(status="held",authority=False)
