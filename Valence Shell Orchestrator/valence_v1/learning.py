"""Demonstration gateway and review-only retrieval on the Valence evidence DAG."""
import json
from pathlib import Path
from contextlib import closing
import campaign
import capacity
import evidence_graph as graph
import table_steps as tools
import work_compiler
from goal_engine import digest, sha

GOALS = {"grid": "Rotate digit grid clockwise and complement digits",
         "events": "List enabled events by time with channel",
         "event_grid": "Render enabled events as a clockwise complemented grid",
         "preview": "Open preview in owned desktop fixture"}
ORIGINS = ("local-teacher", "independent-reviewer", "document", "video", "tutorial", "desktop-teacher", "Valence", "fixture")
LIMIT = "synthetic digits only"
UI = "owned preview fixture only"


def require(ok, reason="Invalid demonstration"):
    if not ok:
        raise ValueError(reason)


def condition(family):
    if family == "preview":
        return UI
    return "rectangular digits" if family == "grid" else "digit triples with binary flag and at least one enabled"


def validate_input(family, x):
    tools.table(x)
    if family in ("events", "event_grid"):
        require(len(x[0]) == 3 and all(r[2] in (0, 1) for r in x) and any(r[2] for r in x),
                "Correct event triples and supply at least one enabled row")
    else:
        require(family == "grid")


def demo(family, teacher, x, states, evidence, offset=0):
    return dict(schema="demo/1", teacher=teacher, goal=GOALS[family], input=x,
                actions=states, output=states[-1], preconditions=condition(family),
                permission="review-only", evidence=evidence, offset_ms=offset,
                limitations=UI if family == "preview" else LIMIT)


def gateway(d, grants):
    """grants maps exact sanitized envelope hashes to trusted origin, outside payload."""
    require(type(d) is dict and set(d) == set(demo("grid", "fixture", [], [[]], "")))
    origin = d["teacher"]
    require(origin in ORIGINS and grants.get(digest(d)) == origin, "Missing exact source grant")
    family = {v:k for k,v in GOALS.items()}.get(d["goal"])
    require(family and type(d["offset_ms"]) is int and 0 <= d["offset_ms"] <= 86400000)
    require(type(d["evidence"]) is str and len(d["evidence"]) == 64 and
            all(c in "abcdef0123456789" for c in d["evidence"]))
    states = d["actions"]
    require(type(states) is list and 1 <= len(states) <= 8)
    if family == "preview":
        require(origin == "desktop-teacher" and d["input"] == "preview" and states == ["Preview opened"])
    else:
        validate_input(family, d["input"])
        for state in states:
            tools.table(state)
    require(digest(d) == digest(demo(family, origin, d["input"], states, d["evidence"], d["offset_ms"])))
    return family


def infer(examples):
    """Identify operations from observed before/after pairs, never execute teacher text."""
    require(2 <= len(examples) <= 8 and len({digest(d["input"]) for d in examples}) == len(examples),
            "Supply distinct examples")
    depth = len(examples[0]["actions"])
    require(all(len(d["actions"]) == depth for d in examples))
    result = []
    for i in range(depth):
        matches = []
        for k in tools.OPS:
            try:
                if all(tools.apply(d["actions"][i-1] if i else d["input"], k) == d["actions"][i]
                       for d in examples):
                    matches.append(k)
            except ValueError:
                continue
        require(len(matches) == 1, f"Correct ambiguous or unsupported transition {i+1}")
        result.extend(matches)
    return result


def pins():
    import capability_goal
    paths = [Path(m.__file__) for m in (tools, campaign, work_compiler, capacity, graph,
             capability_goal, capability_goal.reg, capability_goal.e, campaign.f)]
    paths += [Path(__file__), Path(__file__).with_name("lesson_oracle.py")]
    return {str(p.resolve()):sha(p) for p in paths}


def fact(db, key):
    row = db.execute("select * from facts where id=?", (key,)).fetchone()
    require(row is not None, "Missing evidence")
    _, kind, family, raw, status, sources = row
    body = json.loads(raw)
    parents = sorted(r[0] for r in db.execute("select dst from edges where src=? and relation='depends'", (key,)))
    require(key == digest([kind, family, body, status, json.loads(sources), parents]), "Evidence changed")
    return kind, family, body, status, parents


def current(db, key, seen=None):
    if seen is None:
        seen = set()
        require(graph.current(db, key), "Stale lesson")
    require(key not in seen, "Circular evidence")
    kind, family, body, status, parents = fact(db, key)
    require(not db.execute("""select 1 from edges join facts on src=id where relation='depends'
                              and dst=? and kind='withdrawal'""", (key,)).fetchone(), "Quarantined")
    for parent in parents:
        current(db, parent, seen | {key})
    return kind, family, body


def withdraw(db, key, reason="rollback"):
    require(reason in ("rollback", "regression", "permission revoked"))
    _, family, *_ = fact(db, key)
    return graph.record(db, "withdrawal", family, {"reason":reason}, "regressed", {}, [key])


