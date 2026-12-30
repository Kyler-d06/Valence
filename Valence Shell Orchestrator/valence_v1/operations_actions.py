"""Mission compiler bindings. All artifacts travel through the existing scheduler."""
import json
from pathlib import Path

import flows as f
from goal_engine import digest, sha
import operations as ops
import operations_data as data
import operations_tools as tools
import operations_review as review
import routing_lab as lab
import operations_goal
import evidence_graph
import team_review_tools as team_tools

MODULES=(team_tools,ops,data,tools,review,lab,operations_goal,lab.record_flow,lab.planner,
         tools.record_changes,tools.record_referee,tools.impact_index,tools.operations_twin,
         operations_goal.budget_planner)
FILES=[Path(__file__),*[Path(m.__file__) for m in MODULES]]


def result(payload,summary):
    r=dict(payload=payload,summary=summary)
    if len(json.dumps(r).encode())>ops.LEASE["output_bytes"]:
        raise ValueError("Output budget exceeded")
    return r


def produce(key,p,ctx,worker):
    parents={k:v["payload"] for k,v in ctx["parents"].items()}
    seed=p["seed"]
    if key=="survey":
        project=tools.sample(seed)
        report=tools.scan(project)
        return result(dict(project=project,report=report),
                      f"Disposable project. {len(report['findings'])} issues to reproduce.")
    if key=="reproduce":
        source=parents["survey"]
        return result(tools.reproduce(source["project"],source["report"]),
                      "Reopened fixture and allocated a bounded repair goal.")
    if key=="remedy":
        proposal=tools.repair(parents["survey"]["project"],parents["reproduce"],worker)
        return result(proposal,"Generated a review copy. Original inputs were preserved.")
    if key=="confirm":
        s=parents["survey"]
        check=review.check_project(s["project"],s["report"],parents["remedy"])
        return result(check,f"Verified {check['repairs']} repairs on the sample. Basic scan found {check['baseline']['hits']}.")
    if key=="dataset":
        return result(dict(datasets=data.datasets(seed)),"Generated three local datasets. Reserved examples withheld.")
    if key=="sources":
        return result(dict(documents=tools.sources()),"Two local source methods and one contradictory test claim.")
    if key=="challenge":
        docs=parents["sources"]["documents"]
        trials=tools.challenge(docs,seed)
        evidence=review.check_methods(docs,trials)
        return result(dict(evidence=evidence,trials=trials,next="Recheck with variable demand"),
                      "Compared 72 policy cases against a closed-form reference. Retained counterexamples.")
    if key=="retain":
        origin=next(iter(parents))
        source=parents[origin]
        pin=digest(source)
        items=source.get("evidence",[])
        if origin=="confirm":
            items=[dict(topic="bound config and import repair",status="verified",source=pin,
                        claim=source["scope"],limit="generated six-file project only")]
        if origin=="score":
            items=[dict(topic="routing "+r["dataset"],source=pin,claim=r["verdict"],limit="synthetic development",
                        status="verified" if r["verdict"]=="supported locally" else "regressed") for r in source["cycles"]]
        if origin=="score":
            items.extend(dict(topic=r["hypothesis"],source=r["proof"],claim=r["verdict"],
                              limit=r["scope"],status={"supported locally":"verified","inconclusive":"inconclusive","rejected":"regressed"}[r["verdict"]])
                         for r in source["research"])
        return result(dict(artifact=dict(sha256=pin,version=1,origin=origin,lineage=list(parents),
                           validation="local replay",access="local",retention="review ledger"),
                           methods=items,next=source["next"],promotion=False),
                      "Evidence retained for review. Next experiment â€” "+source["next"])
    bundles=parents["dataset"]["datasets"]
    if key=="design":
        return result(lab.protocol(bundles),"Fixed metric, controls and threshold before scoring.")
    design=parents["design"]
    if key in ("compare","stress"):
        trials=lab.run(bundles,design,key=="stress")
        return result(dict(results=trials),"Tested forbidden extra instructions." if key=="stress" else
                      "Compared original, canonical-first, retrieval and hybrid routing.")
    if key=="score":
        cycles=review.score(bundles,design,parents["compare"]["results"],parents["stress"]["results"])
        goal=operations_goal.followup(cycles)
        sequence=lab.investigate(bundles,design)
        if sequence[-1]["scores"]["structural"]["unsafe"]>0:
            goal.update(question="Keep explicit action routing; test independent indirect and multi-action objectives",
                        trigger=sequence[-1]["proof"],parent=digest(sequence))
        return result(dict(cycles=cycles,followup=goal,research=sequence,next=goal["question"]),
                      "Hybrid minus canonical correct by dataset â€” "+", ".join(
                      r["dataset"]+" "+str(r["delta"]) for r in cycles)+". No live promotion.")
    raise ValueError("Unknown tool")


def verify(key,p,r,c):
    if key in ("compare","stress"):
        ds=c["parents"]["dataset"]["payload"]["datasets"]
        design=c["parents"]["design"]["payload"]
        expected="Tested forbidden extra instructions." if key=="stress" else "Compared original, canonical-first, retrieval and hybrid routing."
        return (r["summary"]==expected and set(r["payload"])=={"results"} and
                lab.replay(ds,design,r["payload"]["results"],key=="stress"))
    if key=="remedy":
        s=c["parents"]["survey"]["payload"]
        review.check_project(s["project"],s["report"],r["payload"])
    return digest(produce(key,p,c,ops.OFFERS[key][0]))==digest(r)


def register(s):
    def bind(key):
        def run(p,c):
            worker=ops.owner(c,key)
            c["guard"]()
            return produce(key,p,c,worker)
        def check(p,r,c):
            return verify(key,p,r,c)
        return f.Action(ops.INPUTS,ops.OUTPUTS,lambda p:FILES,run,check)
    for key in ops.OFFERS:
        name=ops.manifest(key)["capability"]
        if name in s.actions:
            raise ValueError("Duplicate integration")
        s.actions[name]=bind(key)
    ops.initialize(s,FILES)


def retain(db,row,runs,trusted):
    if not trusted:
        return
    entry=next(r for r in runs if r["step"]=="retain" and r["state"]=="verified")
    payload=json.loads(entry["output"])["payload"]
    for item in payload["methods"]:
        evidence_graph.record(db,"method",item["topic"],dict(item,job=row["id"],proof=entry["seal"],
                              authority="observation only"),item["status"],json.loads(row["pins"]))
    return payload["next"]
