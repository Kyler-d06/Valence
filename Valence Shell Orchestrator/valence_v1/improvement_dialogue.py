"""Bounded, grounded advice about improving Valence itself.

No model, command, task creation, arbitrary lookup or provider is invoked.
Recommendations are hypotheses grounded in the registered tool inventory and
recent scoped routing outcomes, never claims of measured improvement.
"""
import json
import re
import time
from goal_engine import digest
import boundary

# Closed whole-request vocabulary for a system improvement goal, not a
# collection of benchmark sentences. Unknown scope or extra actions stay native.
_WORDS=set("""what which how where why should could can would do does did is are we i you my our your this the it system
valence harness agentic agent platform local ai assistant build architecture capabilities capability improve improvement
improvements enhance strengthen optimize optimise better faster reliable useful further more next prioritize priority
big best highest impact steps step ideas idea recommendations recommend suggest suggestions make create develop add focus
on for to of in with from its be become now need want change changes performance reliability practical real world hardware
devices device projects project physical useful actually most help advance direction development worth doing work working
some a an me us give list propose tell show about first second third fourth fifth one option options explain detail details
elaborate please plan out test testing measure measured reduce memory ram limits limitations that involve else other""".split())
_IMPROVE={"improve","improvement","improvements","enhance","strengthen","optimize","optimise","better","faster","reliable","prioritize",
          "priority","steps","step","ideas","idea","recommendations","recommend","suggest","suggestions","develop","add","advance",
          "direction","development","make","create","build","hardware","devices"}
_SUBJECT={"valence","harness","assistant","agent","agentic","platform","system","architecture","capabilities","capability"}
_ASK={"what","which","how","where","why","give","list","propose","tell","show","plan","ideas","recommend","suggest"}

def intent(raw,frame):
    if type(raw) is not str or not 1<=len(raw)<=240:return None
    text=raw.strip().rstrip("?.!").casefold()
    if not text.isascii() or re.search(r"[^a-z\s?'.,-]",text) or re.search(r"[.!?][ ]+|\b(?:and|or|then|without|unless|except)\b",text):return None
    words=set(re.findall(r"[a-z]+",text))
    if not words<=_WORDS:return None
    focused=frame.get("system_improvement")
    if focused in ("improve","ideas","hardware"):
        if re.fullmatch(r"(?:which (?:one|option|idea) (?:is|would be) best|what (?:should|would) (?:we|i) prioritize|what first|which first)",text):
            return "first"
        if re.fullmatch(r"(?:give me )?(?:more (?:ideas|options|recommendations)|what else|what other ideas)",text):
            return focused
        if re.fullmatch(r"(?:what would (?:that|it) involve|tell me more|(?:explain|tell me more about) (?:the )?(?:first|second|third|fourth|fifth) (?:idea|option))",text):
            return "detail"
    goal=bool(words&_ASK or (words&{"want","need"} and words&{"i","we"}) or text.startswith(("improve ","make ")))
    if not(words&_IMPROVE and goal):return None
    anchor=frame.get("paused",frame)
    explicit=bool(words&{"valence","harness","assistant","agentic"})
    if anchor.get("project") and not explicit:return None
    has_subject=bool(words&_SUBJECT or "you" in words)
    simple_idea=bool(words&{"ideas","idea"} and words&{"make","build","create","develop","recommend","suggest"})
    if not (has_subject or simple_idea or focused):return None
    if words&{"hardware","devices","device","physical"}:return "hardware"
    return "ideas" if simple_idea or words&{"ideas","recommendations","suggestions"} else "improve"

def dependent(raw,frame):
    """A vague approval of an advisory answer never authorizes a new task."""
    if not frame.get("system_improvement"):return False
    return bool(re.fullmatch(r"(?:yes|sure|ok(?:ay)?|agreed|go ahead|do it|do that|try it|start it|run it|continue|"
                             r"proceed|use the (?:first|second|third|other) (?:one|option|idea))",
                             raw.strip().rstrip("?.!").casefold()))

