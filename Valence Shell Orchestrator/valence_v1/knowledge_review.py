"""In-memory selected text operations; no path access, jobs, persistence or authority."""
from collections import Counter
import hashlib
import re

from knowledge_review_contract import parse, require

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None


LIMIT=12


def _sources(plan,files):
    names=[x["name"] for x in plan["sources"]]
    require(type(files) is dict and set(files)==set(names),"Supply exactly the selected source bytes.")
    require(all(type(v) is bytes and len(v)<=65536 for v in files.values())
            and sum(map(len,files.values()))<=131072,"Selected knowledge byte budget exceeded.")
    result=[]
    for n in names:
        raw=files[n]
        text=raw.decode("utf-8-sig")
        require(all(c.isprintable() or c in "\r\n" for c in text)
                and "\r" not in text.replace("\r\n",""),"Use printable UTF-8 with LF or CRLF.")
        # A terminating newline does not create a phantom line.
        text=text.replace("\r\n","\n")
        lines=text.removesuffix("\n").split("\n") if text else []
        require(len(lines)<=2048 and all(len(x)<=1000 for x in lines),"Selected knowledge line budget exceeded.")
        result.append((n,hashlib.sha256(raw).hexdigest(),lines))
    return result


def cite(source,index,role):
    name,sha,lines=source
    return dict(source=name,sha256=sha,line=index+1,quote=lines[index],role=role)


def field(source,term):
    name,_,lines=source
    matches=[]
    values=set();blank=False
    for i,line in enumerate(lines):
        key,sep,value=line.partition(":")
        if sep and key.strip().casefold()==term.casefold():
            matches.append(cite(source,i,"field"))
            value=value.strip()
            if value:values.add(value)
            else:blank=True
    status=("missing" if not values else "conflict" if len(values)>1 or blank else "unique")
    return dict(source=name,status=status,values=sorted(values),match_count=len(matches),blank=blank),matches


def governing(plan,fields=None):
    ordinal=plan["governing"]
    if ordinal is None:return dict(ordinal=None,source=None,status="none",value=None)
    i=next(i for i,x in enumerate(plan["sources"]) if x["ordinal"]==ordinal)
    name=plan["sources"][i]["name"]
    if fields is None:return dict(ordinal=ordinal,source=name,status="user_designated",value=None)
    entry=fields[i]
    return dict(ordinal=ordinal,source=name,status="user_designated" if entry["status"]=="unique" else "unavailable",
                value=entry["values"][0] if entry["status"]=="unique" else None)


def evaluate(raw,member_names,files):
    """Return exact bounded review or held receipt, never implicit content authority."""
    plan=parse(raw,member_names)
    sources=_sources(plan,files)
    result=dict(schema="selected-knowledge-result/1",plan=plan,
                sources=[dict(name=n,sha256=h) for n,h,_ in sources],
                status="review",finding=None,citations=[],authority=False,execution=False)
    op=plan["operation"];term=plan["term"]
    citations=[]
    if op in ("literal","whole-word"):
        needle=term.casefold()
        for source in sources:
            for i,line in enumerate(source[2]):
                matched=needle in line.casefold() if op=="literal" else any(t.casefold()==needle for t in re.findall(r"\w+",line))
                if matched:citations.append(cite(source,i,"match"))
        result["finding"]=dict(kind=op,status="matched" if citations else "missing",
                               match_count=len(citations),truncated=len(citations)>LIMIT)
        result["citations"]=citations[:LIMIT]
        return result
    if op in ("field","compare-field"):
        fields=[]
        for source in sources:
            f,c=field(source,term);fields.append(f);citations.extend(c)
        if op=="field":
            finding=dict(kind=op,fields=fields)
        else:
            statuses=[x["status"] for x in fields]
            status=("conflict" if "conflict" in statuses else "missing" if "missing" in statuses
                    else "equal" if fields[0]["values"]==fields[1]["values"] else "different")
            finding=dict(kind=op,status=status,fields=fields,governing=governing(plan,fields))
    elif op=="compare-lines":
        a,b=sources
        # Compare exact line multiplicities, independent of document order.
        # Pure reorder is separately marked and supported by first mismatch.
        def unmatched(left,right,role):
            remaining=Counter(right[2]);out=[]
            for i,line in enumerate(left[2]):
                if remaining[line]>0:remaining[line]-=1
                else:out.append(cite(left,i,role))
            return out
        removed=unmatched(a,b,"removed");added=unmatched(b,a,"added")
        citations=removed+added
        same=a[2]==b[2]
        if not same and not citations:
            i=next(i for i,(x,y) in enumerate(zip(a[2],b[2])) if x!=y)
            citations=[cite(a,i,"position-a"),cite(b,i,"position-b")]
        finding=dict(kind=op,status="equal" if same else "reordered" if not (removed or added) else "different",
                     removed_count=len(removed),added_count=len(added),order_equal=same,
                     governing=governing(plan),method="exact line multiplicity; not semantic impact")
    else:
        source=sources[0];steps=[]
        malformed=False
        for i,line in enumerate(source[2]):
            marker=re.match(r"^\s*\d+( *)([.)\]\-–—−:：）］．、。])(.*)$",line)
            if marker:
                # Decimal continuations (2.5), compact times/ranges (2:30,
                # 2-3), and spaced numeric ranges are ordinary numeric
                # prose, not numbered step markers. Alternate punctuation
                # with nonnumeric or absent body is a plausible malformed step.
                before,delimiter,tail=marker.groups()
                numeric_continuation=(delimiter in ".．-–—−:：" and not before and bool(re.match(r"\d",tail)))
                numeric_range=(delimiter in "-–—−:：" and bool(re.fullmatch(r" *[0-9]+(?:\.[0-9]+)?(?: [A-Za-zµ°%]+)? *",tail)))
                if numeric_continuation or numeric_range:continue
                m=re.fullmatch(r"([1-9][0-9]{0,2})[.)] (\S.*)",line)
                if not m or int(m[1])!=len(steps)+1:
                    malformed=True;break
                steps.append(dict(number=int(m[1]),text=m[2],line=i+1))
                citations.append(cite(source,i,"step"))
        if malformed or not steps:
            result.update(status="held",finding=dict(kind=op,status="missing_or_ambiguous_steps"))
            return result
        finding=dict(kind=op,status="numbered_steps",steps=steps,limitation="Numbered lines only; no execution or inferred instructions.")
    if len(citations)>LIMIT:
        result.update(status="held",finding=dict(kind=op,status="citation_budget_exceeded",required_citations=len(citations)))
    else:
        result.update(finding=finding,citations=citations)
    return result
