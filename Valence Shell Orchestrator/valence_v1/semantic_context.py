"""Two-phase context packets for an opt-in, inert semantic interpreter.

The model only sees bounded labels and slot handles. Native evidence, receipt
hashes, filesystem paths, task content and IDs never enter the packet.
"""
import copy
import json
import re
import time
import zipfile
import discovery
import conversation
import x_chat_evidence as grounded
from goal_engine import digest
from discourse_reference import source_medium

LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,74}")
# User-facing labels are data, not instructions. Ambiguous/sensitive labels are
# deliberately omitted, not cleansed into different project identities.
FORBIDDEN = re.compile(r"\b(?:secret|password|credential|token|private|ignore|instruction|artex|"
                       r"execute|run|hack|exploit|command|shell|key|account|upload|send|grant)\b", re.I)
def _label(value):
    return (type(value) is str and LABEL.fullmatch(value) and ".." not in value
            and not FORBIDDEN.search(value) and value.casefold() not in VOCAB)

def prepare(s,db,space,frame):
    """Bind only recent, same-thread verified receipts; return packet + private map."""
    packet={"version":1,"focus":[],"slots":[]}
    private={}
    scope=digest([space,conversation.boundary.spaces(s.root)[space]])
    rows=db.execute("""select meta,at from dialog where role='assistant'
          and coalesce(json_extract(meta,'$.thread'),'main')=?
          order by rowid desc limit 40""",(s.thread,)).fetchall()
    if not rows or not frame or "paused" in frame:
        return packet,private
    latest=json.loads(rows[0][0])
    if (latest.get("workspace_id")!=scope or latest.get("space")!=space
            or latest.get("frame")!=frame or not 0<=time.time()-frame.get("since",0)<600):
        return packet,private
    # A receipt's original current focus must have been observed recently.
    previous=[]
    for record,at in rows:
        if not 0<=time.time()-at<600:break
        meta=json.loads(record)
        if meta.get("workspace_id")!=scope or meta.get("space")!=space:break
        anchor=meta.get("frame",{})
        if anchor.get("project"):previous.append(anchor["project"])
    project=frame.get("project")
    jobs=frame.get("jobs",[])
    preview=frame.get("preview") is True
    if sum((bool(project),bool(jobs),preview))!=1:
        return packet,private
    if project:
        history=frame.get("project_history",[])
        if type(history) is not list or not 1<=len(history)<=4:return packet,private
        for pos,row in enumerate(history):
            if type(row) is not dict or not all(k in row for k in ("query","name","pin")):continue
            identity={k:row[k] for k in ("query","name","pin")}
            if identity not in previous or not _label(row["name"]) or not _label(row["query"]):continue
            try:
                item=discovery.find(s.root,space,row["query"],row.get("medium",""))
                if item["restricted"] or digest(item)!=row["pin"]:continue
            except (ValueError,OSError,RuntimeError,TypeError,KeyError,zipfile.BadZipFile):continue
            alias="project"+str(pos+1)
            label={"slot":alias,"kind":"project","label":row["name"],"medium":source_medium(row)}
            packet["slots"].append(label)
            private[alias]={"identity":identity,"medium":row.get("medium","")}
            if identity==project:packet["focus"].append(alias)
        if len(packet["focus"])!=1:
            return {"version":1,"focus":[],"slots":[]},{}
    elif type(jobs) is list and len(jobs)==1 and grounded.owner(db,s.thread,scope,jobs[0]):
        packet["slots"]=[{"slot":"job1","kind":"job","label":"Current job"}]
        packet["focus"]=["job1"]
        private["job1"]={"id":jobs[0]}
    elif preview:
        packet["slots"]=[{"slot":"preview1","kind":"preview","label":"Current preview"}]
        packet["focus"]=["preview1"]
        private["preview1"]={}
    return packet,private

# Compositional grammar: every non-name token belongs to the vocabulary of
# asking about a subject. Unknown words are held, not reinterpreted as actions.
FILLER=set("a an the to of for on in from with using by about as at my our your me us i we you it this that its their "
           "what which who how why where when is was are were does did do has have can could would should "
           "please kindly really actually exactly just more little bit again back earlier previous current first second third fourth "
           "other former latter one project repository repo archive zip folder directory job task result preview plan proposal "
           "give tell show provide remind recall me help purpose overview description summary details context information "
           "brief short briefly detail perspective possibilities options ideas ways potential useful benefit use uses good worth "
           "safe safely locally here workspace discussion discussed reviewing looked reviewed before previously".split())