def teach(db, examples, grants, sources, parents=()):
    require(type(examples) is list and 2 <= len(examples) <= 8)
    families = {gateway(d, grants) for d in examples}
    require(len(families) == 1 and "preview" not in families)
    family = families.pop()
    teachers = sorted({d["teacher"] for d in examples})
    require("Valence" not in teachers or (teachers == ["Valence"] and len(parents) == 2))
    for parent in parents:
        require(current(db, parent)[0] == "lesson")
    require(all(d["evidence"] in sources.values() for d in examples), "Unpinned source")
    require(set(sources.values()) == {d["evidence"] for d in examples})
    if "Valence" in teachers:
        from lesson_oracle import reference
        require(family == "event_grid")
        for d in examples:
            receipt = json.loads(next(Path(p).read_bytes() for p,h in sources.items() if h == d["evidence"]))
            job = receipt["goal_id"]
            row = db.execute("select * from jobs where id=?", (job,)).fetchone()
            require(row and row["state"] == "review" and row["reason"] == "release")
            plan = json.loads(row["plan"])
            require(plan["lessons"] == list(parents) and job == digest([plan, json.loads(row["pins"])]))
            params = plan["tasks"][0]["params"]
            require(params == dict(table=d["input"], steps=infer(examples)))
            require(campaign.f.reg.verify_receipt(campaign.f.reg.REGISTRY["review.table_steps"],
                    params, receipt, job, "replay", 1, receipt["source_pins"]))
            require(receipt["result"]["states"] == d["actions"] and reference(family, d["input"]) == d["output"])
            stored = db.execute("select output from runs where job=? and state='verified' and step='replay'", (job,)).fetchone()
            require(stored and json.loads(stored[0]) == {"receipt": receipt})

    require(all(sha(Path(name)) == h for name,h in sources.items()), "Source drift")
    import lesson_oracle
    try:
        steps = infer(examples)
        require(all(lesson_oracle.reference(family, d["input"]) == d["output"] for d in examples),
                "Correct the demonstrated outputs for this goal")
    except ValueError as err:
        graph.record(db, "counterexample", family,
                     dict(inputs=[digest(d["input"]) for d in examples], ask=str(err)),
                     "regressed", sources)
        raise
    ids = sorted(graph.record(db, "demo", family, d, "observed", sources) for d in examples)
    body = dict(schema="lesson/1", teachers=teachers, goal=GOALS[family],
                bind={"table":"$input"}, steps=steps, capability="review.table_steps",
                when=condition(family), otherwise="hold and request corrected demonstration",
                expected="last verified table", limits=LIMIT, demos=ids,
                version=digest([family, steps, pins()]))
    return graph.record(db, "lesson", family, body, "draft", pins(), sorted(ids+list(parents)))


def retrieve(db, family, version=None):
    for key, in db.execute("select id from facts where kind='lesson' and topic=? order by rowid desc", (family,)):
        if version and key != version:
            continue
        try:
            kind, topic, lesson = current(db, key)
            examples = [fact(db, i)[2] for i in lesson["demos"]]
            require(kind == "lesson" and topic == family and lesson["goal"] == GOALS[family])
            require(infer(examples) == lesson["steps"])
            require(lesson["version"] == digest([family, lesson["steps"], pins()]))
            for proof, in db.execute("""select src from edges join facts on src=id
                                       where dst=? and kind in ('transfer','independent')""", (key,)):
                _, _, measurement = current(db, proof)
                require(measurement.get("passed", measurement.get("stats", {}).get("passed")), "Failed gate")
            return key, lesson
        except (ValueError, KeyError, TypeError, OSError):
            continue
    raise ValueError("No current lesson. Supply two corrected observable examples.")


def request(s, prompt, key, worker):
    require(type(prompt) is str and len(prompt) <= 8192)
    for family, goal in GOALS.items():
        if family != "preview" and prompt.startswith(goal+" "):
            x = json.loads(prompt[len(goal)+1:])
            return replay(s, [family], x, [key], worker)
    raise ValueError("Clarify the exact lesson goal and input")


def replay(s, families, x, versions=None, worker=None):
    """Explicit laboratory replay only. No production routing or approval."""
    require(1 <= len(families) <= 2 and (not versions or len(versions) == len(families)))
    steps, ids = [], []
    with closing(s.connect()) as db:
        for i, family in enumerate(families):
            key, lesson = retrieve(db, family, versions[i] if versions else None)
            ids.append(key)
            steps.extend(lesson["steps"])
    require(len(families) == 1 or families == ["events", "grid"])
    validate_input(families[0], x)
    goal = GOALS[families[0] if len(families) == 1 else "event_grid"]
    plan = work_compiler.lesson_plan(goal, x, steps)
    plan["lessons"] = ids
    library = s
    s = worker or s
    job = s.submit(plan, 60)
    for _ in range(2):
        if s.tick(only_job=job) != "advanced":
            break
    with closing(s.connect()) as db:
        row, runs = s.read(db, job)
        require((row["state"], row["reason"]) == ("review", "release"), "Scheduler held replay")
        _, out, _, _ = s.audit(row, runs)
        receipt = out["replay"]["receipt"]
        require(campaign.f.reg.verify_receipt(campaign.f.reg.REGISTRY["review.table_steps"],
                plan["tasks"][0]["params"], receipt, job, "replay", 1, receipt["source_pins"]))
        with closing(library.connect()) as ledger:
            for key in ids:
                current(ledger, key)
        return receipt


def packages(db):
    for key, family in db.execute("select id,topic from facts where kind='lesson' order by rowid desc limit 32"):
        try:
            _, lesson = retrieve(db, family, key)
            state, stats = "draft", {}
            for proof, in db.execute("""select src from edges join facts on id=src where dst=?
                                        and kind='transfer' order by facts.rowid desc limit 1""", (key,)):
                _, _, stats = current(db, proof)
                state = "awaiting independent custody and Right" if stats["passed"] else "held"
            import lesson_review
            external = lesson_review.status(db, key)
            if external:
                state = "reviewable only"
            yield dict(family=family, id=key, independent=external, version=lesson["version"], state=state,
                       evidence=dict(lesson=" → ".join(lesson["steps"]), teachers=lesson["teachers"]),
                       procedure=lesson, measurement=stats, promotion=False, authority=False)
        except (ValueError, KeyError, OSError, TypeError):
            yield dict(family=family, id=key, state="quarantined", evidence=dict(lesson="Check pins or withdrawal"),
                       authority=False, promotion=False)
