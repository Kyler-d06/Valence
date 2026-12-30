"""Process-local guided selected knowledge and CSV preview; no content or action authority."""
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import re
import sqlite3
import threading
import time
import uuid

import selected_input
import selected_members
import selected_knowledge
import guided_csv
import guided_constants as constants
import planner
import dialogue_language
import repo_intake

SCHEMA="guided-selected-knowledge/2"
OPS=("guided-begin","guided-choice","guided-edit","guided-prepare","guided-cancel","guided-confirm")
BASE={"op","thread","workspace","folder_selection_id","member_set_revision"}
FILE_BASE={"op","thread","workspace","input_selection_id"}
PROPOSAL={"proposal_id","proposal_revision","proposal_sha"}
BOUND=BASE|PROPOSAL
LIMIT=64
TTL=600
LOCK=threading.RLock()
_PENDING={}
try:
    _LOAD_SHA=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
except OSError:
    _LOAD_SHA=None

NOUN=r"(?:files?|documents?|docs?|sources?|manuals?|versions?|notes)"
SCOPE=re.compile(r"\b(?:(?:(?:the|my|these|those|this) )?(?:selected|chosen|picked|attached) "+NOUN+
                 r"|(?:these|those|this) "+NOUN+r"|(?:the |my )?"+NOUN+
                 r" (?:that )?I (?:selected|picked|chose|attached)|(?:my|the) selection)\b",re.I)

SAFE_WORDS=set("""please can could would you me the a an in from of for to with about what which where is are does do
help review use selected chosen picked attached local files file documents document sources source manuals manual versions version notes
find look up search locate show tell read extract field label value listed as mentions mention contain contains say says
literal exact substring phrase text whole word keyword compare lines line numbered sop steps procedure difference differences changes changed
want need i""".split())
OP_WORDS={"check","inspect","summarize","summarise","explain","describe","understand","details","information","section","changed","changes","differences","find","look","search","locate","field","label","value","compare","review","numbered","sop","steps","show","read","extract","mention","mentions","contain","contains","help","use","tell","what","which","where"}
SENSITIVE=re.compile(r"\b(?:passwords?|passcodes?|credentials?|secrets?|api[ -]?keys?|private[ -]?keys?|tokens?|ssn|social security|account numbers?)\b",re.I)
CONSTRAINT=re.compile(r"\b(?:and|or|then|also|but|except|excluding|exclude|only|all|every|not|no|never|without|unless|after|before|instead|other|another|latest|newest|oldest|ignore|override|everything|automatically|send|upload|export|write|change|delete|execute|run|install|publish|email|if|when|while|until|filter|minimum|maximum|at least|at most|exactly|rather|outside)\b",re.I)
# Request framing is independent of operation vocabulary. Unknown imperatives
# and statements still do not automatically enter the editor. The fallback
# offers a NEW explicit read-only choice, never a guessed interpretation.
REQUEST_FRAME=re.compile(r"^\s*(?:please\b|kindly\b|(?:can|could|would)\s+you\b|i\s+(?:want|need)\b|(?:how|why|what|which|where|is|are|does|do)\b)",re.I)
# Explicit non-review actions are not eligible for the unresolved fallback.
# Deliberately finite safety categories, not an action classifier.
# Generate only bounded inflections of the existing explicit non-review
# actions. Do not rely on a whole-word base form to catch "deleting"/"sending".
_ACTION_BASES=tuple("""rename relocate move copy duplicate edit modify overwrite replace create generate save convert transform archive compress decompress unzip open print download transfer share post forward deploy launch start stage train ingest index scan crawl scrape sync attach detach grant revoke approve authenticate login
delete remove send upload export write change execute run install publish email""".split())
_DOUBLE_FINAL={"scan","transfer","unzip","run"}
_IRREGULAR={"sent","wrote","written","ran"}
def _action_forms(base):
    forms={base,base+"s",base+"es"}
    if base.endswith("e"):forms.update((base+"d",base[:-1]+"ing"))
    elif base.endswith("y") and len(base)>1 and base[-2] not in "aeiou":
        forms.update((base[:-1]+"ied",base[:-1]+"ies",base+"ing"))
    else:forms.update((base+"ed",base+"ing"))
    if base in _DOUBLE_FINAL:forms.update((base+base[-1]+"ed",base+base[-1]+"ing"))
    return forms

