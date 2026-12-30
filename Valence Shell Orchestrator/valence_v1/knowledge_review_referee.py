"""Independent typed knowledge replay from supplied raw bytes, no candidate imports."""
import hashlib

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None



def check(ok):
    if not ok:raise ValueError("Independent knowledge verification disagreed or input held.")


def _plan(raw,names):
    # Independent delimiter parser, rather than the candidate's regex grammar.
    check(type(raw) is str and 0<len(raw)<=500 and raw.isprintable())
    check(type(names) in (list,tuple) and 1<=len(names)<=8)
    folded=set()
    for n in names:
        check(type(n) is str and 0<len(n)<=180 and n.isprintable() and n==n.strip()
              and n[0]!="." and n[-1]!="." and not any(c in '\\/:*?"<>|' for c in n)
              and n.lower().endswith((".txt",".md")) and n.casefold() not in folded)
        folded.add(n.casefold())
    prefix="knowledge selected sources "
    check(raw.startswith(prefix))
    order_text,sep,tail=raw[len(prefix):].partition(" ")
    digits=order_text.split(",")
    check(sep and all(x in tuple("12345678") for x in digits))
    order=list(map(int,digits))
    check(sorted(order)==list(range(1,len(names)+1)))
    term=None;gov=None
    def quoted(value):
        check(value.startswith('"'))
        term,separator,rest=value[1:].partition('"')
        check(separator and 1<=len(term)<=100 and term.isprintable() and term.strip())
        return term,rest
    def govern(value):
        check(value in tuple("12345678")+("none",))
        return None if value=="none" else int(value)
    if tail=="review SOP steps":
        op="review-sop";check(len(order)==1)
    elif tail.startswith("compare lines governing "):
        op="compare-lines";gov=govern(tail[len("compare lines governing "):])
    elif tail.startswith("compare field "):
        op="compare-field";term,rest=quoted(tail[len("compare field "):])
        check(rest.startswith(" governing "))
        gov=govern(rest[len(" governing "):])
    else:
        op,space,argument=tail.partition(" ")
        check(space and op in ("literal","whole-word","field"))
        term,rest=quoted(argument);check(rest=="")
    if op.startswith("compare-"):
        check(len(order)==2 and (gov is None or gov in order))
    if op=="whole-word":check(all(c=="_" or c.isalnum() for c in term))
    if op in ("field","compare-field"):check(term==term.strip() and ":" not in term)
    return dict(schema="selected-knowledge/1",original=raw,operation=op,term=term,governing=gov,
                sources=[dict(ordinal=i,name=names[i-1]) for i in order],authority=False,execution=False)


def _read(plan,files):
    check(type(files) is dict and set(files)=={x["name"] for x in plan["sources"]})
    check(all(type(v) is bytes and len(v)<=65536 for v in files.values()) and sum(map(len,files.values()))<=131072)
    out=[]
    for selected in plan["sources"]:
        name=selected["name"];blob=files[name]
        text=blob.decode("utf-8")
        if text.startswith("\ufeff"):text=text[1:]
        text=text.replace("\r\n","\n")
        check(all(c=="\n" or c.isprintable() for c in text))
        lines=text.splitlines()
        check(len(lines)<=2048 and all(len(x)<=1000 for x in lines))
        out.append(dict(name=name,sha256=hashlib.sha256(blob).hexdigest(),lines=lines))
    return out


def _citation(source,i,role):
    return dict(source=source["name"],sha256=source["sha256"],line=i+1,quote=source["lines"][i],role=role)


def _words(line):
    # Character-walk tokenizer independent of candidate regex.
    token=""
    for c in line:
        if c=="_" or c.isalnum():token+=c
        elif token:
            yield token
            token=""
    if token:yield token


def _field(source,term):
    refs=[];unique=[];empty=False
    for i,line in enumerate(source["lines"]):
        pos=line.find(":")
        if pos<0 or line[:pos].strip().casefold()!=term.casefold():continue
        refs.append(_citation(source,i,"field"))
        value=line[pos+1:].strip()
        if not value:empty=True
        elif value not in unique:unique.append(value)
    status="missing"
    if unique:status="unique" if len(unique)==1 and not empty else "conflict"
    return dict(source=source["name"],status=status,values=sorted(unique),match_count=len(refs),blank=empty),refs


def _govern(plan,fields=None):
    n=plan["governing"]
    result=dict(ordinal=n,source=None,status="none",value=None)
    if n is not None:
        for i,s in enumerate(plan["sources"]):
            if s["ordinal"]==n:
                result.update(source=s["name"],status="user_designated")
                if fields is not None:
                    if fields[i]["status"]=="unique":result["value"]=fields[i]["values"][0]
                    else:result["status"]="unavailable"
                break
    return result


