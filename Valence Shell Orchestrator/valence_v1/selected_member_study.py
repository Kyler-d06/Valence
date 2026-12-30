"""Explicit ordinal member-study proposal, never a free-form interpreter or grant."""

# Pin the loaded implementation for guided CSV reviews, never on first use.
from hashlib import sha256 as _study_sha256
from pathlib import Path as _StudyPath
try:
    _study_load_sha=_study_sha256(_StudyPath(__file__).read_bytes()).hexdigest()
except OSError:
    _study_load_sha=None

import hashlib
import json
from pathlib import Path
import re

import selected_input
import selected_members

PREFIX="study selected sources"


def require(ok,message):
    if not ok:raise ValueError(message)


def mentions(raw):
    return type(raw) is str and raw.strip().casefold().startswith(PREFIX)


def encode(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def compile_request(raw,snapshot,revision):
    require(type(raw) is str and raw.isascii() and raw.isprintable() and 1<=len(raw)<=500,
            "Use one typed selected-source study.")
    require(type(revision) is int and revision==snapshot["revision"],"Member set changed. Refresh.")
    match=re.fullmatch(r"study selected sources ([1-8](?:,[1-8]){0,7}) (.+)",raw)
    require(match,"Specify every selected chip number in source order, then a typed study operation.")
    rows=snapshot["members"];order=[int(i) for i in match[1].split(",")]
    require(len(rows)>0 and sorted(order)==list(range(1,len(rows)+1)),
            "Use each current selected chip exactly once, in your specified source order.")
    selected=[dict(ordinal=i,id=rows[i-1]["id"],name=Path(rows[i-1]["path"]).name) for i in order]
    # Existing compiler independently validates the complete finite expression.
    goal="study "+" ".join(x["name"] for x in selected)+" "+match[2]
    import work_compiler
    plan=work_compiler.study(goal)
    require(plan["sources"]==[x["name"] for x in selected] and plan["authority"] is False,
            "Typed contract differs from the exact chosen sources.")
    return dict(schema="member-study-binding/1",original=raw,snapshot=snapshot,revision=revision,
                order=selected,goal=goal,plan=plan)


def prepare(db,s,workspace,token,revision,raw):
    require(not s.inspection and type(token) is str and selected_input.ID.fullmatch(token),
            "Choose the exact folder and members.")
    return compile_request(raw,selected_members.snapshot(db,s,workspace,token),revision)


def recheck(db,s,binding):
    """Pure metadata and compiler binding; safe inside existing stage transaction."""
    row=selected_input._row(db,s)
    original=binding["snapshot"]
    require(row is not None and row["selection_id"]==original["parent"]
            and row["workspace"]==original["workspace"] and row["thread"]==original["thread"],
            "Selected member folder changed.")
    now=selected_members._read(db,s,row)
    require(now==original and compile_request(binding["original"],now,binding["revision"])==binding,
            "Member selection or typed contract changed. No further read or stage.")


def preview(binding):
    return dict(schema=binding["schema"],original=binding["original"],canonical=binding["goal"],
                parent=binding["snapshot"]["parent"],revision=binding["revision"],
                sources=binding["order"],plan_sha=digest(binding["plan"]),binding_sha=digest(binding),
                authority=False,execution=False)


def confirmation(binding):
    plan=binding["plan"];selected=preview(binding)
    return ("Confirm only this exact selected-member study plan? No source content has been read. "
            "Each source still requires separate read approval and any synthetic stage needs separate approval.\n"
            "Member revision "+str(selected["revision"])+"; source order: "+
            ", ".join(str(x["ordinal"])+": "+x["name"] for x in selected["sources"])+"\n"+
            json.dumps({k:plan[k] for k in ("join","where","measure","stage","prerequisites","acceptance")},ensure_ascii=True)+
            "\nPlan SHA-256 "+selected["plan_sha"]+"; binding SHA-256 "+selected["binding_sha"])
