"""Lossless local intent proposals from public selection metadata only.

Factor the request into discourse, scope, operation and argument slots. Only
complete parses reach the existing one-shot consent gate, which parses again.
"""
from dataclasses import dataclass
import re

_DOC = r"(?:file|document|manual|text|doc|notes?|attachment|guide|report|readme)"
_FOLDER = r"(?:folder|repository|repo|project|checkout|directory)"
_PICK = r"(?:selected|attached|chosen|picked|highlighted|uploaded)"
_ACTION = r"(?:summari[sz]e|gist|overview|summary|rundown|recap|main points|takeaways|find|look up|locate|search|check|list|scan|extract|field|review|inspect|map|value|read|mention|contain|show|cover|about)"
_REVIEW_FILES = "Name up to eight exact supported root filenames to review, including a license and manifests. No folder contents were read."
_FIELD = "Which exact field label do you want? Quote a multiword label, or ask for a literal lookup."
_LOOKUP = "Which literal text should I find? Quote the words, including any punctuation."
_CONSTRAINT = "I cannot account for every clause. Which single read-only operation should I review? Keep any required constraints explicit."
_PLAN = "Which two to six registered steps should I plan, in order? Include each input and separate steps with then."
_QUOTES = {'"':'"',"'":"'","`":"`",chr(8220):chr(8221),chr(8216):chr(8217)}
_PREFIX = r"(?:(?:please|kindly)[, ]+)?(?:(?:could|can|would|will) (?:you|I (?:get|have)) (?:please )?|I'd like (?:you to )?|I (?:need|want) (?:you to )?)?"
_RESERVED = re.compile(r"(?i)\b(?:and|or|then|also|plus|but|except|excluding|only|after|before|unless|if|while|without|with|for|from|in|of|under|to|into|using|by|at|where|all|every|both|not|no|other|another|this|that|its?|the|a|an|file|folder|document|field|value|anything|something|useful|best|important|recommended|about|why|which|how|should|could|would|summarize|details|other|all|details|stuff|please|send|write|save|share|post|export|delete|change|execute|run|email|upload|download|install|show|summari[sz]e|extract|find|explain)\b")


@dataclass(frozen=True)
class Intent:
    kind: str
    verb: str
    arguments: tuple = ()

    def proposal(self):
        return dict(kind=self.kind,goal=" ".join((self.verb,*self.arguments)),
                    content_read=self.kind!="typed_plan",arguments=list(self.arguments))


def clarify(message):
    return dict(kind="clarify",clarify=message,content_read=False)


def mentions(raw):
    if type(raw) is not str:return False
    target=rf"(?:{_DOC}|{_FOLDER})"
    reference=rf"\b(?:(?:this|{_PICK}) {target}|{target} (?:that )?I (?:picked|selected|chose|attached)|my attachment)\b"
    named=r"\b[\w.-]+\.(?:md|txt)\b"
    content_request=re.search(rf"\b(?:{_ACTION}|pull|retrieve|tell|says|saying|outline|brief|read|what is|what's)\b",raw,re.I)
    definite=re.search(rf"\b(?:the|my) (?:local )?{_DOC}\b",raw,re.I)
    return bool(re.search(reference,raw,re.I) or
                (definite or re.search(named,raw,re.I)) and content_request or
                re.search(r"(?i)\b(?:summari[sz]e|recap|overview of|gist of) (?:this|it)\b",raw) or
                re.search(r"(?i)\bstudy\b.*\.(?:md|txt|csv)\b",raw))


def _literal(value):
    if not value or value!=value.strip():return
    if value[0] in _QUOTES:
        end=_QUOTES[value[0]]
        if value[-1]!=end or end in value[1:-1]:return
        value=value[1:-1]
    elif not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,79}",value) or _RESERVED.search(value):
        return
    if value==value.strip() and 1<=len(value)<=100:return value


def _source(item):
    name=re.escape(item["name"])
    noun=_DOC if item["kind"]=="file" else _FOLDER
    exact=rf'(?-i:{name}|"{name}"|\x27{name}\x27|\x60{name}\x60)'
    # A chip is automatically attached to every chat. It is not a reference
    # resolution decision. Require a selected noun or the exact current name.
    return (rf"(?:the selection|(?:the )?{exact}|"
            rf"(?:this |(?:(?:the|my) )?{_PICK} ){noun}|"
            rf"(?:the )?{noun} (?:that )?I (?:picked|selected|chose|attached))")


