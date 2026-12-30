"""Evidence-bound work proposals within the caller's mission, never new grants."""
from goal_engine import digest, pick
import budget_planner


def open_goal(problems,origin,budget=6):
    offers=[dict(id="fix_"+str(i),cost=p["effort"],value=p["severity"]*p["confidence"])
            for i,p in enumerate(problems)]
    selection=budget_planner.optimize(offers,budget)
    if not budget_planner.verify(offers,budget,selection):
        raise ValueError("Allocation not optimal")
    tasks=[dict(id=t["id"],depends=[],priority=t["value"],issue=problems[i])
           for i,t in enumerate(offers) if t["id"] in selection["chosen"]]
    goal=dict(objective="Repair confirmed disposable fixture defects",tasks=tasks,origin=origin,
              allocation=selection,authority="review only",model_calls=0)
    choice=pick(goal,{t["id"]:dict(state="queued") for t in tasks})
    if not choice:
        raise ValueError("No affordable finding")
    return dict(goal=goal,sha256=digest(goal),first=choice["id"])


def followup(findings):
    weakest=min(findings,key=lambda r:(r["delta"],r["dataset"]))
    return dict(parent=digest(findings),question=weakest["next"],dataset=weakest["dataset"],
                max_steps=1,authority="proposal only",trigger=weakest["verdict"])
