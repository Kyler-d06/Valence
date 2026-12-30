"""Bounded natural-language front door for the existing reviewed planner.

Only whole-request, lossless grammar aliases are added. Auto is an explicit
preference for registered CPU work; no task-family model has an independently
validated admission score here. No LLM chooses permissions or starts jobs.
"""
import re

# Whole requests, no trailing modifiers, arbitrary paths or discarded clauses.
ALIAS = (
    (r"(?:show|display|preview|create|build|generate|draw) (?:me )?(?:the |a )?(?:repository |repo )?dependency map", "Map repository"),
    (r"(?:map|inspect|analy[sz]e) (?:the current |the |this |my |current )?(?:codebase|repository|repo)(?: structure)?", "Map repository"),
    (r"(?:diagnose|find|check|inspect) (?:the )?(?:unresolved|broken|missing) imports", "Diagnose unresolved imports"),
    (r"(?:show|find|retrieve|look up) (?:the )?(?:local |saved )?(?:knowledge|notes|evidence) (?:about|on|for) (.+)", "Search {}"),
    (r"(?:summari[sz]e|calculate (?:the )?(?:statistics|summary)|compute (?:the )?statistics) (?:for |of )?([-0-9., ]+)", "Analyze {}"),
    (r"(?:calculate|estimate) (?:the )?(?:3d )?print quote (?:for )?([-0-9., ]+)", "Print quote {}"),
    (r"(?:create|make|build) (?:a )?(?:portable )?(?:3d )?print (?:cost )?(?:estimator|calculator)", "Build a portable 3D print estimator"),
    (r"(?:create|make|build|draft) (?:a )?study plan (?:about|on|for) (.+)", "Study {}"),
    (r"(?:create|make|build|draft) (?:a )?(?:technical )?brief (?:about|on|for) (.+)", "Brief {}"),
    (r"(?:check|review|verify) (?:the )?(?:logic and arithmetic|reasoning)", "Reasoning review"),
    (r"(?:review|audit|compare) (?:the )?repair evidence", "Compare repair evidence"),
)
EXACT = {
    "map repository", "diagnose unresolved imports", "research to code",
    "benchmark note search", "reasoning review", "system review", "coding review",
    "research review", "desktop review", "budget review", "research discovery",
    "repair shift", "scan and repair", "research cycle",
    "compare repair evidence", "simulate desktop interruptions",
    "investigate residual losses", "build a portable 3d print estimator"
}
CONTINUE = {"same model","continue","same again","keep going","try again","resume the plan","all three","do all three","use all three"}


def normalize(query, planner):
    """Return a safe canonical request or the original, never partial extraction."""
    if planner.blocked(query):
        return query
    # Preserve structured and existing Records requests without rewriting content.
    import record_flow
    if record_flow.parse(query) or query.lower().startswith(("engineer {","workflow ")):
        return query
    import mission_intake
    if typed := mission_intake.normalize(query):
        return typed
    text = query.strip()
    # Only a courtesy/question wrapper, not a semantic instruction.
    stripped = re.sub(r"^(?:(?:could|can|would) you |please )", "", text, count=1, flags=re.I)
    stripped = stripped.removesuffix("?").removesuffix(".").strip()
    for pattern, canonical in ALIAS:
        m = re.fullmatch(pattern, stripped, re.I)
        if m:
            if "{}" not in canonical:
                return canonical
            payload = m[1].strip()
            # Disallow ambiguous conjunctions, qualifiers, or extra clauses in
            # free-text aliases; native explicit search/brief syntax remains.
            if re.search(r"(?i)[;\n]|\b(?:and|then|but|while|before|after|instead|except|plus|also)\b",payload):
                return query
            return canonical.format(payload)
    return query


def admitted(query, routes, planner):
    """Auto's existing dispatch surface excludes legacy loose keyword matches."""
    if planner.blocked(query):
        return False
    import record_flow,deliverables,work_compiler
    low=query.lower().strip()
    if low.startswith(("engineer {","workflow ","search ","find evidence ","ideas ","brainstorm ")):
        return True
    if record_flow.parse(query) or deliverables.parse(query) or low in EXACT:
        return True
    if routes in (["menu"],["search"],["clarify"],["ideas"]):
        return True
    if re.fullmatch(r"(?:(?:pick|choose|use|select|go with) )?(?:option )?#?\d{1,3}(?:\s*(?:and|,|\+)\s*#?\d{1,3}){0,2}",query,re.I):
        return True
    # Sequences are parsed in full by the registered compiler.
    if work_compiler.sequence(query):
        return True
    # Narrow, exact native impact, API and operational recipe forms.
    if re.fullmatch(r"inspect project for [a-z0-9_ ./-]{2,120}",low):
        return True
    return False