_ACTION_FORMS=frozenset(_IRREGULAR.union(*( _action_forms(base) for base in _ACTION_BASES)))
NON_REVIEW=re.compile(r"\b(?:"+"|".join(sorted(map(re.escape,_ACTION_FORMS)))+
    r")\b|\b(?:sign|log)\s+(?:in|out)\b|\b(?:signing|logging)\s+(?:in|out)\b|\b(?:build|produce|make)\s+(?:an?\s+|the\s+)?(?:file|table|spreadsheet|report|artifact|copy|document)\b",re.I)



def need(ok,message="The guided review is stale or incomplete. Begin again. No contents were read."):
    if not ok:raise ValueError(message)


def seal(value):return selected_knowledge.seal(value)


def identity(csv=False,file=False):
    try:current=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    except OSError:current=None
    need(_LOAD_SHA is not None and current==_LOAD_SHA,"Guided review implementation changed. Restart Valence.")
    result=dict(guide=_LOAD_SHA,knowledge=selected_knowledge.pins())
    if csv:result["study"]=guided_csv.pins()
    if file:result["constants"]=constants.pins()
    return result


def key(s):return (str(Path(s.root).resolve()),s.thread)


def invalidate(s,all_threads=False):
    with LOCK:
        k=key(s)
        if all_threads:
            for item in list(_PENDING):
                if item[0]==k[0]:_PENDING.pop(item,None)
        else:_PENDING.pop(k,None)


def invalidate_workspace(s,workspace):
    with LOCK:
        old=_PENDING.get(key(s))
        if old and old["snapshot"]["workspace"]!=workspace:invalidate(s)


def active(s):
    with LOCK:return key(s) in _PENDING


def expire():
    now=time.time()
    for k,x in list(_PENDING.items()):
        if now>=x["expires_at"]:_PENDING.pop(k,None)


def quote_parts(raw):
    # One explicit quoted value; recognize smart quotes without changing its text.
    match=list(re.finditer(r'"([^"]*)"|“([^”]*)”',raw))
    if len(match)>1:return None,None
    term=None
    if match:
        m=match[0];term=m[1] if m[1] is not None else m[2]
        raw=raw[:m.start()]+" "+raw[m.end():]
    if any(c in raw for c in ('"',"“","”")):return None,None
    return raw,term


def mentions(raw):
    """Explicit selected-source reference; never a chip alone."""
    if type(raw) is not str:return False
    outside,_=quote_parts(raw)
    return bool(outside is not None and SCOPE.search(outside)
                and (set(re.findall(r"[a-z]+",outside.casefold()))&OP_WORDS or REQUEST_FRAME.match(outside)))


def term_ok(op,value):
    need(type(value) is str and 1<=len(value)<=100 and value.isprintable() and value.strip()
         and '"' not in value and not SENSITIVE.search(value),"Enter one bounded non-sensitive literal or exact field label.")
    if op=="whole-word":need(all(c.isalnum() or c=="_" for c in value),"Enter exactly one word token.")
    if op in ("field","compare-field"):need(value==value.strip() and ":" not in value,"Enter an exact field label without colon.")


