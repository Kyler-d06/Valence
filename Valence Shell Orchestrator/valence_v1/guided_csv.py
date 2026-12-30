"""CSV field rendering and exact projection into the selected-member compiler.
No chooser, header lookup, execution, permission state or result handling here.
"""
from copy import deepcopy
import hashlib
from pathlib import Path
import re

import selected_member_study as bridge
import study_records
import study_referee
import work_compiler

SCHEMA="guided-selected-study/2"
ENTRY=re.compile(r"(?:please |can you |could you )?(?:analyze|analyse|study|review|count rows in|sum values in) "
                 r"(?:(?:the|my|these) )?(?:selected|chosen|picked) (?:csv )?(files?|sources?)[.?!]?",re.I|re.ASCII)
OPS={"eq":"=","ne":"!=","lt":"<","le":"<=","gt":">","ge":">="}
MATH={"none":None,"plus":"+","minus":"-","multiply":"*"}
LIMITS=("Exact case-sensitive names. Unquoted UTF-8 CSV, 64 KiB each, 128 KiB total, 1-256 records each. "
        "Full key coverage required. Join then filter before measure arithmetic and aggregation. "
        "No units inferred, no rounding, stage, job or model. Separate plan and all file approvals required.")
try:
    _study_load_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
except OSError:
    _study_load_sha=None


def require(ok):
    if not ok:raise ValueError("Choose exact supported CSV fields and one bounded study.")


def pins():
    import sys
    result={}
    for module in (sys.modules[__name__],bridge,work_compiler,study_records,study_referee):
        path=Path(__file__).resolve().with_name(module.__name__+".py")
        require(Path(module.__file__).resolve()==path and
                hashlib.sha256(path.read_bytes()).hexdigest()==getattr(module,"_study_load_sha",None))
        result[path.name]=module._study_load_sha
    return result


def start(raw,names,manual):
    require(type(raw) is str and len(raw)<=500 and (not raw or raw.isprintable()))
    if not raw:
        require(manual)
        return []
    match=ENTRY.fullmatch(raw)
    require(match and (match[1].lower().endswith("s") or len(names)==1))
    return [dict(text=raw,reason="No analysis inferred. Accept only the new CSV calculation you specify below.")]


def fields(s,names):
    result=[]
    def add(slot,label,choices=()):
        spec=None if choices else dict(slot=slot,label=label,maxlen=40)
        result.append(dict(slot=slot,label=label,filled=slot in s,value=deepcopy(s.get(slot)),
                           choices=[dict(id=k,label=v) for k,v in choices],input=spec))
    order=[("displayed","Use displayed order")]
    if len(names)>1:order.append(("reverse","Reverse order"))
    add("order","Source order (every selected CSV exactly once)",order)
    result[-1]["input"]=dict(slot="order",label="Custom source order",maxlen=len(names))
    if len(names)>1:
        for i,name in enumerate(names,1):
            add("key_"+str(i),f"Exact key for chip {i} ({name})")
        add("key_type","Join key comparison",[("text","Exact text"),("integer","Integer (leading zeros normalize)"),
                                                ("decimal","Fixed-point decimal")])
        cards=[("one-to-one","All unique"),("many-to-one","First in order may repeat, others unique")]
        if len(names)==2:cards.append(("one-to-many","First unique, second may repeat"))
        add("cardinality","Cardinality in chosen order",cards)
    add("filter","Filter joined rows before arithmetic and aggregation",
        [("none","No filter"),("text","Case-sensitive text"),("decimal","Fixed-point numeric")])
    if s.get("filter") in ("text","decimal"):
        add("filter_field","Exact filter field")
        add("comparison","Compare field to literal",[(k,v) for k,v in OPS.items() if s["filter"]=="decimal" or k in ("eq","ne")])
        add("literal","Text starting with a letter (letters, digits, _ or -)" if s["filter"]=="text" else
            "Decimal literal (up to 12 whole and 8 fractional digits)")
    add("aggregate","Aggregate matching rows",[(x,x) for x in ("count","sum","min","max","mean")])
    if s.get("aggregate") and s["aggregate"]!="count":
        add("measure","Exact numeric measure field")
        add("arithmetic","Row arithmetic before aggregation",[(k,v or "No arithmetic") for k,v in MATH.items()])
        if s.get("arithmetic") in ("plus","minus","multiply"):add("second","Exact right-hand numeric field")
    add("group","Group by exact field value",[("none","Single total"),("by","By field")])
    if s.get("group")=="by":add("group_field","Exact grouping field")
    return result


def validate(s,names,sensitive):
    specs=fields(s,names)
    require(set(s)<={x["slot"] for x in specs})
    for spec in specs:
        k=spec["slot"]
        if k not in s:continue
        v=s[k]
        if k=="order":
            require(type(v) is list and all(type(i) is int for i in v) and sorted(v)==list(range(1,len(names)+1)))
        elif spec["choices"]:
            require(type(v) is str and v in [x["id"] for x in spec["choices"]])
        else:
            require(type(v) is str and not sensitive.search(re.sub(r"[_-]"," ",v))
                    and not re.search(r"password|secret|credential|apikey|privatekey|token|ssn",v,re.I))
            if k=="literal":
                require(study_records.NUMBER.fullmatch(v) if s["filter"]=="decimal" else
                        re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}",v))
            else:require(study_records.FIELD.fullmatch(v))
    return len(s)==len(specs)


def change(s,k,v):
    if k=="filter":
        for child in ("filter_field","comparison","literal"):s.pop(child,None)
    if k=="aggregate" and v in (None,"count"):
        for child in ("measure","arithmetic","second"):s.pop(child,None)
    if k=="arithmetic" and v in (None,"none"):s.pop("second",None)
    if k=="group" and v!="by":s.pop("group_field",None)
    if v is None:s.pop(k,None)
    else:s[k]=v


def compile_slots(s,snapshot,sensitive):
    names=[Path(m["path"]).name for m in snapshot["members"]]
    require(1<=len(names)<=8 and all(n.endswith(".csv") for n in names) and validate(s,names,sensitive))
    ordered=[names[i-1] for i in s["order"]]
    raw=bridge.PREFIX+" "+",".join(map(str,s["order"]))
    join=where=None
    if len(names)>1:
        keys=[s["key_"+str(i)] for i in s["order"]]
        key=keys[0] if len(set(keys))==1 else "=".join(keys)
        join=dict(key=key,keys=dict(zip(ordered,keys)),type=s["key_type"],cardinality=s["cardinality"])
        raw+=f" join {key} as {s['key_type']} {s['cardinality']}"
    if s["filter"]!="none":
        where=dict(field=s["filter_field"],op=OPS[s["comparison"]],value=s["literal"],type=s["filter"])
        raw+=f" where {where['field']} {where['op']} {where['value']}"
    measure=dict(function=s["aggregate"],left=s.get("measure"),operator=MATH.get(s.get("arithmetic")),
                 right=s.get("second"),group=s.get("group_field"))
    raw+=" "+s["aggregate"]
    if measure["left"]:raw+=" "+measure["left"]
    if measure["operator"]:raw+=" "+measure["operator"]+" "+measure["right"]
    if measure["group"]:raw+=" by "+measure["group"]
    binding=bridge.compile_request(raw,snapshot,snapshot["revision"])
    p=binding["plan"]
    require(p["sources"]==ordered and p["join"]==join and p["where"]==where and p["measure"]==measure
            and p["stage"] is False and p["goal"]==binding["goal"])
    return binding