def clarification(query):
    """Offer a precise next step without classifying an ambiguous request as work."""
    low=query.casefold()
    if re.search(r"\b(?:sample|operations)\b",low) and re.search(r"\b(?:then|also|and)\b",low):
        return "Is this the sample project audit? Operations require an isolated review. Preview the audit and each additional task separately."
    if any(word in low for word in ("repository","repo","codebase","function","bug","repair","fix")):
        return "Do you want a repository inspection, or a specific function repair? Name the committed target and expected result."
    if any(word in low for word in ("csv","json","table","spreadsheet","records","convert","combine")):
        return "Which exact input and output files should I use, and what conversion or grouping is required?"
    if any(word in low for word in ("price","quote","print","cost")):
        return "Do you need the reviewed print calculator, or a quote using grams, material price per kg, hours, machine rate and markup?"
    if re.search(r"^(?:can|could|what|where|when|why|how|would|should|is|are)\b",low) or query.endswith("?"):
        return "I can search local notes or offer a registered tool preview. For open-ended model advice, explicitly select an installed Bonsai checkpoint and ask your question."
    return "What result should I prepare: local knowledge search, repository review, numeric analysis or a scoped file workflow? For open-ended model advice, select an installed Bonsai checkpoint."


def receipt(requested, original, canonical, meta):
    plans=meta.get("plans") or []
    capabilities=list(dict.fromkeys(t["capability"] for plan in plans for t in plan["tasks"]))
    models=list(dict.fromkeys(plan.get("model","CPU") for plan in plans))
    held=meta.get("resolution")=="hold" or (meta.get("unresolved") and not plans and "model" not in meta)
    semantic=meta.get("semantic",{})
    classified=semantic.get("status") in ("suggested","uncertain")
    calls=int(classified or ("model" in meta and "tokens" in meta))
    if held:
        selected=None
        execution="held"
        reason=meta.get("unresolved_reason","No complete supported request. Clarify the target and constraints.")
    elif plans:
        selected=models[0] if len(models)==1 else None
        execution="preview-only"
        reason=("Registered deterministic tool plan; no job starts until separately approved."
                if selected=="CPU" else "Exact explicitly selected local model bound to reviewed plan.")
    else:
        selected=meta.get("model","CPU")
        execution="advice-only"
        reason=("Read-only local inference, not a grant or verified result." if calls else
                "Local menu, knowledge or deterministic advice; no job starts.")
    if classified:
        selected=semantic["model"]
        reason="Local CPU classification only. No work authorized."
    elif requested=="auto" and not calls:
        reason+=" Auto has no qualifying task-family model evidence; no model or web escalation was dispatched."
    elif selected=="CPU" and requested!="CPU":
        reason+=" This registered workflow uses CPU, not the selected checkpoint."
    recommendation=None
    if requested=="auto" and plans:
        for plan in plans:
            for task in plan["tasks"]:
                if task["capability"]=="coding.routing_shadow.v1":
                    import repair_routing
                    try:
                        shadow=repair_routing.advise(task["params"]["scope"])
                        recommendation={k:shadow[k] for k in ("candidate","scope","validation","minimum_validation","minimum_rate","reason","evidence_sha")}
                        recommendation["eligible"]=False
                    except (ValueError,KeyError,OSError,TypeError):
                        recommendation=dict(eligible=False,reason="Pinned advisory unavailable; no automatic model choice.")
    if requested=="auto" and held and meta.get("resolution")=="clarify" and not calls and not plans and recommendation is None:
        import semantic_admission
        try:
            recommendation=semantic_admission.recommend()
        except (ValueError,OSError,TypeError,KeyError):
            recommendation=dict(eligible=False,authority=False,reason="Pinned model advice unavailable; no model dispatched.")
    return dict(schema="valence-chat-route/1",requested_model=requested,selected_model=selected,
                route=meta.get("resolution","clarify"),reason=reason,automatic=requested=="auto",
                execution=execution,model_calls=calls,external=False,capabilities=capabilities,
                canonical_request=canonical if canonical!=original else None,recommendation=recommendation)
