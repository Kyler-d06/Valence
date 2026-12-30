"""Independent commercial arithmetic requirements. Inputs are illustrative and local."""
from decimal import Decimal as D,ROUND_HALF_UP
import random,json
from coding import workshop

BOUNDS=(10000,100000,10000,100000,1000)
def reference(row):
    if len(row)!=5 or any(type(x)!=int or not 0<=x<=limit for x,limit in zip(row,BOUNDS)):return -1
    grams,kg,minutes,rate,markup=map(D,row)
    material=grams*kg/1000
    hourly=minutes*rate/60
    return int(((material+hourly)*(1+markup/100)).quantize(D("1"),rounding=ROUND_HALF_UP))

def cases():
    rows=[[120,2400,210,200,30],[1,500,0,0,0],[1,499,0,0,0],[0,0,0,0,0],list(BOUNDS),
          [5,300,7,199,5],[10,45,3,100,50],[1,1000,1,300,100]]
    rng=random.Random(937404)
    rows.extend([[rng.randint(0,k) for k in BOUNDS] for _ in range(32)])
    for i,m in enumerate(BOUNDS):
        for x in (-1,m+1,False,"1",1.5):
            row=list(BOUNDS)
            row[i]=x
            rows.append(row)
    return rows

def verify(language,code):
    # Trusted templates only. Caller must check generator equality before evaluation.
    rows=cases()
    results=workshop.child(language,dict(code=code,name="quote_cents",inputs=rows))
    truth=[{"value":reference(r)} for r in rows]
    if json.dumps(results,sort_keys=True)!=json.dumps(truth,sort_keys=True):raise ValueError("Price, rounding or invalid-input regression")
    return dict(passed=len(rows),example_cents=truth[0]["value"],invalid=sum(r["value"]<0 for r in truth))
