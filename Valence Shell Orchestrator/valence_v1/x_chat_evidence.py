"""Read-only workbench questions. Never search a global ledger for an implicit referent."""
import re
from fractions import Fraction

METRICS = {"mean":"Mean","average":"Mean","median":"Median","minimum":"Minimum","smallest":"Minimum",
           "lowest":"Minimum","min":"Minimum","maximum":"Maximum","largest":"Maximum","highest":"Maximum",
           "max":"Maximum","sum":"Total","total":"Total","count":"Count","range":"Range",
           "variance":"Variance","standard deviation":"Standard deviation"}

def metric_names(text):
    # Consume the entire question to avoid answering just half of a compound request.
    q=re.sub(r"^(?:what (?:are|were|is|was)|give me|tell me|show me|report|list|compare)\s+", "", text)
    q=re.sub(r"\s+(?:from|of|for|in) (?:those|the|that|this|our|my) (?:numbers|values|dataset|job|run|results?|analysis)$","",q)
    q=q.removesuffix(" again")
    names=[]
    for part in re.split(r"(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s+versus\s+)",q):
        term=re.sub(r"^(?:the|its|their) ","",part).removesuffix(" value")
        if term not in METRICS:return []
        if METRICS[term] not in names:names.append(METRICS[term])
    return names

def render_metrics(names, info):
    """Read one verified typed analysis receipt, never matching rows in arbitrary Markdown."""
    matches=[task['id'] for task in info['plan']['tasks']
             if task['capability']=='analysis.measure.v1' and task['params'].get('kind')=='analyze']
    rows=[r['result'].get('data') for r in info['attempts'] if r['step'] in matches and r['state']=='verified']
    values={}
    if len(matches)==len(rows)==1 and type(rows[0]) is list and len(rows[0])==6:
        raw=list(map(str,rows[0]))
        if all(re.fullmatch(r"[-+]?(?:[0-9]{1,120}(?:\.[0-9]{1,120})?(?:[eE][-+]?[0-9]{1,2})?|[0-9]{1,120}/[1-9][0-9]{0,119})",v) for v in raw):
            values=dict(zip(("Count","Minimum","Maximum","Total","Mean","Median"),raw))
    statements=[]
    for k in names:
        if k in values:statements.append(f"{k}: {values[k]}.")
        elif k=="Range" and "Maximum" in values and "Minimum" in values:
            value=Fraction(values["Maximum"])-Fraction(values["Minimum"])
            statements.append(f"Range: {value} (maximum minus minimum).")
        else:statements.append(f"{k} is not reported by this replay.")
    return " ".join(statements)+" Source: local replay for the current job. No new job started."

def status_question(text):
    return bool(re.fullmatch(r"(?:(?:show|give) me (?:an? |the )?)?(?:status update|progress update|update|progress|current status)"
          r"|(?:how (?:is|was) (?:my|the|our|this|that) (?:job|task|run|analysis) (?:doing|going)|where (?:are we|do we stand)(?: (?:on|with) (?:this|that|the job))?|"
          r"(?:is|was) (?:it|this|that|the (?:job|run|task)) (?:still )?(?:running|finished|done|complete|verified|queued)|"
          r"what (?:is|was) (?:the |its )?(?:current |job )?(?:status|progress))",text))

def owner(db,thread,scope,job):
    return bool(db.execute("""select 1 from dialog where role='assistant'
        and coalesce(json_extract(meta,'$.thread'),'main')=? and json_extract(meta,'$.workspace_id')=?
        and exists(select 1 from json_each(dialog.meta,'$.started_jobs') where value=?) limit 1""",
        (thread,scope,job)).fetchone())

def capability_subject(text):
    q=re.fullmatch(r"(?:what (?:can|could) (?:you|valence) do (?:for|with|about)|how (?:can|could) (?:you|valence) help (?:me |us )?(?:with|on) |"
                   r"(?:describe|explain|list|show me) (?:your |the )?)([a-z -]{1,65}?)(?: tools| capabilities| workflows)?",text)
    if q:
        return {"data analysis":"analysis.measure.v1","statistics":"analysis.measure.v1","analyzing numbers":"analysis.measure.v1",
                "python repositories":"coding.map.v1","dependency mapping":"coding.map.v1","repository mapping":"coding.map.v1",
                "file conversion":"git.records.v1","file conversions":"git.records.v1"}.get(q[1])