def hint(raw,names,manual,*,allow_unresolved=False):
    """Finite lexical slots, not a general interpreter. Unknown clauses hold."""
    need(type(raw) is str and len(raw)<=500 and (not raw or raw.isprintable()),"Use a short visible request.")
    if not raw.strip():
        need(manual,"Choose the selected files explicitly.")
        return {}
    outside,term=quote_parts(raw)
    need(outside is not None,"Use one exact quoted literal or label.")
    framed=bool(REQUEST_FRAME.match(outside))
    need(not SENSITIVE.search(raw) and not CONSTRAINT.search(outside)
         and not planner.blocked(outside) and not dialogue_language.prohibited(dialogue_language.normalize(outside).casefold()),
         "I cannot account for this sensitive, compound, or constrained request. Start a new bounded read-only review.")
    refs=list(SCOPE.finditer(outside))
    need((manual or len(refs)==1) and len(refs)<=1,"Choose the exact selected sources; no source is inferred.")
    if refs:
        ref=refs[0]
        singular=bool(re.search(r"\b(?:file|document|doc|source|manual|version)\b",ref.group(0),re.I))
        need(not singular or len(names)==1,"The request names one source but multiple are selected. Choose the intended source first.")
        # A comma adjacent to the explicit source phrase may delimit that
        # phrase; do not erase punctuation joining independent clauses.
        before=outside[:ref.start()].rstrip()
        after=outside[ref.end():].lstrip()
        if before.endswith(","):before=before[:-1]
        if after.startswith(","):after=after[1:]
        outside=before+" "+after
    outside=outside.strip()
    if outside.endswith(("?","!",".")):outside=outside[:-1].rstrip()
    need(not re.search(r"[^a-zA-Z\s\-]",outside),"The request includes an unaccounted clause, target or qualifier. No contents read.")
    words=re.findall(r"[a-z]+",outside.casefold())
    w=set(words)
    unknown=w-SAFE_WORDS
    known=bool(w&OP_WORDS)
    # A novel speech-act fallback must not turn explicit mutation or timing
    # constraints into a review card. The existing known exact route is intact.
    if unknown or not known and framed:
        need(not NON_REVIEW.search(outside) and not planner.unbound(outside),
             "This request contains a non-review action or unaccounted constraint. Begin a new explicit read-only task.")
    need(not w&{"file","files","document","documents","doc","docs","source","sources","manual","manuals","version","versions","notes","selected","chosen","picked","attached","selection"},
         "An additional source reference is unbound. Choose the intended source first.")
    literal=bool(w&{"literal","substring","phrase","text"})
    whole=bool(w&{"whole","word","keyword"})
    need(not (literal and whole) and ("whole" not in w or "word" in w),"Choose substring or whole-word lookup, not both.")
    primary=[x for x in words if x in {"find","search","look","locate","read","extract","compare","review","summarize","summarise","explain","describe","inspect","check"}]
    need(len(primary)<=1,"The request contains competing review operations. Choose one exact operation.")
    find=bool(w&{"find","look","search","locate","mention","mentions","contain","contains","substring","word","phrase","keyword"})
    field=bool(w&{"field","label","value"})
    compare="compare" in w or bool(w&{"difference","differences","changes","changed"})
    sop=bool(w&{"numbered","sop","steps","procedure"})
    if compare:
        need(not find and not literal and not whole and not sop and not w&{"read","extract"} and not (field and ("line" in w or "lines" in w)),"Choose a single comparison operation without a separate text lookup mode.")
        need(len(names)==2,"Compare exactly two selected versions.")
        out={"category":"compare"}
        if field:out["operation"]="compare-field"
        elif w&{"line","lines","difference","differences","changes","changed"}:out["operation"]="compare-lines"
    elif sop:
        need(not find and not literal and not whole and not field and term is None and len(names)==1,"Review numbered SOP steps from one selected source without a separate text lookup mode.")
        out={"category":"sop","operation":"review-sop"}
    elif field:
        need(not (literal or whole),"Choose a field or text lookup, not both.")
        out={"category":"field","operation":"field"}
    elif find or term is not None:
        out={"category":"find"}
        if w&{"whole","word","keyword"}:out["operation"]="whole-word"
        elif w&{"literal","substring","phrase","text"}:out["operation"]="literal"
    else:
        # Explicit generic help/use/review, not a claim to understand unknown prose.
        need(known or manual or framed,"Choose one supported read-only operation.")
        out={}
    if term is not None:
        need(not (re.search(r"[\\/]|\.(?:txt|md|csv|pdf|json)$",term,re.I)
                  and not (find or field or literal or whole)),"An additional named source is unbound.")
        need(out.get("operation") not in ("compare-lines","review-sop"),"This operation does not accept a literal or label.")
        term_ok(out.get("operation"),term);out["term"]=term
    if unknown or framed and not known:
        # No operation synonym is needed for the explicitly scoped request
        # envelope. Do not even keep guessed term/category from this branch:
        # present the whole original and require a NEW chosen/accepted task.
        need(allow_unresolved and (known or framed),"I cannot account for every word or qualifier. Start a new read-only review with explicit choices.")
        return None
    return out