def observations(db,s,space):
    scope=digest([space,boundary.spaces(s.root)[space]])
    rows=db.execute("""select meta from dialog where role='assistant'
        and coalesce(json_extract(meta,'$.thread'),'main')=?
        and json_extract(meta,'$.workspace_id')=? and json_extract(meta,'$.space')=?
        order by rowid desc limit 40""",(s.thread,scope,space)).fetchall()
    result=dict(turns=len(rows),resource_holds=0,clarifications=0,verified_turns=0)
    for raw, in rows:
        m=json.loads(raw)
        route=m.get("routing",{})
        if m.get("resolution")=="hold" and str(route.get("reason","")).startswith("resource_wait:"):
            result["resource_holds"]+=1
        if m.get("resolution")=="clarify":result["clarifications"]+=1
        if m.get("verified") is True:result["verified_turns"]+=1
    return result

def advise(s,db,space,raw,frame):
    kind=intent(raw,frame)
    if not kind and not dependent(raw,frame):return None
    held=not kind
    previous=frame.get("system_improvement")
    topic=previous if kind in ("first","detail") else kind or previous
    actions=set(s.actions)
    counts=observations(db,s,space)
    cards=[
      ("Conversation reliability","Keep deterministic read-only answers and context binding available under RAM pressure. Replay unfamiliar multi-turn requests, including ambiguity and correction, against exact expected outcomes.",[]),
      ("Measure useful work","Run the same held-out tasks before and after an improvement; compare verified pass rate, elapsed time and resource holds. Count failures and timeouts too.",["experimenter.tally.v1","research.audit.v1"]),
      ("Useful local workflows","Build a review-only workflow for approved manuals, structured records or repository maintenance. Require local citations, explicit inputs and independent output checks.",["knowledge.search","git.records.v1","coding.map.v1"]),
      ("Resilient desktop procedures","Teach a repeatable owned synthetic workflow, test the unfamiliar variations and interruption recovery, and retain only verified lessons.",["desktop.evidence","desktop.interruption.v1"]),
    ]
    hardware=[
      ("Offline manual station","Prototype a small local-only manual and SOP search station with citations, version checks and a backup power test. Use synthetic manuals first.",["knowledge.search"]),
      ("Benign sensor dashboard","Use an owned temperature or humidity sensor with a synthetic CSV stream; define a calibrated threshold, missing-reading alert and independently checked summary.",["analysis.measure.v1"]),
      ("Print job planning station","Prepare an offline print cost and material estimate workflow using supplied material usage and machine rates; never start equipment automatically.",[]),
    ]
    if topic=="hardware":cards=hardware
    elif topic=="ideas":cards=[cards[2],cards[3],cards[0],cards[1]]+hardware[:1]
    cards=[(title,desc,[n for n in caps if n in actions]) for title,desc,caps in cards]
    if counts["resource_holds"] and topic=="improve":
        intro=f"In the last {counts['turns']} scoped assistant turns, {counts['resource_holds']} were held for model resources. My first priority is useful CPU advice and checked local tools while large models are unavailable; do not lower the safety floor."
    else:
        intro="My suggested next improvements for Valence (proposals, not completed work):"
    if topic=="hardware":
        intro="Here are benign physical-world prototypes for Valence. Hardware integration is proposed, not currently verified."
    selected=frame.get("advice_option",0) if previous else 0
    if type(selected) is not int or not 0<=selected<len(cards):selected=0
    if kind=="first":selected=0;cards=cards[:1]
    if kind=="detail":
        choices={"first":0,"second":1,"third":2,"fourth":3,"fifth":4}
        idx=next((v for k,v in choices.items() if k in re.findall(r"[a-z]+",raw.casefold())),selected)
        if idx>=len(cards):
            held=True;cards=[]
        else:selected=idx;cards=[cards[idx]]
    evidence=[dict(source="Scoped conversation outcomes",**counts),
              dict(source="Registered local capabilities",tools=sorted({n for _,_,caps in cards for n in caps}),
                   status="registered, not tested by this response")]
    if held:
        body="That was advice, not an approved plan. Name one explicit registered task and its success criteria for a separate review. No work started."
    else:
        body=intro+"\n"+"\n".join(f"{i+1}. {title}: {desc}" for i,(title,desc,_) in enumerate(cards))
        body+="\nTell me which direction you want to explore. No work started, no model or external service used."
    return body,dict(resolution="clarify" if held else "proposal",unresolved=held,
                    evidence=evidence,frame=dict(system_improvement=topic,advice_option=selected,since=frame.get("since",time.time()) if previous else time.time()),
                    message=digest(raw),confidence="high",explanation="Local registration and scoped routing receipts support advice only; no job started.")
