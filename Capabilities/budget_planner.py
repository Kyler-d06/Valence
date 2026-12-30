"""Deterministic small knapsack; independent exhaustive verification, no quantum gain claimed."""
import itertools
def validate(tasks,budget):
    if type(budget)!=int or not 0<=budget<=1000 or type(tasks)!=list or not 1<=len(tasks)<=16:raise ValueError("Invalid bounded allocation")
    seen=set()
    for t in tasks:
        if type(t)!=dict or set(t)!={"id","cost","value"} or type(t["id"])!=str or not t["id"].isascii() or not t["id"].isidentifier() or t["id"] in seen or type(t["cost"])!=int or not 1<=t["cost"]<=1000 or type(t["value"])!=int or not 0<=t["value"]<=100000:raise ValueError("Invalid task")
        seen.add(t["id"])
def optimize(tasks,budget):
    validate(tasks,budget);dp={0:(0,())}
    for t in tasks:
        nxt=dict(dp)
        for cost,(value,names) in dp.items():
            total=cost+t["cost"]
            if total<=budget:
                candidate=(value+t["value"],names+(t["id"],))
                if total not in nxt or candidate[0]>nxt[total][0]:nxt[total]=candidate
        dp=nxt
    cost,(value,names)=max(dp.items(),key=lambda x:(x[1][0],-x[0]))
    return {"chosen":list(names),"cost":cost,"value":value}
def verify(tasks,budget,result):
    validate(tasks,budget)
    if (type(result) is not dict or set(result)!={"chosen","cost","value"}
            or type(result["cost"]) is not int or type(result["value"]) is not int):
        return False
    ids=result["chosen"]
    if (type(ids) is not list or len(ids)>len(tasks)
            or any(type(i) is not str for i in ids) or len(ids)!=len(set(ids))):
        return False
    selected=[t for t in tasks if t["id"] in ids]
    if (len(selected)!=len(ids) or sum(t["cost"] for t in selected)!=result["cost"]
            or sum(t["value"] for t in selected)!=result["value"] or result["cost"]>budget):
        return False
    # Independently enumerate feasible sets. Maximize value first, then
    # minimize cost, without choosing a particular ID set among exact ties.
    best=(0,0)
    for k in range(len(tasks)+1):
        for subset in itertools.combinations(tasks,k):
            cost=sum(t["cost"] for t in subset)
            if cost<=budget:
                best=max(best,(sum(t["value"] for t in subset),-cost))
    return best==(result["value"],-result["cost"])
