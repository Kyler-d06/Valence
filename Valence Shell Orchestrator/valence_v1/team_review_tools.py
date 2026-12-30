"""Pure shared comparison and CSV measurement helpers. No runtime imports."""
import hashlib
import io
import math
import statistics
from collections import defaultdict

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def experiment(ids,train,budget,trials,false_ready):
    if (not ids or set(ids)&set(train) or len(set(ids))!=len(ids) or budget[0]!=budget[1]
        or sorted(t[0] for t in trials)!=sorted(ids) or false_ready):
        return 'hold',dict(reason='unpaired or invalid design')
    a,b=[sum(t[i] for t in trials) for i in (1,2)]
    return ('baseline' if a>b else 'candidate' if b>a else 'tie'),dict(baseline=a,candidate=b,n=len(ids),delta=b-a)

def data(csv):
    grouped=defaultdict(list)
    digest=sha(csv.encode())
    try:
        for k,value,unit in __import__('csv').reader(io.StringIO(csv)):
            if not value:continue
            x=float(value)*{'s':1000,'ms':1}[unit]
            if not math.isfinite(x) or x<0:raise ValueError
            grouped[k].append(x)
    except (ValueError,KeyError):
        return 'invalid',dict(means={},csv_sha=digest)
    means={k:statistics.mean(v) for k,v in grouped.items()}
    outliers=sum(x>10000 for values in grouped.values() for x in values)
    return ('outlier' if outliers else 'valid' if means else 'empty'),dict(means=means,unit='ms',
        outliers=outliers,csv_sha=digest,plot={k:'|'*round(30*v/(max(means.values()) or 1)) for k,v in means.items()})