def _replay(raw,names,files):
    plan=_plan(raw,names);sources=_read(plan,files);op=plan["operation"];term=plan["term"]
    out=dict(schema="selected-knowledge-result/1",plan=plan,
             sources=[dict(name=s["name"],sha256=s["sha256"]) for s in sources],
             status="review",finding=None,citations=[],authority=False,execution=False)
    refs=[]
    if op in ("literal","whole-word"):
        needle=term.casefold()
        for source in sources:
            for i,line in enumerate(source["lines"]):
                if op=="literal":match=line.casefold().find(needle)>=0
                else:match=needle in {word.casefold() for word in _words(line)}
                if match:refs.append(_citation(source,i,"match"))
        out["finding"]=dict(kind=op,status="matched" if refs else "missing",
                            match_count=len(refs),truncated=len(refs)>12)
        out["citations"]=refs[:12]
        return out
    if op in ("field","compare-field"):
        entries=[]
        for source in sources:
            entry,found=_field(source,term);entries.append(entry);refs+=found
        if op=="field":finding=dict(kind=op,fields=entries)
        else:
            state="equal"
            if entries[0]["values"]!=entries[1]["values"]:state="different"
            if any(e["status"]=="missing" for e in entries):state="missing"
            if any(e["status"]=="conflict" for e in entries):state="conflict"
            finding=dict(kind=op,status=state,fields=entries,governing=_govern(plan,entries))
    elif op=="compare-lines":
        a,b=sources;used=set();removed=[]
        # Nested earliest-unused line pairing, not a Counter/multiset index.
        for i,line in enumerate(a["lines"]):
            found=False
            for j,other in enumerate(b["lines"]):
                if j not in used and line==other:
                    used.add(j);found=True;break
            if not found:removed.append(_citation(a,i,"removed"))
        added=[_citation(b,j,"added") for j in range(len(b["lines"])) if j not in used]
        refs=removed+added;same=a["lines"]==b["lines"]
        status="equal" if same else "different" if refs else "reordered"
        if status=="reordered":
            for i,line in enumerate(a["lines"]):
                if line!=b["lines"][i]:
                    refs=[_citation(a,i,"position-a"),_citation(b,i,"position-b")];break
        finding=dict(kind=op,status=status,removed_count=len(removed),added_count=len(added),
                     order_equal=same,governing=_govern(plan),method="exact line multiplicity; not semantic impact")
    else:
        steps=[];source=sources[0];malformed=False
        for i,line in enumerate(source["lines"]):
            stripped=line.lstrip();j=0
            while j<len(stripped) and stripped[j].isdecimal():j+=1
            if not j:continue
            number=stripped[:j];k=j
            while k<len(stripped) and stripped[k]==" ":k+=1
            if k==len(stripped) or stripped[k] not in ".)]-–—−:：）］．、。":continue
            marker=stripped[k];body=stripped[k+1:]
            if marker in ".．-–—−:：" and k==j and body and body[0].isdecimal():continue
            parts=body.strip(" ").split(" ")
            number_parts=parts[0].split(".")
            numeric=1<=len(number_parts)<=2 and all(p and all("0"<=c<="9" for c in p) for p in number_parts)
            unit=(len(parts)==1 or len(parts)==2 and parts[1] and
                  all("A"<=c<="Z" or "a"<=c<="z" or c in "µ°%" for c in parts[1]))
            if marker in "-–—−:：" and numeric and unit:continue
            if (stripped!=line or k!=j or marker not in ".)" or not (1<=j<=3) or number!=str(len(steps)+1)
                or not body.startswith(" ") or len(body)<2 or body[1].isspace()):
                malformed=True;break
            steps.append(dict(number=len(steps)+1,text=body[1:],line=i+1))
            refs.append(_citation(source,i,"step"))
        if malformed or not steps:
            out.update(status="held",finding=dict(kind=op,status="missing_or_ambiguous_steps"))
            return out
        finding=dict(kind=op,status="numbered_steps",steps=steps,limitation="Numbered lines only; no execution or inferred instructions.")
    if len(refs)>12:out.update(status="held",finding=dict(kind=op,status="citation_budget_exceeded",required_citations=len(refs)))
    else:out.update(finding=finding,citations=refs)
    return out


def _exact(a,b):
    if type(a) is not type(b):return False
    if type(a) is dict:return a.keys()==b.keys() and all(_exact(a[k],b[k]) for k in a)
    if type(a) is list:return len(a)==len(b) and all(_exact(x,y) for x,y in zip(a,b))
    return a==b


def verify(raw,member_names,files,result):
    """Independently rederive strict complete result, including holds and exact citations."""
    expected=_replay(raw,member_names,files)
    check(_exact(result,expected))
    return dict(schema="selected-knowledge-verification/1",matched=True,authority=False,execution=False,
                status=expected["status"],method="independent delimiter parser, token walk and exact source replay")
