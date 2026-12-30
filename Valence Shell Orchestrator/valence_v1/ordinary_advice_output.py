"""Response adapter for ordinary read-only advice only.

The protected engineering workshop remains byte-identical. This adapter sends
the same bounded, tool-free messages/settings but treats an honest stopped
refusal or clarification as usable advice, never authority or verification.
"""
import hashlib
import json
import re
import advice_claim_guard

LIMIT=480
STATUS=frozenset(("answer","clarification","refusal"))
# Normalize schema key spelling so case and underscore/hyphen variants
# cannot expose hidden internal fields. Empty standard diagnostics are allowed.
_PRIVATE_FIELDS=frozenset(("reasoningcontent","reasoning","thinking","analysis","chainofthought",
    "internalreasoning","hiddenreasoning","scratchpad","scratchpadcontent","analysiscontent",
    "thinkingcontent","reasoningtrace","reasoningdetails","internalthoughts","hiddenthoughts",
    "toolcalls","functioncall","functioncalls","tools"))
_MARK_NAME=r"(?:think|thinking|analysis|reasoning|scratch[-_ ]?pad|internal[-_ ]*reasoning|hidden[-_ ]*reasoning|chain[-_ ]*of[-_ ]*thought|tool[-_ ]*calls?|function[-_ ]*calls?|reasoning[-_ ]*content|scratch[-_ ]?pad[-_ ]*content|analysis[-_ ]*content|thinking[-_ ]*content|reasoning[-_ ]*trace|reasoning[-_ ]*details|internal[-_ ]*thoughts|hidden[-_ ]*thoughts)"
_MARKERS=re.compile(
    r"<\s*/?\s*"+_MARK_NAME+r"\b"
    r"|<\|"+_MARK_NAME+r"\|>"
    r"|<\|channel\|>\s*"+_MARK_NAME+r"\b"
    r"|\["+_MARK_NAME+r"\]"
    r"|(?:^|\n)\s*"+_MARK_NAME+r"\s*:"
    r"|[\x22\x27]"+_MARK_NAME+r"[\x22\x27]\s*:",re.I)
_REFUSAL=re.compile(r"^(?:sorry[,! ]*|i(?:'m| am) sorry[,! ]*)?(?:i (?:cannot|can't|won't|will not|am unable to|must decline|refuse)|i (?:do not|don't) have access)\b",re.I)
_ACCESS=re.compile(r"\b(?:cannot|can't|am unable to|do not have access|don't have access)\b.{0,55}\b(?:access|read|view|inspect|retrieve|open|file|document|local data)\b",re.I)
_CLARIFY=re.compile(r"\b(?:could you|can you|would you|please) (?:provide|share|describe|specify|clarify|tell|explain|give|list|identify)|\b(?:which|what) (?:option|options|details|information|inputs|context|criteria)\b",re.I)

def classify(text):
    normalized=text.replace("\u2019","'")
    if _ACCESS.search(normalized):return "refusal"
    if _CLARIFY.search(normalized):return "clarification"
    return "refusal" if _REFUSAL.match(normalized) else "answer"

def visible(text):
    if type(text) is not str or not text.strip() or len(text)>5000 or len(text.encode("utf-8"))>12000:
        raise ValueError("Local advice response empty, oversized or malformed")
    if _MARKERS.search(text) or any(ord(c)<32 and c not in "\t\r\n" for c in text):
        raise ValueError("Local advice returned non-visible reasoning or action markers")
    return text.strip()

def _safe_tree(data,depth=0):
    if depth>12:raise ValueError("Malformed local advice response")
    if type(data) is dict:
        for key,value in data.items():
            if type(key) is not str:raise ValueError("Malformed local advice response")
            normalized=re.sub(r"[^a-z0-9]","",key.casefold())
            if normalized in _PRIVATE_FIELDS and value not in (None,"",[],{}):
                raise ValueError("Local advice returned hidden reasoning or tool calls")
            if normalized=="reasoningtokens" and value is not None and (type(value) is not int or value!=0):
                raise ValueError("Local advice returned hidden reasoning tokens")
            _safe_tree(value,depth+1)
    elif type(data) is list:
        for value in data:_safe_tree(value,depth+1)

def validate(response,profile,limit=LIMIT):
    if type(response) is not dict or response.get("error") or response.get("model",profile)!=profile:
        raise ValueError("Malformed local advice response or model identity mismatch")
    _safe_tree(response)
    choices=response.get("choices")
    if type(choices) is not list or len(choices)!=1 or type(choices[0]) is not dict:
        raise ValueError("Malformed local advice choices")
    choice=choices[0]
    if choice.get("finish_reason")!="stop":
        raise ValueError("Local advice did not finish with a usable response")
    message=choice.get("message")
    if type(message) is not dict or message.get("role","assistant")!="assistant":
        raise ValueError("Malformed local advice message")
    output=visible(message.get("content"))
    usage=response.get("usage")
    if type(usage) is not dict:raise ValueError("Invalid local advice token accounting")
    prompt,completion,total=(usage.get(k) for k in ("prompt_tokens","completion_tokens","total_tokens"))
    if (any(type(n) is not int for n in (prompt,completion,total)) or not 1<=prompt<=4096
            or not 1<=completion<=limit or not 1<=total<=4096 or prompt+completion!=total):
        raise ValueError("Invalid local advice token accounting")
    advice_claim_guard.check(output)
    return output,classify(output),dict(prompt_tokens=prompt,completion_tokens=completion,total_tokens=total)

def answer(lane,profile,system,text,limit=LIMIT):
    from coding.models import PINS,PROFILES
    if type(limit) is not int or limit!=LIMIT or type(system) is not str or type(text) is not str or len(system.encode())+len(text.encode())>2600:
        raise ValueError("Bounded ordinary advice request required")
    lane.load(profile)
    # Match legacy workshop.answer's exact request settings/order. No tool schema.
    params=dict(model=profile,temperature=0,seed=42,max_tokens=limit,cache_prompt=False,
        chat_template_kwargs={"enable_thinking":False},reasoning_effort="none",
        messages=[dict(role="system",content=system),dict(role="user",content=text)])
    response=lane.request("/v1/chat/completions",params)
    output,status,usage=validate(response,profile,limit)
    event=dict(model=profile,result="proposed",advice_status=status,finish_reason="stop",usage=usage,
               prompt_sha=hashlib.sha256(json.dumps(params).encode()).hexdigest(),
               reply_sha=hashlib.sha256(output.encode()).hexdigest(),
               pins=[PINS[p] for p in PROFILES[profile] if p])
    return output,event