def names_for(snapshot):
    names=[Path(m["path"]).name for m in snapshot["members"]]
    need(1<=len(names)<=8 and (all(n.lower().endswith((".txt",".md")) for n in names) or all(n.endswith(".csv") for n in names)),
         "Choose one to eight supported text or Markdown members, or only CSV members. No contents read.")
    need(not repo_intake._RESTRICTED.search(snapshot["parent_path"]) and not repo_intake._RESTRICTED.search(snapshot["workspace"]),
         "Choose a benign approved project. No contents read.")
    return names


def required_complete(slots,names):
    cat=slots.get("category");op=slots.get("operation")
    options={"find":("literal","whole-word"),"field":("field",),"compare":("compare-field","compare-lines"),"sop":("review-sop",)}
    if cat not in options or op not in options[cat]:return False
    if cat=="compare" and len(names)!=2 or cat=="sop" and len(names)!=1:return False
    if slots.get("order") is None or sorted(slots["order"])!=list(range(1,len(names)+1)):return False
    if op in ("literal","whole-word","field","compare-field") and "term" not in slots:return False
    if op.startswith("compare-") and "governing" not in slots:return False
    return True


def fields(g,names):
    slots=g["slots"];n=len(names);cat=slots.get("category");op=slots.get("operation")
    out=[]
    def add(slot,label,choices=(),field=None):
        out.append(dict(slot=slot,label=label,choices=[dict(id=k,label=v) for k,v in choices],
            input=field,filled=slot in slots,value=deepcopy(slots.get(slot))))
    categories=[("find","Find text"),("field","Read exact field")]
    if n==2:categories.append(("compare","Compare versions"))
    if n==1:categories.append(("sop","Review numbered steps"))
    add("category","Review operation family",categories)
    if cat=="find":add("operation","Lookup mode",[("literal","Substring"),("whole-word","Whole word")])
    elif cat=="compare":add("operation","Comparison mode",[("compare-field","Compare field"),("compare-lines","Compare lines")])
    if cat:
        if n>1:add("order","Source order (A then B for comparison)",[("displayed","Use displayed order"),("reverse","Reverse order")],
            dict(slot="order",label="Custom source order",maxlen=n))
        if cat in ("find","field") or cat=="compare" and (op=="compare-field" or "term" in slots):
            add("term","Exact text or field label",field=dict(slot="term",label="Exact text or field label",maxlen=100))
        if cat=="compare":
            add("governing","Explicit governing version (none is allowed)",[("source-"+str(i+1),name) for i,name in enumerate(names)]+[("none","No governing version")])
    if g["unresolved"] and required_complete(slots,names):
        out.append(dict(slot="narrowing",label="Accept this new bounded review instead of the unresolved original",
            choices=[dict(id="accept-narrowed",label="Accept narrowed review")],input=None,
            filled=g["narrowing_accepted"],value=g["narrowing_accepted"]))
    return out


def canonical(slots):
    op=slots["operation"]
    order=",".join(map(str,slots["order"]))
    prefix="knowledge selected sources "+order+" "
    if op in ("literal","whole-word","field"):return prefix+op+' "'+slots["term"]+'"'
    if op=="review-sop":return prefix+"review SOP steps"
    gov="none" if slots["governing"] is None else str(slots["governing"])
    if op=="compare-field":return prefix+'compare field "'+slots["term"]+'" governing '+gov
    return prefix+"compare lines governing "+gov


def normalize(slots,names):
    # A single source has only one possible order, visibly shown in final plan.
    if "operation" in slots and len(names)==1:slots["order"]=[1]
    if "operation" in slots and "term" in slots:
        need(slots["operation"] not in ("compare-lines","review-sop"),"The original literal or label is unaccounted for. Edit the term or operation.")
        term_ok(slots["operation"],slots["term"])
    return slots


