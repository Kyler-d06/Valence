"""Metadata-only field projection for the existing guided review and patch engine."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

import constant_referee
import project_operations as ops
import project_version_guard
import selected_input
import selected_knowledge

SCHEMA="guided-selected-constants/1"
BINDING="constant-preview-binding/1"
LABELS={"name":"Exact uppercase constant name","old":"Current integer","new":"Replacement integer",
        "expected":"Expected integer after change"}
LIMITS=("Owned synthetic constants only. One to 128 ASCII NAME = integer lines with a final newline, "
        "uniform LF or CRLF. No comments or expressions. Preview in memory only. No execution, save or apply.")
ENTRY=re.compile(r"(?:please )?(?:review|preview) a constants? change(?: (?:in|for) (?:the )?selected file)?[.?!]?",re.I|re.ASCII)
ROOT=Path(__file__).resolve().parent
DEPENDENCIES={name:ROOT/(name+".py") for name in ("guided_constants","constant_referee","project_operations",
              "project_version_guard","repository_admission","code_file_rules","planner","repo_intake")}
DEPENDENCIES["coding.snapshot"]=ROOT.parents[1]/"Agent Harnesses/RSI Harnesses/Coding/coding/snapshot.py"


def need(ok):
    if not ok:raise ValueError("Choose one exact supported constants preview and a current selected file.")


def hashes():
    return {name:sha256(path.read_bytes()).hexdigest() for name,path in DEPENDENCIES.items()}


try:
    _LOAD=hashes()
except OSError:
    _LOAD=None


def pins():
    need(_LOAD and hashes()==_LOAD)
    import code_file_rules
    for name,path in DEPENDENCIES.items():
        module=sys.modules.get(name)
        need(module and Path(module.__file__).resolve()==path)
        if name in ("project_operations","project_version_guard","code_file_rules","constant_referee"):
            need(getattr(module,"_constants_load_sha",None)==_LOAD[name])
    return dict(_LOAD)


def benign(name):
    # Use the existing private-path and repository restrictions for identifiers
    # too. Reject common joined/underscored credential and security labels.
    import repo_intake
    return (not selected_input._PRIVATE.search(name) and not repo_intake._RESTRICTED.search(name)
            and not re.search(r"(?:^|_)(?:PIN|OTP|AUTH|LOGIN|SSH|PASSPHRASE|MASTER_KEY|ACCOUNT_NUMBER)(?:_|$)",name,re.I)
            and not re.search(r"PASSWORD|PASSCODE|SECRET|TOKEN|CREDENTIAL|PRIVATEKEY|APIKEY|AUTHORIZATION|"
                              r"ACCESSKEY|SSHKEY|SSN|SECURITY|FIREWALL|DEFENDER|ADMIN|PERMISSION",name.replace("_","").upper()))


def snapshot(db,s,workspace,token):
    import repo_intake
    need(not s.inspection and type(token) is str and selected_input.ID.fullmatch(token))
    item=selected_input.current(db,s,workspace)
    need(item and item["kind"]=="file" and item["id"]==token and item["size_bytes"]<=131072
         and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\.py",item["name"]) and benign(item["name"]))
    row=selected_input._row(db,s)
    need(row and row["selection_id"]==token and row["kind"]=="file" and row["workspace"]==workspace
         and row["thread"]==s.thread and Path(row["path"]).name==item["name"]
         and not repo_intake._RESTRICTED.search(row["path"]) and not repo_intake._RESTRICTED.search(workspace)
         and not Path(row["path"]).is_relative_to(ROOT) and Path(row["path"]) not in DEPENDENCIES.values())
    version=db.execute("select selection_id,pin from project_version where thread=?",(s.thread,)).fetchone()
    if version:need(version[0]==token and type(version[1]) is str and re.fullmatch("[a-f0-9]{64}",version[1]))
    return dict(parent=token,workspace=workspace,thread=s.thread,name=item["name"],revision=None,
                path=row["path"],scope=row["scope"],identity=row["identity"],selected_at=row["selected_at"],
                expires_at=row["expires_at"],prior_sha=version[1] if version else None)


def recheck(db,s,snap,approved_sha=None):
    now=snapshot(db,s,snap["workspace"],snap["parent"])
    if approved_sha is not None:
        need(snap["prior_sha"] in (None,approved_sha))
        snap=dict(snap,prior_sha=approved_sha)
    need(now==snap)


def validate(slots):
    need(type(slots) is dict and slots.keys()<=LABELS.keys())
    for k,v in slots.items():
        need(type(v) is str and re.fullmatch(ops.NAME if k=="name" else ops.NUMBER,v))
        if k=="name":need(benign(v))
    if "new" in slots:
        need(slots.get("old")!=slots["new"] and slots.get("expected",slots["new"])==slots["new"])
    return len(slots)==len(LABELS)


def initial(raw):
    need(type(raw) is str and len(raw)<=500 and raw.isascii() and (not raw or raw.isprintable()))
    if not raw or ENTRY.fullmatch(raw):return {}
    match=ops.CHANGE.fullmatch(raw.removeprefix("/project "))
    need(match)
    slots=dict(zip(LABELS,(match[1],match[2],match[3],match[5])))
    need(validate(slots))
    return slots


def unresolved(raw,slots):
    suggested=initial(raw)
    if raw and (not suggested or slots!=suggested):
        return [dict(text=raw,reason="Original meaning or values are unresolved. Accept only the exact replacement and check below.")]
    return []


def fields(slots):
    return [dict(slot=k,label=label,choices=[],filled=k in slots,value=slots.get(k),
                 input=dict(slot=k,label=label,maxlen=48 if k=="name" else 9)) for k,label in LABELS.items()]


def source(snap):
    info=json.loads(snap["identity"])
    return dict(name=snap["name"],selection_id=snap["parent"],size_bytes=info["size"],
                modified_ns=str(info["mtime_ns"]),identity_sha=selected_knowledge.seal(snap),
                prior_sha=snap["prior_sha"],expires_at=snap["expires_at"])


def compile_slots(slots,snap):
    import planner
    need(validate(slots))
    goal="change {name} from {old} to {new} and check {name} equals {expected}".format(**slots)
    need(ops.CHANGE.fullmatch(goal) and not planner.blocked(goal))
    canonical="/project "+goal
    plan=dict(schema="constant-preview/1",canonical=canonical,source=source(snap),thread=snap["thread"],
              workspace=snap["workspace"],slots=deepcopy(slots),limits=LIMITS,authority=False,execution=False)
    return dict(schema=BINDING,snapshot=snap,original=canonical,goal=goal,plan=plan)


def preview(binding):
    return dict(plan_sha=selected_knowledge.seal(binding["plan"]),binding_sha=selected_knowledge.seal(binding))


def verify(path,raw,slots,result):
    # The bounded grammar has already been checked by project_operations.patch.
    return constant_referee.verify(path,raw,slots,result,benign)
