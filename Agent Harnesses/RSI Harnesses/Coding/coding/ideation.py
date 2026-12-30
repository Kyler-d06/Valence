"""Local conversational ideation/planning harness. No tools or model-granted authority."""
import json,re,hashlib
from contextlib import closing
from pathlib import Path
from . import models,workshop

HERE=Path(__file__).resolve().parents[1]
MODEL=models.MODELS/"Ternary-Bonsai-2-4B-PTQ1_0.gguf"
PIN="56711263ec9a9ffeaa74a3a0e58dece8127cf9268404746c721113ca76994d60"
MODES={"Ask":"Answer the question in plain English.","Ideas":"Suggest two or three distinct practical ideas. Explain the value and main trade-off.",
       "Plan":"Draft a short build plan, deliverables and measurable acceptance tests. Do not claim the work has been performed."}
FACTS="Public Valence source distribution; model runtime and historical evidence are not admitted."

def prompt(mode,question,history):
    if mode not in MODES or type(question)!=str or not 1<=len(question.strip())<=1000:
        raise ValueError("Choose a mode and enter a question of up to 1,000 characters")
    instruction=("You are the Software Factory's local planning specialist. "+MODES[mode]+
                 " No tools are provided. Do not say you browsed, tested, built or executed anything. "
                 "Separate suggestions from verified capabilities. Be concise, understandable to a non-programmer. Do not output internal reasoning.")
    current="Known project facts: "+FACTS+"\nUser: "+question.strip()
    # Only recent explicit conversation, never private model reasoning or arbitrary repo files.
    lines=[]
    for item in reversed(history[-6:]):
        role=item.get("role")
        if role not in ("user","assistant"):continue
        part=role+": "+str(item.get("text",""))[:350]
        test="\n".join([part,*lines])+"\n"+current
        if len((instruction+test).encode("utf8"))>2450:break
        lines.insert(0,part)
    text="\n".join(lines+[current])
    if len((instruction+text).encode("utf8"))>2600:raise ValueError("Please shorten the question")
    return instruction,text

def verified_reply(mode,question):
    q=question.casefold()
    if mode!="Ask" or not (re.search(r"what (can|does) (software factory|the factory|it|you) (actually )?do",q) or re.search(r"(what|which).*(is|are) (currently )?(proven|verified)",q)):
        return None
    receipt=HERE/"creations/Software Factory Verified Review/Receipt.json"
    try:
        d=json.loads(receipt.read_bytes())
        if d["state"]!="verified_review_only" or d["promoted"]:raise ValueError()
        repo=receipt.parent/"Review App"
        if any(hashlib.sha256((repo/p).read_bytes()).hexdigest()!=h for p,h in d["artifact_hashes"].items()):raise ValueError()
        facts=f"Verified review pilot: three new operations across two new Python modules, five changed files. {sum(x['passed'] for x in d['holdout'])}/{len(d['holdout'])} independent operation checks and {sum(x['passed'] for x in d['http'])}/{len(d['http'])} HTTP checks passed."
    except (OSError,ValueError,KeyError,TypeError):facts="The saved review proof is unavailable or changed; no current verification claim."
    text=facts+"\n\nYou can ask questions, brainstorm ideas, and prepare build plans here. Coding can build small local apps through the existing Valence queue. Arbitrary repository changes and automatic deployment are not proven. Plans are suggestions until tested."
    return {"text":text,"usage":{"total_tokens":0},"model":"Verified project status","status":"proposed","mode":mode}

def respond(mode,question,history):
    instruction,text=prompt(mode,question,history)
    exact=verified_reply(mode,question)
    if exact is not None:return exact
    import record_tool_v2 as gate
    models.PINS[MODEL]=PIN;models.PROFILES["4b"]=(MODEL,None)
    with gate.resources.reserve(gate.ROOT,"worker","Software Factory ideation"),gate.resources.reserve(gate.ROOT,"gpu","Software Factory ideation"),closing(models.Lane()) as lane:
        gate.guard(True)
        if (gate.resources.readings(gate.ROOT).get("ram") or 0)<4096 or (models.free_vram() or 0)<3500:
            raise models.ResourceWait("Not enough free RAM/VRAM. Close other heavy apps or try later.")
        raw,event=workshop.answer(lane,"4b",instruction,text,limit=480)
    if not raw.strip():raise ValueError("The local model returned no reply")
    return {"text":raw.strip(),"usage":event["usage"],"model":"Bonsai 4B","status":event["result"],"mode":mode,"prompt_sha":event["prompt_sha"],"reply_sha":event["reply_sha"]}
