"""RSI Coding offline timing worksheet. No executable input or external URLs."""
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

TEMPLATE=Path(__file__).with_name("time_budget.html")
LIMIT=86400000

def rows(records):
    def millis(value):
        if type(value) not in (float,int) or not 0<=value<=86400:
            raise ValueError("Invalid duration")
        return int((Decimal(str(value))*1000).to_integral_value(rounding=ROUND_HALF_UP))
    result=[]
    for item in records:
        if not re.fullmatch("[a-f0-9]{64}",item["job"]):raise ValueError("Invalid job")
        if item["active"]>item["wall"]:raise ValueError("Overlapping or invalid steps")
        result.append([item["job"][:12],millis(item["wall"]),millis(item["active"])])
    return result

def calculate(data,limit):
    if type(limit)!=int or not 1<=limit<=LIMIT or not 1<=len(data)<=64:
        raise ValueError("Use 1–64 sequential jobs and a positive budget up to 86400000 ms")
    seen=set()
    slow=[]
    busy=[]
    for job,wall,active in data:
        if not re.fullmatch("[A-Za-z0-9_-]{1,24}",job) or job in seen:
            raise ValueError("Choose distinct simple job labels")
        seen.add(job)
        if type(wall)!=int or type(active)!=int or not 0<=active<=wall<=LIMIT:
            raise ValueError("Use whole ms with 0 ≤ active ≤ wall ≤ 86400000")
        if wall>limit:slow.append(job)
        if active>limit:busy.append(job)
    times=sorted(w for _,w,_ in data)
    total=sum(times)
    steps=sum(a for _,_,a in data)
    return dict(count=len(data),wall=total,active=steps,gap=total-steps,
        p50=times[(len(data)-1)//2],p95=times[(95*len(data)-1)//100],
        missed=slow,step_overruns=busy)

def page(data,limit):
    calculate(data,limit)
    text="\n".join(" ".join(map(str,row)) for row in data)
    return TEMPLATE.read_text(encoding="utf8").replace("@LIMIT@",str(limit)).replace("@ROWS@",text).encode()
