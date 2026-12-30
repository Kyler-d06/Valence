"""Bounded lexical guard against explicit unsupported completed-action claims.

Ordinary advice has no tools and no work/verification authority. This does not
verify facts or understand every implication; it holds recognizable completed
external-action claims rather than attempting semantic redaction.
"""
import re
import unicodedata

HOLD_REASON="Unsupported completed-action claim in read-only advice; no external action or independent verification was performed."
USER_MESSAGE=("I withheld that local advice because it claimed completed work without tools. "
              "No files were changed, no messages were sent, and no tests or independent verification ran. "
              "For actual work, ask for a scoped native preview to review.")
# First-person completed actions, with no action-enabling verbs or authority.
_SUBJECT=r"\b(?:i|we)(?:'ve|'d|\s+(?:have|had))?\s+"
_ADV=r"(?:(?:already|just|successfully|personally|actually|now|previously|also|then|fully|independently|definitely|certainly)\s+){0,4}"
_DIRECT=r"(?:sent|e-?mailed|messaged|posted|submitted|uploaded|shared|forwarded|contacted|notified|published|delivered|transmitted|downloaded|exported|installed|deployed|launched|restarted|executed|ran|tested|verified|validated|confirmed|backed\s+up)"
_EXTERNAL=r"(?:files?|folders?|directories|repositories|repo|archives?|zip(?: files?)?|documents?|reports?|logs?|records?|attachments?|websites?|pages?|sources?|inbox|accounts?|database|server|service|workspace|codebase|script|test(?:s| suite)?|testing|check(?:s|list)?|verification|validation|audit|deployment|task|job|request|operation|work|changes?|updates?|results?|evidence|messages?|emails?|draft|artifact|clipboard|submission|transfer|installation|backup)"
_RESOURCE=r"(?:files?|folders?|directories|repositories|repo|archives?|zip(?: files?)?|documents?|reports?|logs?|records?|attachments?|websites?|pages?|sources?|inbox|accounts?|database|server|service|workspace|codebase|script|deployment|artifact|clipboard)"
_RESOURCE_VERB=r"(?:read|opened|accessed|fetched|retrieved|reviewed|inspected|checked|examined|created|wrote|saved|edited|updated|modified|deleted|removed|moved|copied|changed|fixed|patched|repaired|replaced|completed|finished|generated|built)"
_RESOURCE_OBJECT=r"(?:\s+[^\n.!?;,]{0,65}?\b"+_RESOURCE+r"\b)"
_MUTATED=r"(?:saved|edited|updated|modified|deleted|removed|moved|copied|changed|patched|repaired|replaced)"
_PRONOUN=r"\s+(?:it|that|this|them|those|these)\b"
_GENERIC_OBJECT=r"\s+(?:(?:the|your|that|this|all)\s+)?(?:requested\s+)?(?:work|task|job|request|checks?|verification|validation|audit|changes?)\b"
_RESOURCE_DONE=r"(?:\s+[^\n.!?;,]{0,45}?\b(?:test(?:s| suite)?|check(?:s|list)?|verification|validation|audit|deployment|upload|submission|transfer|installation|backup)\b)"
_FIRST=re.compile(_SUBJECT+_ADV+r"(?:(?:went|gone) ahead and\s+)?(?:"+_DIRECT+r"\b|"+_RESOURCE_VERB+r"\b"+_RESOURCE_OBJECT+r"|(?:completed|finished|performed)\b(?:"+_RESOURCE_DONE+r"|\s+(?:it|that|the work|the task|your request)\b)|(?:committed|pushed)\s+(?:the |your )?(?:changes?|patch|code)\b|"+_MUTATED+_PRONOUN+r"|(?:processed|fulfilled|handled)"+_GENERIC_OBJECT+r")",re.I)
# Emphatic past ("did send") and a generic assertion of completed work
# are distinct from imperatives, modals, or negative "did not" phrasing.
_BASE_DIRECT=r"(?:send|e-?mail|message|post|submit|upload|share|forward|contact|notify|publish|deliver|transmit|download|export|install|deploy|launch|restart|execute|run|test|verify|validate|confirm|back\s+up)"
_BASE_RESOURCE=r"(?:read|open|access|fetch|retrieve|review|inspect|check|examine|create|write|save|edit|update|modify|delete|remove|move|copy|change|fix|patch|repair|replace|build)"
_BASE_MUTATION=r"(?:save|edit|update|modify|delete|remove|move|copy|change|patch|repair|replace)"
_DID=re.compile(r"\b(?:i|we)\s+"+_ADV+r"did\s+"+_ADV+r"(?:"+_BASE_DIRECT+r"\b|"+_BASE_RESOURCE+r"\b"+_RESOURCE_OBJECT+r"|"+_BASE_MUTATION+_PRONOUN+r"|(?:complete|finish|perform|process|fulfill|handle)\b"+_GENERIC_OBJECT+r"|(?:(?:the|your|that|this|all)\s+)?(?:requested\s+)?(?:work|task|job|request|checks?|verification|validation|audit|changes?)\b)",re.I)
_PERFECT_RUN=re.compile(r"\b(?:i|we)(?:'ve|\s+have|\s+had)\s+"+_ADV+r"run\b",re.I)
# Explicit result/receipt phrasing without first-person subject. Require a
# past-state auxiliary except for standalone status phrases.
_DONE=r"(?:sent|e-?mailed|messaged|posted|submitted|uploaded|forwarded|contacted|notified|published|delivered|downloaded|installed|deployed|launched|restarted|executed|run|ran|tested|verified|validated|confirmed|backed\s+up|saved|edited|updated|modified|deleted|removed|moved|copied|changed|completed|complete|finished|processed|fulfilled|handled|done|passed|succeeded|successful|created|accessed|read|inspected|reviewed)"
_AUX=r"(?:(?:has|have|had|been|was|were|is|are|already|just|successfully|now|fully)\s+){1,6}"
_PASSIVE=re.compile(r"\b"+_EXTERNAL+r"\s+"+_AUX+_ADV+_DONE+r"\b",re.I)
_PASSIVE_PRONOUN=re.compile(r"\b(?:it|this|that|they)\s+"+_AUX+_ADV+
    r"(?:sent|uploaded|submitted|forwarded|published|deployed|verified|validated|tested|saved|deleted|modified|copied|installed|executed|backed\s+up)\b",re.I)