INTENTS={
    "READ_PROJECT":set("find locate location where identify".split()),
    "PROJECT_DESCRIBE":set("describe explain summarize summarise overview summary description purpose function meaning about tell recap review".split()),
    "PROJECT_PROPOSAL":set("possibilities options ideas ways potential useful benefit use uses opportunities propose suggestions leverage".split()),
    "STATUS":set("status progress underway done complete finished happening proceeding".split()),
    "RESULT":set("outcome result results happened success failure failed succeeded findings".split()),
    "METRIC":set(grounded.METRICS),
}
# Shared token vocabulary covers orthogonal words, but the requested intent
# must still have a positive signal and no conflicting intent.
VOCAB=FILLER.union(*INTENTS.values())|{"recap","review","function","meaning","opportunities","propose","suggestions","leverage","location","identify","proceeding","happening","results","findings","success","failure","succeeded","failed","number","value","numbers","values"}
ORD={"first":"project1","second":"project2","third":"project3","fourth":"project4"}
def candidate_text(text,packet,private):
    """Reject unknown text before exposing a question to a source."""
    rest=text
    named=[]
    spans=[]
    for option in packet["slots"]:
        if option["kind"]!="project":continue
        # Match exact label/query boundaries, never fuzzy names.
        labels={option["label"],private[option["slot"]]["identity"]["query"]}
        hit=False
        for label in sorted(labels,key=len,reverse=True):
            pat=r"(?<![\w.-])"+re.escape(label.casefold())+r"(?![\w.-])"
            matches=list(re.finditer(pat,text))
            if matches:hit=True;spans.extend(m.span() for m in matches)
        if hit:named.append(option["slot"])
    # A name appearing in multiple slots is ambiguous even if the labels
    # overlap. Remove matched spans only after testing every slot.
    for a,b in sorted(set(spans),reverse=True):
        rest=rest[:a]+" "*(b-a)+rest[b:]
    words=set(re.findall(r"[a-z]+(?:-[a-z]+)?",rest))
    # No punctuation or numbers left except quoting and phrase separators.
    if re.search(r"[^a-z '\",!?.-]",rest) or not words<=VOCAB:return None
    return words,named

def validate(text,route,target,packet,private,frame):
    """Return a native read-only question + bound private frame, or reject."""
    if route not in INTENTS or target not in private:return None
    slot=next(x for x in packet["slots"] if x["slot"]==target)
    kind=slot["kind"]
    if kind=="project" and route not in {"READ_PROJECT","PROJECT_DESCRIBE","PROJECT_PROPOSAL"}:return None
    if kind=="job" and route not in {"STATUS","RESULT","METRIC"}:return None
    if kind=="preview" and route!="STATUS":return None
    parsed=candidate_text(text,packet,private)
    if not parsed:return None
    words,named=parsed
    if len(set(named))>1 or named and named!=[target]:return None
    if not words&INTENTS[route]:return None
    ords={ORD[w] for w in words&ORD.keys()}
    if len(ords)>1 or ords and ords!={target}:return None
    if "current" in words and packet["focus"]!=[target]:return None
    if "former" in words or "latter" in words:
        if kind!="project" or len(packet["slots"])!=2 or ("former" in words and "latter" in words):return None
        expected=packet["slots"][0 if "former" in words else 1]["slot"]
        if target!=expected:return None
    if words&{"other","previous","former","latter","earlier","previously","back"}:
        # Earlier is not enough to infer a project among several. Exact name
        # or ordinal is required unless exactly one alternative is established.
        others={r["slot"] for r in packet["slots"] if r["kind"]=="project"}-set(packet["focus"])
        if words&{"other","previous","earlier","previously","back"} and target not in others:return None
        if not (named or ords or words&{"former","latter"}) and others!={target}:return None
    elif not(named or ords) and packet["focus"]!=[target]:return None
    # Explicit source medium is a constraint, not an alias.
    if kind=="project":
        if words&{"archive","zip"} and slot["medium"]!="zip":return None
        if words&{"folder","directory"} and slot["medium"]!="folder":return None
        if words&{"job","task","result","preview","plan"}:return None
    if kind!="project" and words&{"project","repository","repo","archive","zip","folder","directory"}:return None
    # Deny conflicting signals (where/purpose/status etc). Describing a
    # purpose can naturally include use/benefit; disambiguate only hard signals.
    if route not in {"PROJECT_DESCRIBE","READ_PROJECT"} and words&{"where","location","locate","find"}:return None
    if route in {"READ_PROJECT","PROJECT_DESCRIBE"} and words&{"possibilities","options","ideas","suggestions","opportunities","propose"}:return None
    if route=="PROJECT_PROPOSAL" and words&{"summary","overview","description","recap"}:return None
    if kind=="project" and words&{"status","progress","outcome","failed","succeeded","failure","success"}:return None
    if kind=="job" and route!="METRIC" and words&set(grounded.METRICS):return None
    current=copy.deepcopy(frame)
    if kind=="project":
        selected=private[target]
        current["project"]=selected["identity"]
        current["medium"]=selected["medium"]
        if packet["focus"]!=[target]:
            for k in ("approach","trial"):current.pop(k,None)
            current["objective"]="Review "+slot["label"]
        native="What can we do with it safely?" if route=="PROJECT_PROPOSAL" else "What is this project for?"
    elif route=="METRIC":
        terms=[k for k in grounded.METRICS if k in words]
        if len(terms)!=1:return None
        native="What was the "+terms[0]+"?"
    elif kind=="preview":native="Did that start anything?"
    else:native="What failed?" if route=="RESULT" else "What is the job status?"
    return native,current

def clarification(packet):
    labels=[x["slot"]+": "+x["label"] for x in packet["slots"]]
    return (" Choose one current read-only reference ("+", ".join(labels)+")." if labels
            else " Name an approved project or select a current job in this conversation.")
