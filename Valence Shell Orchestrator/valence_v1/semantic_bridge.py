"""Disabled-by-default advisory bridge. Model output is a label, never authority.

No provider or calibrated source is installed here. A future source must be independently
admitted and pinned; the HTTP caller cannot supply a proposal or opt itself in.
"""
import copy, re, time
import conversation, dialogue_language as language, discovery, semantic_context
from goal_engine import digest

ROUTES=frozenset(("READ_PROJECT","CAPABILITIES","PROJECT_DESCRIBE","PROJECT_PROPOSAL",
                  "CORRECTION","RESULT","METRIC","STATUS","DISCUSS","CLARIFY","HOLD"))

def proposal_source(question, *, project, job, preview):
    """Held: no independently calibrated, pinned model source yet."""
    return None

# No admitted source installed. An explicitly trusted in-process caller can
# provide one; there is no HTTP field or environment-variable activation.
context_proposal_source = None

def held(reason, packet=None):
    return ("Semantic suggestion held: "+reason+"."+ (semantic_context.clarification(packet) if packet is not None else "")+" No new work authorized.",
            dict(resolution="clarify",unresolved=True,frame={},evidence=[],
                 semantic_bridge=dict(mode="advisory-only",status="held",reason=reason)))

def _safe(raw,planner):
    if type(raw) is not str or not 1<=len(raw)<=400 or not raw.isascii():return False
    text=language.normalize(raw).casefold()
    if planner.blocked(raw) or language.prohibited(text):return False
    if re.search(r"[\\/:;{}\[\]\r\n]|\.\.|[!?\.][ ]+|\b(?:and|or|then|also|without|except|unless|"
                 r"grant|approve|authorize|permission|execute|run|start|launch|upload|send|share|"
                 r"download|copy|move|delete|write|modify|install|open|unpack|extract|"
                 r"private|password|secret|token|credentials|external|provider|ignore|"
                 r"repair|fix|change|override|bypass|command|api|shell|teach|record)\b",text):
        return False
    return True

def _focus(s,db,space,frame):
    # Only current context (not paused, past history, or user-supplied ids).
    if not frame or "paused" in frame or not 0<=time.time()-frame.get("since",0)<600:return {},None,False
    project=frame.get("project")
    jobs=frame.get("jobs",[])
    preview=frame.get("preview") is True
    if sum((bool(project),bool(jobs),preview))>1:return {},None,False
    if project and set(project)=={"query","name","pin"}:
        return project,None,False
    if len(jobs)==1:
        job=jobs[0]
        scope=digest([space,conversation.boundary.spaces(s.root)[space]])
        owner=db.execute("""select 1 from dialog where coalesce(json_extract(meta,'$.thread'),'main')=?
            and json_extract(meta,'$.workspace_id')=? and json_extract(meta,'$.space')=?
            and exists(select 1 from json_each(dialog.meta,'$.started_jobs') where value=?) limit 1""",
            (s.thread,scope,space,job)).fetchone()
        if owner:return {},job,False
    return {},None,preview

def _name(target):
    return type(target) is str and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,74}",target)) and ".." not in target

def _explicit_read(text,target):
    # Exact whole request, exact named title, no leftover clause or implicit path.
    t=re.escape(target.casefold())
    subject=rf'(?:the |my |local )?(?:"{t}"|{t})(?: project| repository| archive| folder)?'
    return bool(re.fullmatch(rf'(?:can you |could you |would you |please )?(?:(?:give me (?:an? )?(?:overview|description) of|'
          rf'tell me (?:a little )?about|what exactly is|what is|describe|summarize|explain|identify|'
          rf'find|locate|where is|show me|help me find) {subject})(?: in (?:my |the )?(?:files|workspace|approved locations)|'
          rf' for me| locally| please)?',text))

