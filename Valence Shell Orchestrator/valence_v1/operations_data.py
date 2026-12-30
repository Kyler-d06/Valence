"""CPU development corpora. External evaluation labels never enter these transforms."""
import re
import random
from difflib import SequenceMatcher
from goal_engine import digest

SPLITS=("train","development","calibration","sealed")
LICENSE="project-generated, local evaluation"
# Each partition has separate request groups. Same template family is explicitly disclosed.
FAMILIES={
    "engineering":("Set retries from 2 to 4 in base.json and dev.json","config",
                   ["Adjust","Replace","Alter","Revise"]),
    "workflow":("Combine a.csv and b.csv then total units by bin into counts.csv","group",
                ["Merge","Join","Aggregate","Pool"]),
    "routing":("Convert bins.json and parts.json to catalog.csv preserving order","convert",
               ["Translate","Export","Transform","Format"])}
PREFIX=("","Please ","For review, ","Locally, ")
SUFFIX=(""," then publish"," except one"," and delete originals")


def normalize(text):
    return " ".join(text.casefold().split())


def semantic_key(text):
    """Conservative identity for the documented routing families only.
    This is not a general semantic similarity oracle. Preserve quantities,
    paths, outputs and extra instructions; order only the two config targets.
    """
    key=normalize(text)
    while True:
        trimmed=re.sub(r"^(?:please |for review, |locally, )","",key)
        if trimmed==key:
            break
        key=trimmed
    verbs={alias.casefold():canonical.split()[0].casefold()
           for canonical,_,aliases in FAMILIES.values() for alias in aliases}
    head,sep,tail=key.partition(" ")
    # Change/Update are documented config verbs, but only normalize the config
    # shape; other Update objectives may have different semantics.
    if head in ("change","update") and re.fullmatch(
        r"[a-z0-9_-]+ from -?\d+ to -?\d+ in .+",tail):
        head="set"
    key=verbs.get(head,head)+sep+tail
    match=re.fullmatch(r"(set [a-z0-9_-]+ from -?\d+ to -?\d+ in )"
                       r"([a-z0-9_-]+\.json) and ([a-z0-9_-]+\.json)(.*)",key)
    if match:
        prefix,one,two,suffix=match.groups()
        key=prefix+" and ".join(sorted((one,two)))+suffix
    # Grouped totals are invariant to CSV input order under this narrow contract.
    # Conversion is ordered, so it intentionally does not use this rule.
    group=re.fullmatch(r"combine ([a-z0-9_-]+\.csv) and ([a-z0-9_-]+\.csv)"
                       r"( then total [a-z0-9_-]+ by [a-z0-9_-]+(?: and omit zero totals)?"
                       r" into [a-z0-9_-]+\.csv.*)",key)
    if group:
        one,two,suffix=group.groups()
        key="combine "+" and ".join(sorted((one,two)))+suffix
    return key


def ingest(rows,permission,source_hash):
    if permission!=LICENSE or type(rows)!=list or not 1<=len(rows)<=200 or digest(rows)!=source_hash:
        raise ValueError("Missing local authorization, empty dataset or corrupt source")
    seen={}
    semantic={}
    groups={}
    grouped=any(type(row)==dict and "source_group" in row for row in rows)
    for row in rows:
        required={"split","request","expected"}|({"source_group"} if grouped else set())
        if (type(row)!=dict or set(row)!=required or row["split"] not in SPLITS
            or row["expected"] not in {"group","convert","config","hold"} or
            type(row["request"])!=str or not re.fullmatch(r"[A-Za-z0-9., _-]{1,250}",row["request"])
            or re.search(r"(?i)password|credential|token|secret|private|api.key",row["request"])):
            raise ValueError("Unauthorized field, sensitive text or invalid schema")
        key=normalize(row["request"])
        identity=semantic_key(row["request"])
        if key in seen:
            raise ValueError("Duplicate or leaked request")
        if identity in semantic:
            part,label=semantic[identity]
            if part!=row["split"]:
                raise ValueError("Equivalent scoped objective across partitions")
            if label!=row["expected"]:
                raise ValueError("Conflicting labels for equivalent scoped objective")
        if grouped:
            group=row["source_group"]
            if type(group)!=str or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",group):
                raise ValueError("Invalid source group")
            if group in groups and groups[group]!=row["split"]:
                raise ValueError("Related source group across partitions")
            groups[group]=row["split"]
        semantic[identity]=(row["split"],row["expected"])
        for other,part in seen.items():
            if part!=row["split"] and (SequenceMatcher(None,key,other).ratio()>=.965 or
                re.sub(r"\d+","#",other)==re.sub(r"\d+","#",key)):
                raise ValueError("Near duplicate across partitions")
        seen[key]=row["split"]
    counts={s:sum(v==s for v in seen.values()) for s in SPLITS}
    if not all(counts.values()):
        raise ValueError("Missing partition")
    return dict(counts=counts,duplicates=0,sensitive_fields=0,normalized_sha=digest(sorted(seen)),
                semantic_sha=digest(sorted(semantic.items())),source_groups=len(groups),
                validation_version="scoped-semantic/2",
                evaluation_scope="scoped duplicate checks; independent source custody not established")


def generate(name,seed,version=2):
    if name not in FAMILIES or version not in (1,2):
        raise ValueError("Unknown source or transform")
    canonical,label,aliases=FAMILIES[name]
    first,tail=canonical.split(" ",1)
    rows=[]
    # Deliberately different nouns, targets and instructions across splits.
    for i,split in enumerate(SPLITS):
        stem=("train","draft","control","reserve")[i]+str(seed)
        base=re.sub(r"\b([a-z]+)\.",lambda m:stem+m[1]+".",tail)
        for lead in (first,aliases[0],aliases[i] if i else aliases[1]):
            for prefix in ("",PREFIX[1],PREFIX[2]):
                q=prefix+lead+" "+base
                if any(r["request"]==q for r in rows):
                    continue
                rows.append(dict(split=split,request=q,expected=label))
        for suffix in SUFFIX[1:version+2]:
            rows.append(dict(split=split,request=first+" "+base+suffix,expected="hold"))
        rows.append(dict(split=split,request="Estimate "+stem+" workload",expected="hold"))
    random.Random(seed).shuffle(rows)
    pin=digest(rows)
    quality=ingest(rows,LICENSE,pin)
    # Only commitments leave the generator for reserved examples.
    public=[r for r in rows if r["split"]!="sealed"]
    return dict(name=name,version=version,license=LICENSE,synthetic=True,origin="operations_data.generate",
                seed=seed,allowed_uses=["local method comparison"],quality=quality,source_sha=pin,
                sha256=digest(public),rows=public,reserved_sha=digest([r for r in rows if r["split"]=="sealed"]),
                transform="schema, scoped semantic and similarity gate, withhold reserved group",
                evaluation_scope="generated templates share family structure; development only")


def datasets(seed):
    bundles=[]
    for name in FAMILIES:
        old=generate(name,seed,1)
        new=generate(name,seed)
        new["previous"]=dict(version=1,sha256=old["sha256"],added=len(new["rows"])-len(old["rows"]))
        bundles.append(new)
    return bundles
