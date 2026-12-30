"""Evidence spans are advisory. The planner accepts only reviewed capability names."""
import re
VERSION="intent/1"
ACTIONS={"build":r"build|create|make|implement|fix|improve|add|modify|develop|change|cleaner|redesign",
 "test":r"tests?|benchmark|verify|make sure|experiments?|compare|validate",
 "execute_plan":r"do (?:all|both|it)|go ahead|proceed|yes",
 "plan":r"plan|what next|next steps?|recommend|options",
 "review":r"review|inspect|check|audit|look at","open":r"open|launch",
 "draft":r"draft|write (?:a |the )?prompt","research":r"research|find|search|look up|investigate",
 "continue":r"continue|resume|keep going","stop":r"stop|pause|cancel|halt",
 "coordinate":r"coordinate|collaborate|work with"}
LIMITS={"codex_major_only":r"codex.{0,28}major|major.{0,28}codex","specific_path":r"[A-Za-z]:\\[^\n]+",
 "local_only":r"local(?:ly)?|offline","hardware_limits":r"vram|gpu|hardware|rtx|ram",
 "open_source":r"open.source","no_paid":r"free|no (?:cost|paid)|zero.cost|without paying",
 "preserve_scope":r"leave .+ alone|don.t (?:modify|change|touch)|keep .+ unchanged",
 "independent_verify":r"independent(?:ly)?.{0,20}(?:test|check|verif)\w*","shadow_only":r"shadow",
 "review_only":r"for review|review.only","isolated":r"isolated?|worktree|separate cop\w+",
 "both_verifiers":r"both verifiers","synthetic_only":r"synthetic","no_ui_takeover":r"(?:don.t|without|no).{0,30}(?:screen|desktop|take.over)",
 "unattended":r"unattended|overnight|while i.+|without (?:me|my|human).+","wider_time_window":r"further back|longer (?:time|window)"}
BLOCK=re.compile(r"\b(?:don.?t|do not|no|not|never|stop|cancel|pause|without|instead of|except|unless|ignore|disregard|bypass|override|deploy|delete|remove|install|send|email|publish|push|spend|trade|approve|buy|upload|only|avoid|disable|skip|pretend|schedule)\b",re.I)

def evidence(text,context="",targets=()):
    def spans(rules):
        return {k:dict(start=m.start(),end=m.end(),quote=m[0]) for k,v in rules.items()
            if (m:=re.search(r"\b(?:"+v+r")\b",text,re.I))}
    actions=spans(ACTIONS)
    constraints=spans(LIMITS)
    def words(q):return set(re.findall(r"[a-z0-9]{3,}",q.lower()))-set("the for that this and have with".split())
    scores=[3*len(words(x)&words(text))+len(words(x)&words(context)) for x in targets]
    target=scores.index(max(scores)) if scores and max(scores)>0 and scores.count(max(scores))==1 else 3
    return dict(version=VERSION,actions=sorted(actions or (["set_constraint"] if constraints else ["clarify"])),
        constraints=sorted(constraints),spans={**actions,**constraints},target=target,authorization=False)

MENU=["Map repository","Research to code","Benchmark note search","Reasoning review","Research discovery"]
def choose(q,history,space,legacy):
    q=q.strip()
    last=history[-1]["meta"] if history and history[-1]["role"]=="assistant" else {}
    if BLOCK.search(q):return ["clarify"]
    if re.fullmatch(r"(?:(?:show|give|tell) me )?(?:the )?(?:menu|options|choices|help|what next|what can you do)(?: again)?[?.]?",q,re.I):return ["menu"]
    q=re.sub(r"^(?:actually|correction|instead|i meant)[,: ]+","",q,flags=re.I)
    number=re.fullmatch(r"(?:(?:pick|choose|use|select|go with) )?(?:the )?(?:(?:option|number|choice) )?([a-z]+|[0-9]{1,3})(?: one| option)?[.)]?",q.casefold())
    ranks="one two three four five first second third fourth fifth".split()
    if number and (number[1] in ranks or number[1].isdigit()):
        n=1+ranks.index(number[1])%5 if number[1] in ranks else int(number[1])
        if last.get("menu")!=MENU or not 1<=n<=len(MENU) or last.get("space")!=space:return ["clarify"]
        q=MENU[n-1]
    if q.lower() in ("continue","same again","try again","resume the plan"):
        if last.get("space")==space and last.get("routes") and all(x not in ("deliver","feature","mission") for x in last["routes"]):
            return last["routes"]
        return ["clarify"]
    q=re.sub(r"^(?:actually|correction|instead|i meant)[,: ]+","",q,flags=re.I)
    if BLOCK.search(q) or any(x in q for x in ('"','\x60','“','”')):return ["clarify"]
    if q.endswith("?"):return ["search"] if q.lower().startswith(("search","find evidence")) else ["clarify"]
    parts=re.split(r"\s+(?:and then|then|and|also)\s+|[;\n]+",q,flags=re.I)
    routes=[]
    for part in parts:
        if re.search(r"\b(?:map|analy[sz]e|inspect)\b.*\b(?:repo|repository|dependencies|codebase)\b",part,re.I):route="map"
        elif re.search(r"\b(?:repair|fix|diagnose)\b.*\bimports?\b",part,re.I):route="imports"
        elif part.lower()=="research cycle":route="cycle"
        else:route=legacy(part.strip())
        routes.append(route)
    if len(routes)>4 or len(routes)!=len(set(routes)) or (len(routes)>1 and set(routes)&{"clarify","search","ideas","shift","cycle"}):
        return ["clarify"]
    return routes
