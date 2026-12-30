"""Small, read-only local knowledge retrieval. Notes are evidence leads, not instructions."""
import hashlib,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4]/"Knowledge"
STOP=set("what how can could would should did does do is are was were the a an of to on and or in for me my it with about please show tell find search knowledge research improve improvement improved testing test results result learned".split())
def terms(s):
    return {re.sub(r"(ing|ed|s)$","",w) if len(w)>5 else w for w in re.findall(r"[a-z0-9]+",s.casefold()) if len(w)>1 and w not in STOP}
def search(query,root=ROOT,limit=4):
    q=terms(query)
    if not q:return []
    root=root.absolute()
    if root.resolve()!=root:return []
    matches=[]
    for path in sorted(root.glob("*.md"))[:256]:
        try:
            if path.resolve()!=path or path.stat().st_size>262144 or path.stat().st_nlink!=1:continue
            raw=path.read_bytes();txt=raw.decode("utf-8")
        except (OSError,UnicodeError):continue
        title=terms(path.stem);sha=hashlib.sha256(raw).hexdigest()
        for i,line in enumerate(txt.splitlines(),1):
            if len(line.strip())<45 or line.lstrip().startswith(("#","|---")):continue
            hits=q & terms(line)
            if not hits and not (q&title):continue
            score=7*len(q&title)+5*len(hits)+len(q&title&hits)+2*int(bool(re.search(r"\d+[/%.]",line)))+3*int(bool(re.search(r"no .*advantage|regress|negative|held|worse",line,re.I)))
            matches.append((score,path.name,i,line.strip()[:550],sha))
    selected=[];seen=set()
    for score,name,i,line,sha in sorted(matches,key=lambda x:(-x[0],x[1],x[2])):
        if sum(x["source"]==name for x in selected)>=2:continue
        seen.add(name);selected.append(dict(source=name,line=i,excerpt=line,sha256=sha,kind="historical note"))
        if len(selected)==limit:break
    return selected
def reply(question):
    found=search(question)
    if not found:msg="No matching local knowledge records. This is not a live web search."
    else:msg="From your Knowledge folder (historical records, not fresh verification):\n\n"+"\n\n".join(f"{x['source']} — line {x['line']}\n{x['excerpt']}\nSource SHA-256: {x['sha256'][:12]}..." for x in found)
    return dict(text=msg,usage={"total_tokens":0},model="Knowledge search",status="proposed",sources=found)
def record_build(result,root=ROOT):
    """Append a small, immutable lesson for a terminal approved job, including holds.
    Never promote a note or copy user briefs/model text into the Knowledge folder.
    """
    import json
    state=result.get("state")
    if state not in {"queued","held","failed","stale","needs_review","completed"}:return None
    if type(result.get("job")) is not int or type(result.get("attempt")) is not int:return None
    usage=result.get("tokens") or {}
    info={"job":result["job"],"attempt":result["attempt"],"state":state,"checks_passed":result.get("checks_passed") is True,
          "tokens":usage.get("total_tokens"),"calls":usage.get("calls"),
          "scope":"Valence replays generated examples; independent behavioral truth not established"}
    if type(info["tokens"]) is not int:info["tokens"]=None
    if type(info["calls"]) is not int:info["calls"]=None
    pin=hashlib.sha256(json.dumps(info,sort_keys=True).encode()).hexdigest()
    root=root.absolute()
    if root.resolve()!=root:raise ValueError("Redirected Knowledge folder")
    path=root/f"Build Job {info['job']}-{info['attempt']} {pin[:10]}.md"
    body=f"# Build Job {info['job']} / {info['attempt']}\n\nHistorical result: {state}.\n\nGenerated acceptance checks passed: {info['checks_passed']}. Calls: {info['calls']}; tokens: {info['tokens']}. Unknown counts remain unknown.\n\n{info['scope']}. Inspect the current Valence receipt before using output. No automatic deployment.\n\nResult summary SHA-256: {pin}\n"
    try:
        with path.open("x",encoding="utf8") as f:f.write(body)
    except FileExistsError:
        if path.read_text(encoding="utf8")!=body:raise ValueError("Knowledge record changed")
    return path