def _plan(text,sequence):
    marker=re.match(r"(?:(?:make|draft|prepare|create|outline|build|design|propose) (?:me )?(?:a )?)?(?:(?:typed|review-only|read-only) )?(?:plan(?: a workflow)?|workflow) (?:for |to )?",text,re.I)
    if not marker:return
    parts=re.split(r"\s+(?:and then|then|followed by|and afterwards)\s+",text[marker.end():],flags=re.I)
    steps=[]
    for part in parts:
        if re.fullmatch(r"(?:a )?reasoning review|review (?:the )?reasoning",part,re.I):
            part="reasoning review"
        else:
            part=re.sub(r"^analyse ","analyze ",part,flags=re.I)
        steps.append(part)
    goal=" then ".join(steps)
    return Intent("typed_plan","plan",(goal,)).proposal() if sequence(goal) else clarify(_PLAN)


def _repo(text,ref,allowed,bound):
    marker=re.match(r"(?:(?:prepare|draft|propose|create) (?:an? )?(?:native )?adapter(?: proposal| preview)?)\b",text,re.I)
    adapter=bool(marker)
    marker=marker or re.match(r"(?:(?:do|perform|give me) (?:a )?)?(?:(?:static|read-only|local) )?(?:review|inspect|map|inventory|audit|preview)\b",text,re.I)
    if not marker:return clarify(_REVIEW_FILES)
    args=text[marker.end():].strip()
    args=re.sub(r"^(?:of|for) ","",args,flags=re.I)
    args,count=re.subn(rf"^{ref}(?: (?:using|with|for|including)|:|$)","",args,flags=re.I)
    if not bound and not count:return clarify(_REVIEW_FILES)
    args=args.strip()
    args=re.sub(r"^(?:only )?(?:the )?(?:root )?files? ","",args,flags=re.I)
    args=re.sub(r"^only ","",args,flags=re.I)
    names=[]
    for part in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+|\s+",args):
        if len(part)>2 and _QUOTES.get(part[0])==part[-1]:part=part[1:-1]
        if part not in allowed or part in names:return clarify(_REVIEW_FILES)
        names.append(part)
    if not 1<=len(names)<=8:return clarify(_REVIEW_FILES)
    return Intent("adapter_proposal" if adapter else "repository",
                  "prepare adapter" if adapter else "review repository",tuple(names)).proposal()


def _document(text,ref,bound):
    # Existing reader returns a bounded extractive outline, not semantic
    # rewriting or inferred main points. Do not discard those requirements.
    brief=r"(?:(?:brief|short|concise|quick|high-level) )?"
    summary=r"(?:summary|overview|gist|rundown|recap|outline)"
    ask=r"(?:(?:give|show|tell|provide|write|offer)(?: me)? )?"
    scope=rf"(?: (?:of |for |in |from )?{ref})"+("?" if bound else "")
    if (re.fullmatch(rf"(?:briefly )?(?:summari[sz]e|recap|outline){scope}",text,re.I)
        or re.fullmatch(rf"{ask}(?:a |an |the )?{brief}{summary}{scope}",text,re.I)
        or re.fullmatch(rf"what (?:is|are) (?:the )?{summary}{scope}",text,re.I)
        or re.fullmatch(rf"what (?:is {ref} about|does {ref} (?:cover|say|discuss|describe))",text,re.I)):
        return Intent("summary","summarize document").proposal()
    # Field and search operators bind distinct argument types. A bare 'find'
    # needs either quotes, a literal target. Vague unquoted arguments fail the reserved-word check.
    field=re.match(rf"(?:extract|pull(?: out)?|retrieve|read|what is(?: listed (?:as|under))?|what's(?: listed (?:as|under))?|what value does {ref} (?:list|give|show) for|tell me|show me|give me|get me) (?:the )?",text,re.I)
    search=re.match(rf"(?:(?:look up|find|locate|search for|list|show(?! (?:me )?where)(?: me)?)|(?:search|check|scan) {ref} for|where does {ref} (?:mention|contain|say)|(?:show me )?where {ref} (?:says|mentions|contains)|(?:which|what) lines? (?:contain|mention|include)) ",text,re.I)
    if field or search:
        # Prefer the most specific complete operator over a generic lead-in.
        if field and search and field.end()>search.end():
            search=None
        operator=(search or field).group(0)
        # Reference inside a literal query does not bind the requested source.
        # Only an actual leading/trailing source slot or a complete operator
        # that contains the explicit source can authorize a consent request.
        source_operator=(rf"(?:what value does {ref} (?:list|give|show) for|"
                         rf"(?:search|check|scan) {ref} for|where does {ref} (?:mention|contain|say)|"
                         rf"(?:show me )?where {ref} (?:says|mentions|contains)) (?:the )?")
        if not bound and not re.fullmatch(source_operator,operator,re.I):
            return clarify("Which exact selected document should I review? No contents were read.")
        rest=text[(search or field).end():]
        role=re.fullmatch(r"(?:(?:the )?(?:field|value|entry|setting)(?: of| for| named| called)? (.+)|(?:the )?(.+?) (?:field|value))",rest,re.I)
        if role:
            if search and not re.match(r"(?:find|show(?: me)?) ",text,re.I):return clarify(_CONSTRAINT)
            term=_literal(role[1] or role[2])
            return Intent("field","extract",(term,)).proposal() if term else clarify(_FIELD)
        if search:
            # The replayed reader checks case-folded substrings, not word
            # boundaries or exhaustive results. These are different contracts.
            if re.match(r"all (?:mentions|occurrences|instances) of ",rest,re.I) or re.match(r"all (?:(?:literal|exact) )?(?:phrase|word|text|string|term|keyword) ",rest,re.I):
                return clarify("The local lookup returns at most twelve cited matching lines. Is a bounded lookup sufficient?")
            if re.match(r"(?:the )?(?:(?:literal|exact) )?(?:word|keyword) ",rest,re.I):
                return clarify("The local lookup matches substrings, not whole words. Is a bounded substring lookup sufficient?")
            marker=re.match(r"(?:(?:all |the )?(?:(?:literal |exact )?(?:phrase|word|text|string|term|keyword)|(?:mentions|occurrences|instances) of) )",rest,re.I)
            term=_literal(rest[marker.end():] if marker else rest)
            if not marker and not re.match(r'where |show me where ',text,re.I) and re.match(r"(?:show|list) ",text,re.I) and rest[:1] not in _QUOTES:
                term=None
            return Intent("literal_lookup","look up",(term,)).proposal() if term else clarify(_LOOKUP)
        if not re.match(r"(?:show|tell|give|get) ",text,re.I):
            term=_literal(rest)
            if term:return Intent("field","extract",(term,)).proposal()
        return clarify(_FIELD)
    return clarify(_CONSTRAINT)


