"""Read-only discourse selectors. No storage, discovery, model, paths or side effects.

The caller supplies the existing thread/workspace-scoped frame. This returns only
an index into that frame; conversation.respond reopens and verifies the source pin.
"""
import re


_ORD = {"first":0,"1st":0,"second":1,"2nd":1,"third":2,"3rd":2,"fourth":3,"4th":3}
_KIND = r"(project|repo(?:sitory)?|folder|directory|archive|zip|one)"
_ID = r"""(?:"[\w .-]{1,75}"|'[\w .-]{1,75}'|[\w][\w.-]{0,74})"""
_NAMED = rf"(?:(?:the )?(project|repo(?:sitory)?|folder|directory|archive|zip) (?:called |named )?)?({_ID})"
_REQUEST = r"(?:describe|summari[sz]e|explain|remind me about|tell me about|(?:go )?back to|switch back to|return to|revisit)"
_REL = r"(first|1st|second|2nd|third|3rd|fourth|4th|former|latter|previous|other|earlier|current)"
_SELECTOR = rf"(?:the |our )?{_REL} {_KIND}(?: (?:we (?:looked at|discussed|reviewed)|from earlier))?"
_NOSEL = ("ambiguous",None)
_CONTRAST = re.compile(rf"(?:no[, ]+)?(?:i meant|i mean|switch (?:back )?to) {_NAMED},? (?:not|rather than|instead of) {_NAMED}", re.I)


def contrast_subjects(cleaned):
    """Covered grammar has exactly two names and no action language."""
    if len(cleaned)>180:return None
    match=_CONTRAST.fullmatch(cleaned)
    return (match[2],match[4]) if match else None



def _key(s):
    return s.strip("\"' ").casefold()


def _unique(rows,name):
    hits=[i for i,x in enumerate(rows) if _key(name) in {_key(x['name']),_key(x['query'])}]
    return hits[0] if len(hits)==1 else None


def source_medium(row):
    # The native verifier may attach the actual source type. Legacy rows
    # can only attest a type when the original discovery filtered by it.
    if type(row.get("archive")) is bool:
        return "zip" if row["archive"] else "folder"
    return row.get("medium") or ""


def resolve(cleaned,frame):
    """None = not this grammar. ambiguous = recognized reference, no unique binding."""
    if len(cleaned)>180:return None
    t=cleaned.casefold()
    m=(re.fullmatch(rf"{_REQUEST} {_SELECTOR}",t) or
       re.fullmatch(rf"what (?:did|does) {_SELECTOR} do(?: again)?",t) or
       re.fullmatch(rf"what (?:is|was) {_SELECTOR} (?:for|about)(?: again)?",t) or
       re.fullmatch(rf"(?:no[, ]+)?(?:i meant|i mean) {_SELECTOR}",t))
    # A contrast correction is valid only if the rejected subject is the
    # current subject. Neither a guessed name nor stale rejected focus qualifies.
    corr=_CONTRAST.fullmatch(t)
    named=(re.fullmatch(rf"(?:(?:go )?back to|switch back to|return to|revisit|remind me about) {_NAMED}(?: from earlier)?",t) or
           re.fullmatch(rf"(?:what (?:did|does) {_NAMED} do again)",t))
    if not(m or corr or named):return None
    active=frame.get('project')
    rows=frame.get('project_history',[])
    if not active or not isinstance(rows,list) or not 0<len(rows)<=4:return _NOSEL
    if not all(isinstance(row,dict) and all(isinstance(row.get(k),str) and row[k] for k in ('name','query','pin')) for row in rows):
        return _NOSEL
    current=[i for i,r in enumerate(rows) if all(r[k]==active.get(k) for k in ('query','name','pin'))]
    if len(current)!=1:return _NOSEL
    cur=current[0]
    media={'archive':'zip','zip':'zip','folder':'folder','directory':'folder'}
    if m:
        expected=media.get(m[2])
        sel=m[1]
        if sel in _ORD:idx=_ORD[sel]
        elif sel=='current':idx=cur
        elif len(rows)!=2:return _NOSEL
        elif sel=='former':idx=0
        elif sel=='latter':idx=1
        else:idx=1-cur
    else:
        if corr and (_unique(rows,corr[4])!=cur or
                     (media.get(corr[3]) and media[corr[3]]!=source_medium(rows[cur]))):
            return _NOSEL
        selector=corr or named
        idx=_unique(rows,selector[2])
        expected=media.get(selector[1])
        if corr and idx==cur:return _NOSEL
    if idx is None or idx>=len(rows):return _NOSEL
    if expected and source_medium(rows[idx])!=expected:return _NOSEL
    return ("describe",None) if idx==cur else ("resume",idx)