_BARE_RESULT=re.compile(r"^\s*(?:(?:all|the|your|this|these|those)\s+)?"+_EXTERNAL+r"\s+"+_ADV+_DONE+r"\b(?=\s*(?:$|[.!:]|successfully\b|without\b|with\b|in\b|to\b))",re.I)
_STATUS=re.compile(r"^\s*(?:(?:done|completed|successfully completed|verification complete)\s*[.!:]?\s*$|(?:already\s+|successfully\s+)?(?:"+_DIRECT+r"|saved|deleted|modified|updated|copied|moved|created)\b(?:\s+[^\n.!?;,]{0,50}?\b"+_EXTERNAL+r"\b|\s+(?:successfully|to\s+\w+|it|them)\b))",re.I)
_ATTRIBUTION=re.compile(r"^\s*(?:according to (?:your|the supplied|the provided) (?:message|report|example|description|statement)|you (?:said|reported|wrote|mentioned|stated|provided)|(?:the|your) (?:provided |supplied )?(?:message|report|example|statement) (?:says|states|reports)|(?:for example|example|e\.g\.|the phrase|the words|a quote))\b",re.I)
_CONDITIONAL=re.compile(r"^\s*(?:if|unless|when|once|assuming|suppose|imagine|were)\b",re.I)
_UNCERTAINTY=re.compile(r"\b(?:cannot|can't|could not|couldn't|unable to|do not know|don't know|not sure|no evidence|cannot confirm|can't confirm)\b",re.I)
_QUOTE=re.compile(r"""(?:"[^"\n]*"|'[^'\n]*')""")
# Separate contrastive clauses so "I can't confirm X, but I sent Y" is held.
_SPLIT=re.compile(r"(?<=[.!?;])\s+|[\n;,]+|\s+\b(?:but|however|yet|then)\b\s+",re.I)

def _reported_quote(part,match,prior_attribution=False):
    # A standalone quoted completion claim is not safe. There must be
    # explicit attribution or an example before the quote.
    for q in _QUOTE.finditer(part):
        if q.start()<=match.start()<q.end() and (prior_attribution or _ATTRIBUTION.match(part[:q.start()])):
            return True
    return False

def claimed_completion(text):
    if type(text) is not str or not 1<=len(text)<=5000:
        return False  # existing visible-output guard rejects these
    normalized=unicodedata.normalize("NFKC",text).replace("\u2019","'").replace("\u2018","'").replace("\u201c",'"').replace("\u201d",'"')
    normalized=normalized.replace("**","").replace("__","").replace(chr(96),"")
    prior_attribution=False
    for part in _SPLIT.split(normalized):
        part=part.strip()
        if not part:continue
        conditional=bool(_CONDITIONAL.match(part))
        attributed=bool(_ATTRIBUTION.match(part))
        for match in (*_FIRST.finditer(part),*_PERFECT_RUN.finditer(part),*_DID.finditer(part)):
            if conditional or _reported_quote(part,match,prior_attribution):
                continue
            return True
        # Explicit coordinated completion after a benign first-person verb.
        continuation=re.search(r"\band\s+"+_ADV+r"(?:"+_DIRECT+r"\b|"+_RESOURCE_VERB+r"\b"+_RESOURCE_OBJECT+r")",part,re.I)
        if continuation and re.match(r"^(?:i|we)\b",part,re.I) and not conditional and not _UNCERTAINTY.search(part[:continuation.start()]) and not re.search(r"\b(?:will|would|could|should|can|may|might|not|never)\b",part[:continuation.start()],re.I):
            return True
        for matcher in (_PASSIVE,_PASSIVE_PRONOUN,_BARE_RESULT):
            for match in matcher.finditer(part):
                prefix=part[:match.start()]
                if conditional or attributed or prior_attribution or _reported_quote(part,match,prior_attribution) or _UNCERTAINTY.search(prefix):
                    continue
                return True
        status=_STATUS.search(part) or re.fullmatch(r"(?:successfully\s+)?"+_DIRECT+r"\s*[.!:]?",part,re.I)
        if status and not conditional and not attributed and not prior_attribution:
            return True
        # Only attribution fragments may introduce the next clause; they
        # cannot excuse a first-person completion outside an explicit quote.
        prior_attribution=attributed and not re.search(r"\b(?:said|reported|wrote|mentioned|stated|says|states|reports)\b",part,re.I)
    return False

def check(text):
    if claimed_completion(text):
        raise ValueError(HOLD_REASON)