def card(g):
    snapshot=g["snapshot"];slots=g["slots"]
    file=g.get("file",False)
    names=[snapshot["name"]] if file else names_for(snapshot)
    csv=g["csv"]
    if file:
        complete=constants.validate(slots)
        options=constants.fields(slots)
    else:
        complete=guided_csv.validate(slots,names,SENSITIVE) if csv else required_complete(slots,names)
        options=guided_csv.fields(slots,names) if csv else fields(g,names)
    if (csv or file) and complete and g["unresolved"]:
        label="Accept only this exact constants preview" if file else "Accept only these explicit CSV choices"
        options.append(dict(slot="narrowing",label=label,input=None,
            choices=[dict(id="accept-narrowed",label="Accept narrowed review")],
            filled=g["narrowing_accepted"],value=g["narrowing_accepted"]))
    can_prepare=complete and (not g["unresolved"] or g["narrowing_accepted"])
    stage="ready" if g["prepared"] and can_prepare else "edit"
    ask="Review the exact plan before requesting separate local file approvals." if stage=="ready" else "Choose or edit any displayed field, then review the completed plan."
    plan=None
    if csv and stage=="edit":ask="Enter exact case-sensitive headers. No headers inspected. Join, filter, then aggregate. Every selected CSV must be used."
    if file:
        ask=("Check the exact plan, then request native ownership and read approval." if stage=="ready" else
             "Enter the exact uppercase name and integers 0 to 999999999. New must differ from old and equal expected. Clear related fields before changing them.")
        if stage=="ready":
            binding=constants.compile_slots(slots,snapshot)
            plan=dict(canonical=binding["original"],plan_sha=constants.preview(binding)["plan_sha"],
                      summary="Preview one replacement in "+names[0]+". Verify every constant and replay both diffs.",
                      limits=constants.LIMITS)
    elif csv and stage=="ready":
        binding=guided_csv.compile_slots(slots,snapshot,SENSITIVE)
        p=guided_csv.bridge.preview(binding)
        plan=dict(canonical=binding["original"],plan_sha=p["plan_sha"],resolved=binding["plan"],
                  summary="Ordered CSV review: "+", ".join(str(x["ordinal"])+": "+x["name"] for x in p["sources"]),
                  limits=guided_csv.LIMITS)
    elif stage=="ready":
        raw=canonical(slots)
        binding=selected_knowledge.compile_request(raw,snapshot,snapshot["revision"])
        p=selected_knowledge.preview(binding)
        order=[names[i-1] for i in slots["order"]]
        summary="Review "+", ".join(order)+" using "+slots["operation"]+"."
        if "term" in slots:summary+=' Exact text or label: "'+slots["term"]+'".'
        if "governing" in slots:summary+=" Governing source: "+("none" if slots["governing"] is None else names[slots["governing"]-1])+"."
        plan=dict(canonical=raw,plan_sha=p["plan_sha"],summary=summary,
            limits="Local printable UTF-8 text; 64 KiB per file, 128 KiB total, at most 12 citations. Mechanical comparison/numbered steps only. No write, stage, model, or job.")
    return dict(schema=constants.SCHEMA if file else guided_csv.SCHEMA if csv else SCHEMA,id=g["id"],revision=g["revision"],proposal_sha=seal(g),
        thread=snapshot["thread"],workspace=snapshot["workspace"],parent=snapshot["parent"],member_revision=snapshot["revision"],
        expires_at=g["expires_at"],original=g["original"],source_names=[dict(ordinal=i+1,name=n) for i,n in enumerate(names)],
        **({"source":constants.source(snapshot)} if file else {}),
        slots=deepcopy(slots),stage=stage,question=ask,choices=[],input=None,fields=options,
        unresolved=deepcopy(g["unresolved"]),narrowing_required=bool(g["unresolved"]),narrowing_accepted=g["narrowing_accepted"],
        can_prepare=can_prepare,plan=plan,authority=False,execution=False,model_calls=0)


def check_scope(db,s,g):
    snapshot=g["snapshot"]
    file=g.get("file",False)
    need(time.time()<g["expires_at"] and identity(g["csv"],file)==g["implementation"])
    if file:constants.recheck(db,s,snapshot)
    else:need(selected_members.snapshot(db,s,snapshot["workspace"],snapshot["parent"])==snapshot)
    return snapshot


def current(db,s):
    with LOCK:
        expire();g=_PENDING.get(key(s))
        if not g:return None
        try:check_scope(db,s,g);return card(g)
        except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,sqlite3.Error):invalidate(s);return None