def parse(raw,item,allowed_files,sequence):
    if (type(raw) is not str or not 1<=len(raw)<=500 or not raw.isprintable() or
        type(item) is not dict or item.get("kind") not in ("file","folder") or
        type(item.get("name")) is not str or not item["name"]):
        return clarify(_CONSTRAINT)
    text=raw.strip()
    if text.endswith(("?",".","!")):text=text[:-1].rstrip()
    text=re.sub(_PREFIX,"",text,count=1,flags=re.I)
    if text.lower().startswith("study ") and item["kind"]=="folder":
        import work_compiler
        goal="study "+text[6:]
        try:contract=work_compiler.study(goal)
        except ValueError as err:return clarify(str(err))
        return dict(goal=goal,kind="study",content_read=True,arguments=contract["sources"])
    ref=_source(item)
    metadata=re.fullmatch(r"(?:(?:what is|show|show me|get|check) (?:the )?)?(?:metadata|size|filename|modified date|expiry)(?: (?:of|for) (.+))?",text,re.I)
    if metadata:
        if metadata[1] and not re.fullmatch(ref,metadata[1],re.I):
            return dict(clarify("That metadata target is not the exact selected item. Select the requested source first."),scope_conflict=True)
        return None
    plan=_plan(text,sequence)
    if plan:return plan
    text=re.sub(r"^(?:in a nutshell|in brief|briefly),? ","",text,flags=re.I)
    text,leading=re.subn(rf"^(?:in|from|within|for|using) {ref},? ","",text,flags=re.I)
    text=re.sub(r"(?: for me|,? please)$","",text,flags=re.I)
    text,trailing=re.subn(rf" (?:from|within|in) {ref}$","",text,flags=re.I)
    bound=bool(leading or trailing)
    if item["kind"]=="folder":return _repo(text,ref,allowed_files,bound)
    if not item["name"].lower().endswith((".txt",".md")):
        return clarify("Select one UTF-8 .txt or .md document, or use an explicit supported project operation.")
    return _document(text,ref,bound)


def allowed(raw,proposal,blocked,language):
    """Retain the directive gate with a scoped filename qualifier and the exact field grammar's
    false positive: 'extract [field] from this document' is transcription,
    not extracting/executing an archive. Both full original grammar and
    bounded canonical field must match, with no other action discarded.
    """
    if not proposal:return False
    # "using only" constrains the complete validated root-file list. Never
    # remove negation, restrictions on the operation, or a second directive.
    policy_text=raw
    if proposal.get("kind")=="repository" and proposal.get("arguments"):
        policy_text=re.sub(r"(?i)\busing only (?=\S)", "using ", raw, count=1)
    if blocked(policy_text):return False
    goal=proposal.get("goal")
    if goal and (blocked(goal) or language.prohibited(language.normalize(goal).casefold())):
        return False
    if language.prohibited(language.normalize(raw).casefold()):
        return bool(goal and proposal.get("kind")=="field")
    return True
