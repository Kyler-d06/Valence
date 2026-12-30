"""Queue ordering estimates are separate from observed rewards."""
from math import sqrt

def priority(value,confidence,urgency,cost,risk):
    if not (value>0 and 0<=confidence<=1 and urgency>=0 and cost>0 and risk>=0):
        raise ValueError("Invalid estimate")
    return round(value*confidence*(1+urgency)/((1+risk)*sqrt(cost)),5)

def rank(done,leads):
    # estimates, not model confidence or grants
    choices={}
    if leads:
        x=leads[0]
        choices[x["family"]]=priority(x["priority"],.7,.2,5,.2)
    if "progress" not in done:choices["progress"]=priority(6,.8,0,5,.2)
    if done.get("bounded-storage",{}).get("losses") and "capacity-transfer" not in done:
        choices["capacity-transfer"]=priority(9,.75,.5,4,.3)
    return sorted(choices.items(),key=lambda x:(-x[1],x[0]))

def reward(measured,replayed):
    if not replayed or not measured.get("eligible"):return 0
    return round(1-measured["candidate"]/measured["baseline"],6)

def decisions(missions,failures,now):
    """Rank unfinished decisions, never enqueue or grant. Times are observed proxies."""
    seen=set()
    actions=[]
    for m in missions:
        if m["state"] not in ("review","held","pressure","paused"):continue
        job=m["job"]
        relevant=[f for f in failures if f["job"]==job]
        if m["state"]=="review" and m["reason"]=="release":
            if m["proof_status"]!="Inputs unchanged":continue
            action=m["next_goal"]
            confidence=.8
        elif m["state"]=="review":
            action="Inspect checkpoint "+m["reason"]+" before continuing."
            confidence=.7
        elif relevant:
            action=relevant[0]["experiment"]
            confidence=.5
        elif m["state"] in ("pressure","paused") and now<m["deadline"]:
            action="Check resource readings and remaining time before resuming."
            confidence=.6
        else:continue
        if not action or (m["objective"],action) in seen:continue
        seen.add((m["objective"],action))
        age_days=max(0,now-m["created"])/86400
        value=(1+m["priority"]/100)/(1+age_days)
        seconds=max(1,m["active_step_seconds"])
        score=priority(value,confidence,0,seconds,m["risk"])
        actions.append(dict(job=job,objective=m["objective"],action=action,score=score,
            observed_seconds=seconds,priority=m["priority"],age_days=round(age_days,3),
            confidence_prior=confidence,risk=m["risk"],automatic=False))
    return sorted(actions,key=lambda a:(-a["score"],a["job"]))[:8]
