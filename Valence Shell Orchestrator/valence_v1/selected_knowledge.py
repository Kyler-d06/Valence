"""Foreground typed knowledge bridge; existing selected-member consent only."""
import hashlib
import json
import sys
from pathlib import Path

import capacity
import discovery
import knowledge_review_contract as contract
import knowledge_review as kernel
import knowledge_review_referee as referee
import selected_input
import selected_members
import project_study as study

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None



def require(ok,message):
    if not ok:raise ValueError(message)


def digest(raw):return hashlib.sha256(raw).hexdigest()


def seal(value):return digest(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode())


class ImplementationDrift(ValueError):
    """A restart, not a new request, is required to load changed code."""


def pins():
    # These direct dispatch, read, consent, version and calculation sources sample
    # their own on-disk bytes at load, including ones imported before this bridge.
    root=Path(__file__).resolve().parent
    names=("selected_knowledge","knowledge_review_contract","knowledge_review",
           "knowledge_review_referee","selected_members","selected_input",
           "project_study","project_review","command_center","discovery")
    loaded={}
    for name in names:
        module=sys.modules.get(name)
        expected=getattr(module,"_knowledge_load_sha",None)
        path=root/(name+".py")
        try:
            current=digest(path.read_bytes())
        except OSError:
            current=None
        if not (type(expected) is str and Path(getattr(module,"__file__",path)).resolve()==path
                and current==expected):
            raise ImplementationDrift("Knowledge implementation changed or its load identity is unavailable. Restart Valence.")
        loaded[path.name]=expected
    return loaded


def compile_request(raw,snapshot,revision):
    implementation=pins()
    require(type(revision) is int and revision==snapshot["revision"],"Member set changed. Refresh.")
    names=[Path(m["path"]).name for m in snapshot["members"]]
    plan=contract.parse(raw,names)
    return dict(schema="selected-knowledge-binding/1",original=raw,snapshot=snapshot,
                revision=revision,plan=plan,implementation=implementation)


def mentions(raw):return type(raw) is str and raw.strip().casefold().startswith(contract.PREFIX)


def prepare(db,s,workspace,token,revision,raw):
    pins()
    require(not s.inspection and type(token) is str and selected_input.ID.fullmatch(token),
            "Choose the exact current folder and members.")
    return compile_request(raw,selected_members.snapshot(db,s,workspace,token),revision)


def recheck(db,s,binding):
    pins()
    row=selected_input._row(db,s);original=binding["snapshot"]
    require(row is not None and row["selection_id"]==original["parent"] and row["workspace"]==original["workspace"]
            and row["thread"]==original["thread"],"Selected knowledge folder changed.")
    now=selected_members._read(db,s,row)
    require(now==original and compile_request(binding["original"],now,binding["revision"])==binding,
            "Selected knowledge members, revision or implementation changed.")


def preview(binding):
    return dict(schema=binding["schema"],original=binding["original"],parent=binding["snapshot"]["parent"],
                revision=binding["revision"],plan=binding["plan"],plan_sha=seal(binding["plan"]),
                binding_sha=seal(binding),implementation=binding["implementation"],authority=False,execution=False)


def confirmation(binding):
    p=preview(binding)
    return ("Confirm only this exact selected knowledge plan? No source contents read. "
            "Every named source still needs separate local read approval. No stage, write, job, learning, or model.\n"
            "Member revision "+str(p["revision"])+"; resolved operation and source order:\n"+
            json.dumps(p["plan"],ensure_ascii=False)+"\n"
            "Bounds: 64 KiB per file, 128 KiB total, printable UTF-8; 2048 lines/file, 1000 characters/line, "
            "12 citations maximum. Literal/word counts may have explicitly truncated citations; other operations hold if complete evidence exceeds cap. "
            "Comparison is mechanical; governing source is user-designated; numbered SOP lines only.\n"
            "Plan SHA-256 "+p["plan_sha"]+"; binding SHA-256 "+p["binding_sha"])


def review(s,db,row,binding,current,consent,receipt):
    """Read each exact member only after all native approvals; no stored result."""
    plan=binding["plan"];snapshot=binding["snapshot"]
    folder=Path(row["path"]);sources=[]
    for selected in plan["sources"]:
        member=snapshot["members"][selected["ordinal"]-1]
        path=Path(member["path"]);identity=json.loads(member["identity"])
        require(path.parent==folder and path.name==selected["name"],"Selected knowledge source binding changed.")
        sources.append((selected["name"],path,identity))
    # Validate every prior source version before any content consent/read.
    for name,path,identity in sources:
        current()
        require(selected_members.member_identity(path,folder)==identity,"Selected knowledge source changed.")
        study.previous_version(db,s,row,name,identity)
    consent(confirmation(binding))
    receipt["checks"].append("explicit exact knowledge plan confirmation")
    for index,(name,path,identity) in enumerate(sources,1):
        current()
        require(selected_members.member_identity(path,folder)==identity,"Selected knowledge source changed.")
        study.previous_version(db,s,row,name,identity)
        consent(f"Knowledge source {index}/{len(sources)}: {path}\n"
                f"Read this exact file for local citation verification? Size {identity['size']} bytes, "
                f"modified {identity['mtime_ns']} ns. No other paths will be searched. "
                "No stored content or staging.")
    def guard():recheck(db,s,binding)
    def capture():
        current()
        capacity.admit(s.root)
        data={}
        for name,path,identity in sources:
            current()
            require(selected_members.member_identity(path,folder)==identity,"Selected knowledge source changed.")
            prior=study.previous_version(db,s,row,name,identity)
            guard()
            data[name]=discovery.read(path,65536)
            guard()
            require(selected_members.member_identity(path,folder)==identity and
                    (prior is None or digest(data[name])==prior),"Selected knowledge source version changed.")
        current()
        return data
    raw=capture()
    hashes={k:digest(v) for k,v in raw.items()}
    identities={n:i for n,_,i in sources}
    study.pin(db,s,row,identities,hashes,member_guard=guard)
    receipt["checks"].append("exact selected source identities and SHA-256 versions")
    names=[Path(m["path"]).name for m in snapshot["members"]]
    result=kernel.evaluate(binding["original"],names,raw)
    again=capture()
    require(raw==again,"Selected knowledge sources changed during review.")
    verification=referee.verify(binding["original"],names,again,result)
    require(verification["matched"] is True,"Independent knowledge replay failed.")
    guard()
    receipt["checks"].append("independent exact result and citation replay")
    return dict(knowledge=result,verification=verification,binding=preview(binding),
                limitation="Immediate local review only; no content stored, execution or inferred authority.")