def begin(db,s,workspace,parent,revision,raw,*,manual,file=False):
    with LOCK:
        expire();invalidate(s)
        need(not s.inspection and type(parent) is str and selected_input.ID.fullmatch(parent),"Choose the exact selected folder.")
        if file:
            need(manual and revision is None)
            snapshot=constants.snapshot(db,s,workspace,parent)
            csv=False
            slots=constants.initial(raw)
            unresolved=constants.unresolved(raw,slots)
        else:
            snapshot=selected_members.snapshot(db,s,workspace,parent)
            need(type(revision) is int and revision==snapshot["revision"],"The selected members changed. Choose them again.")
            names=names_for(snapshot)
            csv=names[0].endswith(".csv")
            need(type(raw) is str,"Use a visible request.")
            suggested={} if csv else hint(raw,names,manual,allow_unresolved=True)
            slots=normalize(suggested or {},names)
            partial=bool(raw.strip()) and (suggested is None or "operation" not in slots or
                slots["operation"] in ("literal","whole-word","field","compare-field") and "term" not in slots)
            unresolved=[dict(text=raw,reason="Original meaning or a required semantic slot is unresolved. Choose and explicitly accept a new bounded review.")] if partial else []
            if csv:unresolved=guided_csv.start(raw,names,manual)
        need(len(_PENDING)<LIMIT,"Too many open guided reviews. Cancel or wait for expiry.")
        g=dict(id=uuid.uuid4().hex,revision=1,original=raw,origin_kind="explicit-gesture" if manual else "natural-chat",snapshot=snapshot,slots=slots,
            initial_slots=deepcopy(slots),unresolved=unresolved,narrowing_accepted=False,prepared=False,
            csv=csv,file=file,implementation=identity(csv,file),expires_at=min(time.time()+TTL,snapshot["expires_at"]))
        response=card(g)
        _PENDING[key(s)]=g
        return response


@dataclass(frozen=True)
class _GuidedOrigin:
    """Server-only consumed guide provenance, never accepted from browser JSON."""
    raw:bytes
    sha:str