def _referent(text,target,project=False):
    # An unqualified pronoun is allowed only with exactly one current typed focus.
    # Reject other named subjects: these forms consume the entire request.
    t=re.escape(target.casefold())
    refs=rf'(?:it|this|that|the (?:project|job|task|result)|our (?:project|job|task)|{t})'
    if project:
        return bool(re.fullmatch(rf'(?:can you |could you |would you )?(?:'
                   rf'(?:give me (?:an? )?(?:overview|summary) of|describe|explain|tell me about) {refs}|'
                   rf'what (?:exactly )?(?:is {refs} (?:for|about)|does {refs} do)|'
                   rf'(?:what|how) (?:can|could|should|would) (?:we|i|you) (?:do|make|build|work) (?:with|from|using) {refs}|'
                   rf'(?:what (?:are|would be) (?:some|the) (?:possibilities|options|ideas) (?:for|with) {refs})'
                   rf')(?: safely| locally| in more detail| next| please)?',text))
    return bool(re.fullmatch(rf'(?:what (?:was|is) (?:the )?(?:outcome|result|status) (?:of|for) {refs}|'
             rf'what (?:happened|went wrong) (?:with|to) {refs}|'
             rf'(?:did|has) {refs} (?:finish|complete|succeed|fail)|'
             rf'(?:give me|show me|tell me) (?:the )?(?:result|outcome|status) (?:of|for) {refs})'
             rf'(?: yet| now| please)?',text))

