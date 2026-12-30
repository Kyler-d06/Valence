"""Whole-request numeric analysis intake, retaining the requested metrics."""
import re

NUM=r"[-+]?\d{1,9}(?:\.\d{1,6})?"
METRICS={"mean":"mean","average":"mean","median":"median","min":"minimum","minimum":"minimum",
         "max":"maximum","maximum":"maximum","total":"total","sum":"total","count":"count","range":"range"}
ALL=("count","minimum","maximum","total","mean","median")
INSTRUCTIONS=set("calculate compute find show give work out determine tell what is are were would be can could you please help me the a of for from these those following this supplied numbers number values data dataset list series set in descriptive statistics stats summary summarize summarise analyze analyse and".split())

def parse(raw):
    if type(raw) is not str or not 1<=len(raw)<=800 or not raw.isascii():return None
    text=raw.strip().rstrip("?!").strip().casefold().replace("what's","what is")
    # Start of the finite numeric list; no hidden input or external file.
    first=re.search(r"(?<![\w.])"+NUM,text)
    if not first:return None
    head=text[:first.start()].strip(" :,")
    tail=text[first.start():].strip()
    if tail.endswith("."):tail=tail[:-1]
    words=re.findall(r"[a-z]+",head)
    if re.search(r"[^a-z\s',:-]",head) or not words:return None
    if not set(words)<=INSTRUCTIONS|set(METRICS):return None
    # Require a real numeric-analysis intention rather than incidental numbers.
    selected=list(dict.fromkeys(METRICS[w] for w in words if w in METRICS))
    full=bool(set(words)&{"statistics","stats","summary","summarize","summarise","analyze","analyse"})
    if not selected and not full:return None
    if not set(words)&{"calculate","compute","find","show","give","determine","what","work","tell","summarize","summarise","analyze","analyse"}:return None
    # Explicit conjunction may connect only the final two numeric tokens.
    tail=re.sub(r",?\s+and\s+("+NUM+r")$",r",\1",tail)
    if not re.fullmatch(NUM+r"(?:\s*,\s*"+NUM+r"|\s+"+NUM+r"){0,127}",tail):return None
    values=re.findall(NUM,tail)
    return dict(canonical="Analyze "+", ".join(v.removeprefix("+") for v in values),
                requested=list(ALL) if full else selected,
                count=len(values))

def preview_note(spec):
    requested=", ".join(spec["requested"])
    note=f"Requested: {requested}. The reviewed analysis computes count, minimum, maximum, total, mean and median for the exact {spec['count']} supplied values."
    if "range" in spec["requested"]:
        note+=" Range is derived from the verified maximum minus minimum; ask for it after the reviewed job completes."
    return note