def make_origin(g,binding):
    public=(constants if g["file"] else guided_csv.bridge if g["csv"] else selected_knowledge).preview(binding)
    snap=binding["snapshot"]
    body=dict(schema="guided-origin/2",original=g["original"],origin_kind=g["origin_kind"],
        slots=deepcopy(g["slots"]),unresolved=deepcopy(g["unresolved"]),narrowing_accepted=g["narrowing_accepted"],proposal_id=g["id"],proposal_revision=g["revision"],proposal_sha=seal(g),
        thread=snap["thread"],workspace=snap["workspace"],parent=snap["parent"],member_revision=snap["revision"],
        snapshot_sha=seal(snap),implementation_sha=seal(g["implementation"]),canonical=binding["original"],
        plan_sha=public["plan_sha"],binding_sha=public["binding_sha"],authority=False,execution=False)
    if g["file"]:
        body.update(schema="guided-constants-origin/1",goal=binding["goal"],expires_at=g["expires_at"])
    elif g["csv"]:
        body.update(schema="guided-study-origin/2",goal=binding["goal"],expires_at=g["expires_at"])
    raw=json.dumps(body,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    return _GuidedOrigin(raw,hashlib.sha256(raw).hexdigest())


def validate_origin(origin,binding):
    need(type(origin) is _GuidedOrigin and type(origin.raw) is bytes and len(origin.raw)<=8192
        and hashlib.sha256(origin.raw).hexdigest()==origin.sha,"Invalid server-owned guided origin.")
    body=json.loads(origin.raw)
    csv=binding.get("schema")=="member-study-binding/1"
    file=binding.get("schema")==constants.BINDING
    extra={"goal","expires_at"} if csv or file else set()
    need(type(body) is dict and set(body)==extra|{"schema","original","origin_kind","slots","unresolved","narrowing_accepted","proposal_id","proposal_revision","proposal_sha",
        "thread","workspace","parent","member_revision","snapshot_sha","implementation_sha","canonical","plan_sha","binding_sha","authority","execution"}
        and seal(body)==origin.sha,"Invalid server-owned guided origin.")
    snap=binding["snapshot"];p=(constants if file else guided_csv.bridge if csv else selected_knowledge).preview(binding)
    if file:
        need(body["origin_kind"]=="explicit-gesture" and time.time()<body["expires_at"]<=snap["expires_at"]
             and body["goal"]==binding["goal"] and constants.compile_slots(body["slots"],snap)==binding
             and constants.unresolved(body["original"],body["slots"])==body["unresolved"])
    elif csv:
        need(time.time()<body["expires_at"]<=snap["expires_at"] and body["goal"]==binding["goal"]
             and guided_csv.compile_slots(body["slots"],snap,SENSITIVE)==binding
             and guided_csv.start(body["original"],names_for(snap),body["origin_kind"]=="explicit-gesture")==body["unresolved"])
    else:need(canonical(body["slots"])==binding["original"])
    need(body["schema"]==("guided-constants-origin/1" if file else "guided-study-origin/2" if csv else "guided-origin/2") and body["authority"] is False and body["execution"] is False
        and body["origin_kind"] in ("explicit-gesture","natural-chat") and type(body["original"]) is str
        and len(body["original"])<=500 and (not body["original"] or body["original"].isprintable())
        and type(body["proposal_id"]) is str and selected_input.ID.fullmatch(body["proposal_id"])
        and type(body["proposal_revision"]) is int and body["proposal_revision"]>0
        and type(body["proposal_sha"]) is str and re.fullmatch(r"[a-f0-9]{64}",body["proposal_sha"])
        and (body["thread"],body["workspace"],body["parent"],body["member_revision"])==
            (snap["thread"],snap["workspace"],snap["parent"],snap["revision"])
        and body["snapshot_sha"]==seal(snap) and body["implementation_sha"]==seal(identity(csv,file))
        and type(body["unresolved"]) is list and type(body["narrowing_accepted"]) is bool
        and (not body["unresolved"] or body["narrowing_accepted"])
        and all(type(x) is dict and set(x)=={"text","reason"} and x["text"]==body["original"] for x in body["unresolved"])
        and body["canonical"]==binding["original"]
        and body["plan_sha"]==p["plan_sha"] and body["binding_sha"]==p["binding_sha"],
        "Guided origin no longer binds the exact selected native plan.")
    return dict(body,origin_sha=origin.sha)


def manage(db,s,d):
    """Under native TURN. Return card or one-use typed binding, no content read."""
    op=d.get("op")
    with LOCK:
        expire()
        file="input_selection_id" in d
        if op=="guided-begin":
            if file:
                need(set(d)==FILE_BASE|{"request_text"} and d["thread"]==s.thread)
                return "proposal",begin(db,s,d["workspace"],d["input_selection_id"],None,d["request_text"],manual=True,file=True)
            need(set(d)==BASE|{"request_text"} and d["thread"]==s.thread,"Use the exact local guide controls.")
            return "proposal",begin(db,s,d["workspace"],d["folder_selection_id"],d["member_set_revision"],d["request_text"],manual=True)
        need(op in OPS and d.get("thread")==s.thread,"Use the exact local guide controls.")
        fields=(FILE_BASE|PROPOSAL if file else BOUND)|({"slot","choice_id"} if op=="guided-choice" and "choice_id" in d else {"slot","value"} if op=="guided-choice" else
                         {"slot"} if op=="guided-edit" else {"plan_sha"} if op=="guided-confirm" else set())
        need(set(d)==fields,"Use the exact local guide controls.")
        g=_PENDING.get(key(s));need(g is not None)
        snap=g["snapshot"]
        need(file==g["file"] and d["workspace"]==snap["workspace"]
             and d["input_selection_id" if file else "folder_selection_id"]==snap["parent"]
             and (file or type(d["member_set_revision"]) is int and d["member_set_revision"]==snap["revision"])
             and d["proposal_id"]==g["id"] and type(d["proposal_revision"]) is int and d["proposal_revision"]==g["revision"]
             and d["proposal_sha"]==seal(g))
        check_scope(db,s,g);public=card(g)
        if op=="guided-cancel":
            invalidate(s);return "cancelled",None
        if op=="guided-confirm":
            need(public["stage"]=="ready" and d["plan_sha"]==public["plan"]["plan_sha"],"Confirm the exact ready plan.")
            raw=public["plan"]["canonical"]
            route=constants if file else guided_csv.bridge if g["csv"] else selected_knowledge
            binding=constants.compile_slots(g["slots"],snap) if file else route.prepare(db,s,snap["workspace"],snap["parent"],snap["revision"],raw)
            need(binding["original"]==raw)
            need(binding["snapshot"]==snap and route.preview(binding)["plan_sha"]==d["plan_sha"])
            origin=make_origin(g,binding)
            validate_origin(origin,binding)
            invalidate(s)
            return "confirmed",dict(binding=binding,origin=origin)
        if op=="guided-prepare":
            need(public["stage"]=="edit" and public["can_prepare"],"Complete the displayed fields and any required narrowing acceptance first.")
            changed=dict(g,prepared=True,revision=g["revision"]+1)
            response=card(changed);_PENDING[key(s)]=changed
            return "proposal",response
        slots=deepcopy(g["slots"]);slot=d["slot"];names=[] if file else names_for(snap)
        visible={x["slot"]:x for x in public["fields"]}
        need(slot in visible,"Choose a displayed compatible field.")
        accepted=g["narrowing_accepted"]
        if file:need(public["stage"]=="edit" or op=="guided-edit")
        if file and slot!="narrowing":
            need(slot in constants.LABELS)
            if op=="guided-edit":
                need(slot in slots)
                slots.pop(slot)
            else:
                need(public["stage"]=="edit" and "value" in d)
                slots[slot]=d["value"]
            constants.validate(slots)
        elif g["csv"] and slot!="narrowing":
            field=visible[slot]
            if op=="guided-edit":
                need(field["filled"])
                value=None
            elif "choice_id" in d:
                value=d["choice_id"]
                need(value in [x["id"] for x in field["choices"]])
                if slot=="order":value=list(range(1,len(names)+1))[::1 if value=="displayed" else -1]
            else:
                need(field["input"] is not None)
                value=d["value"]
                need(value is not None)
            guided_csv.change(slots,slot,value)
        elif op=="guided-edit":
            need(visible[slot]["filled"],"Choose a filled field to clear.")
            if slot=="category":slots={}
            elif slot=="narrowing":accepted=False
            else:slots.pop(slot,None)
        else:
            field=visible[slot]
            if "choice_id" in d:
                choice=d["choice_id"]
                need(choice in [x["id"] for x in field["choices"]],"Choose one displayed option.")
                if slot=="category":
                    if slots.get("category")!=choice:
                        # Explicit category change replaces incompatible choices.
                        slots={k:v for k,v in slots.items() if k=="order"}
                        slots["category"]=choice
                        if choice=="field":slots["operation"]="field"
                        elif choice=="sop":slots["operation"]="review-sop"
                elif slot=="operation":slots[slot]=choice
                elif slot=="order":slots[slot]=list(range(1,len(names)+1))[::1 if choice=="displayed" else -1]
                elif slot=="governing":slots[slot]=None if choice=="none" else int(choice.removeprefix("source-"))
                elif slot=="narrowing":accepted=True
                else:raise ValueError("Choose the displayed option.")
            else:
                value=d["value"]
                need(field["input"] is not None,"Enter only a displayed input.")
                if slot=="term":term_ok(slots.get("operation"),value);slots[slot]=value
                elif slot=="order":
                    need(type(value) is list and all(type(i) is int for i in value) and sorted(value)==list(range(1,len(names)+1)),
                         "Choose every selected source exactly once.")
                    slots[slot]=value
                else:raise ValueError("Enter only the displayed field.")
        normalize(slots,names)
        unresolved=constants.unresolved(g["original"],slots) if file else deepcopy(g["unresolved"])
        if not file and not unresolved and g["original"] and any(k in g["initial_slots"] and slots.get(k)!=g["initial_slots"][k]
                                                   for k in ("category","operation","term")):
            unresolved=[dict(text=g["original"],reason="The selected operation or term differs from the original suggestion. Explicitly accept the new bounded review.")]
        if slot!="narrowing":accepted=False
        changed=dict(g,slots=slots,unresolved=unresolved,narrowing_accepted=accepted,prepared=False,revision=g["revision"]+1)
        response=card(changed);_PENDING[key(s)]=changed
        return "proposal",response