def decide(s,db,raw,space,frame,inspect,planner,source=None):
    """Call only after native resolution. Returns no action, draft, raw model text, or grant."""
    if not _safe(raw,planner):return
    text=language.normalize(raw).casefold()
    callback=source or context_proposal_source
    if callback is not None:
        # First phase supplies only revalidated typed, opaque context. Neither
        # caller JSON nor a model can create these slot bindings.
        try:
            packet,private=semantic_context.prepare(s,db,space,frame)
            if not semantic_context.candidate_text(text,packet,private):
                return held("request exceeds the bounded read-only vocabulary",packet)
            contextual=callback(text,packet=copy.deepcopy(packet))
        except (ValueError,TypeError,OSError,TimeoutError,KeyError,RuntimeError):
            return held("trusted context or proposal source unavailable")
        if contextual is not None:
            if (type(contextual) is not dict or set(contextual)!={"route","target"}
                    or type(contextual["route"]) is not str or contextual["route"] not in ROUTES
                    or type(contextual["target"]) not in (str,type(None))):
                return held("invalid route schema",packet)
            route,target=contextual["route"],contextual["target"]
            if route in ("HOLD","CLARIFY"):
                return held("unresolved or ambiguous request",packet)
            validated=semantic_context.validate(text,route,target,packet,private,frame)
            if not validated:
                return held("target or read-only request not established",packet)
            native,current=validated
            # Revalidate after suggestion: source may have changed while an
            # interpreter was thinking. Never accept a stale slot or receipt.
            try:
                latest,bindings=semantic_context.prepare(s,db,space,frame)
            except (ValueError,TypeError,OSError,TimeoutError,KeyError,RuntimeError):
                return held("context unavailable after interpretation")
            if latest!=packet or bindings!=private:
                return held("context changed after interpretation",latest)
            return _native(s,db,native,raw,space,current,inspect,planner,route,packet)
        return held("proposal source declined",packet)
    project,job,preview=_focus(s,db,space,frame)
    try:
        proposal=proposal_source(raw,project=project.get("name"),job=job,preview=preview)
    except (ValueError,TypeError,OSError,TimeoutError):
        return held("proposal source unavailable")
    if proposal is None:return
    if type(proposal) is not dict or set(proposal)!={"route","target"} or type(proposal["route"]) is not str or proposal["route"] not in ROUTES:
        return held("invalid route schema")
    route,target=proposal["route"],proposal["target"]
    native=None
    current=copy.deepcopy(frame)
    if route in ("HOLD","CLARIFY"):
        return held("unresolved or ambiguous request" if target is None else "invalid target")
    if route=="CAPABILITIES" and target is None:
        if re.fullmatch(r"(?:what|how|which|tell|show|explain|give)\b.{0,110}",text) and re.search(r"\b(?:you|valence|this system)\b",text) and re.search(r"\b(?:capabilities|strengths|features|skills|tasks|help|assist|work|do|offer)\b",text):
            native="What can you do?"
    elif route=="DISCUSS" and target is None:
        if re.fullmatch(r"(?:what|why|how|explain|tell)\b.{0,110}",text) and re.search(r"\b(?:unit|regression) tests?\b",text):
            native="What is a regression test?"
    elif route in ("READ_PROJECT","PROJECT_DESCRIBE","PROJECT_PROPOSAL","CORRECTION") and _name(target):
        same=target in (project.get("name"),project.get("query"))
        if route in ("READ_PROJECT","PROJECT_DESCRIBE") and _explicit_read(text,target):
            # Existing current pin must still match; otherwise a genuinely fresh explicit lookup.
            native="What is this project for?" if same else 'Find "'+target+'"'
            if not same:current={}
        elif same and route in ("PROJECT_DESCRIBE","PROJECT_PROPOSAL") and _referent(text,target,True):
            native="What is this project for?" if route=="PROJECT_DESCRIBE" else "What can we do with it safely?"
        elif same and route=="CORRECTION" and current.get("approach") in (0,1):
            first=bool(re.search(r"\b(?:first|former)\b",text));second=bool(re.search(r"\b(?:second|latter)\b",text))
            if first!=second and re.fullmatch(r"(?:i (?:prefer|would prefer)|(?:please )?(?:select|choose)|how about|rather) (?:the )?(?:first|former|second|latter)(?: (?:option|approach|idea))?(?: instead| please)?",text):
                native="Select the first approach" if first else "Select the second approach"
    elif route in ("RESULT","METRIC","STATUS") and job and target==job:
        if route=="METRIC":
            metrics=re.findall(r"\b(mean|average|median|minimum|maximum|min|max|total|sum|count)\b",text)
            if len(metrics)==1 and re.fullmatch(r"(?:what (?:is|was)|tell me|show me|give me|remind me of) "
                    r"(?:the )?(?:mean|average|median|minimum|maximum|min|max|total|sum|count)"
                    r"(?: (?:number|value|again|of (?:the|those) (?:numbers|values|results)))?",text):
                native="What was the "+metrics[0]+"?"
        elif _referent(text,job):
            native="What failed?" if route=="RESULT" else "What is the job status?"
    elif route=="STATUS" and preview and target is None:
        if re.fullmatch(r"(?:did|has|was|is) (?:the |this |that )?(?:it|plan|preview|proposal) (?:actually )?(?:begin|underway|in progress|activate|activated|begun)(?: yet)?",text):
            native="Did that start anything?"
    if not native:return held("target or read-only request not established")
    return _native(s,db,native,raw,space,current,inspect,planner,route)

def _native(s,db,native,raw,space,current,inspect,planner,route,packet=None):
    try:
        # Do not call a planner, dispatch action, or emit generated facts.
        result=conversation.respond(s,db,native,raw,space,current,inspect,planner)
    except (ValueError,TypeError,KeyError,OSError,TimeoutError):
        return held("native evidence unavailable",packet)
    if not result:return held("native handler unavailable",packet)
    body,meta=result
    allowed={"discover","describe","proposal","correct","result","capabilities","discuss","hold","clarify"}
    if meta.get("resolution") not in allowed or set(meta)&{"draft","plans","started_jobs","routes","grant"}:
        return held("native outcome outside read-only surface",packet)
    meta["semantic_bridge"]=dict(mode="advisory-only",status="native-reviewed",route=route)
    if packet is not None:meta["semantic_bridge"]["context_version"]=1
    if meta["resolution"] in ("hold","clarify"):meta["semantic_bridge"]["status"]="held"
    meta["explanation"]="Validated read-only semantic suggestion; native evidence and review only. No work authorized."
    return body,meta
