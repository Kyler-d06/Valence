"""Deterministic local scenarios. No resource reservations, timers or external actions."""
from goal_engine import digest

def stock(start,daily,pack,lead,option):
    if (any(type(n)!=int or not 0<=n<10**8 for n in (start,daily,pack,lead)) or
        not pack or not 1<=lead<=60 or option not in ("none","exact","packs")):
        raise ValueError("Invalid stock event or units")
    on_hand=start
    lost=supply=0
    for day in range(lead+7):
        if day==lead and option!="none":
            supply=max(0,7*daily-on_hand)
            if option=="packs":
                supply=-(-supply//pack)*pack
            on_hand+=supply
        served=min(on_hand,daily)
        on_hand-=served
        lost+=daily-served
        if start+supply+lost!=on_hand+(day+1)*daily:
            raise ValueError("Conservation error")
    return [supply,lost,on_hand]

def queue(snapshot,pin):
    """Fixed list scheduling for serial CPU and GPU lanes. Each step runs on one lane."""
    if digest(snapshot)!=pin or set(snapshot)!={"tasks","restart_ms","units"} or snapshot["units"]!="ms":
        raise ValueError("Snapshot or units changed")
    tasks=snapshot["tasks"]
    def duration(x):
        if type(x)!=int or not 0<=x<=3600000:
            raise ValueError("Invalid milliseconds")
        return x
    if type(tasks)!=list or not 1<=len(tasks)<=48:
        raise ValueError("Invalid workload")
    ready={lane:duration(snapshot["restart_ms"]) for lane in ("cpu","gpu")}
    ends={}
    for name,lane,ms,parents,eligible in tasks:
        duration(ms)
        if (type(name)!=str or not name or name in ends or lane not in ready or
            type(parents)!=list or any(k not in ends for k in parents) or type(eligible)!=bool):
            raise ValueError("Unknown lane, dependency, authority or cycle")
        if not eligible or any(ends[k] is None for k in parents):
            ends[name]=None
            continue
        begin=max([ready[lane]]+[ends[k] for k in parents])
        ends[name]=ready[lane]=begin+ms
    return dict(simulated=True,finish_ms=ends,elapsed_ms=max(ready.values()))
