"""Controlled replication plans. All changes are generated into review storage only."""
from pathlib import Path
import hashlib, random, json
from array import array
import registry as reg,buffer_reuse_trial as buffers
from coding import workshop

def propose_migration(scope,observations):
    """Plan a bounded discriminating test using only version-matched observations."""
    options=["direct","qualified"] if scope["qualified"] else ["direct"]
    scores={}
    for option in options:
        records=[r for r in observations if r["strategy"]==option]
        successes=sum(int(r["passed"]) for r in records)
        # A single neutral pseudo-observation avoids treating no data as a win.
        cost=(.15+sum(r["seconds"] for r in records))/(1+len(records))
        scores[option]=round((successes+.5)/(1+len(records))/max(.001,cost),5)
    choice=max(options,key=scores.get)
    return dict(strategies=[choice]+(["qualified"] if choice=="direct" and scope["qualified"] else []),
        question="Do symbol-only rewrites cover every forwarding path?",
        veto="Any missing binding, changed result or extra path",scores=scores,
        evidence=sorted({r["id"] for r in observations}),metric="smoothed local successes per worker wall second")

def sources():
    raise ValueError("Historical research evidence is not distributed")

def protocol(family):
    source=sources()[family]
    unit="payload bytes" if family in ("bounded-storage","capacity-transfer") else "source reads"
    return dict(version=1,source=source,classification="local analogy",unit=unit,
        hypotheses=["The tested method reduces "+unit+" without changing any output.",
                    "Upfront allocation or premature stopping harms at least one control."],
        transfer=family=="capacity-transfer",veto="Any incorrect output or unverified helper. Retain every cost regression.",
        gate="Lower total and no per-case increase for reusable optimization",
        metric="sum over 27 workloads",baseline={"progress":"read until completion or budget",
           "reachability":"execute reachable actions","bounded-storage":"retain all shapes",
           "capacity-transfer":"allocate to fixed maximum"}[family])

def measure(family,result):
    if family=="bounded-storage":pairs=[[x["baseline_bytes"],x["candidate_bytes"]] for x in result["rows"]]
    elif family=="capacity-transfer":pairs=[x["bytes"] for x in result["rows"]]
    else:
        key,field=("cases","events") if family=="progress" else ("rows","reads")
        pairs=[]
        for x in result[key]:
            if x["baseline"]["outcome"]!=x["candidate"]["outcome"]:raise ValueError("Changed outcome")
            pairs.append([len(x[k][field]) for k in ("baseline","candidate")])
    if len(pairs)!=27:raise ValueError("Incomplete cohort")
    a,b=map(sum,zip(*pairs))
    losses=sum(y>x for x,y in pairs)
    return dict(baseline=a,candidate=b,losses=losses,improved=sum(y<x for x,y in pairs),
                eligible=b<a and losses==0,measurements=pairs)

def batches():
    rng=random.Random(9241301)
    for i in range(27):
        axes=1 if i%2 else 3
        lengths=[0,1,256] if i==0 else [rng.randrange(1,1+min(256,i*11)) for _ in range(7+i)]
        yield axes,[(n,[rng.randrange(1024) for _ in range(n*axes)]) for n in lengths]

def trial(p,ctx):
    data=buffers.table()
    rows=[]
    for axes,seq in batches():
        fixed=buffers.Bounded()
        buf=array("H",[0])*(max(n for n,_ in seq)*axes*buffers.WIDTH)
        hashes=[]
        for n,pos in seq:
            baseline=fixed.run(data,n,axes,pos)
            buffers.gather(data,buf,pos)
            view=memoryview(buf)[:len(pos)*buffers.WIDTH]
            if baseline!=view:raise ValueError("Differential mismatch")
            hashes.append(hashlib.sha256(view.tobytes()).hexdigest())
        rows.append(dict(bytes=[buffers.retained(fixed),len(buf)*buf.itemsize],hashes=hashes))
    return dict(rows=rows)

def audit(p,result,ctx):
    # Independent indexing without gather, fixed allocation or the candidate policy.
    expected=[]
    for axes,seq in batches():
        hashes=[]
        for n,positions in seq:
            direct=array("H",(((pos*8+i)*73+17)%65536 for pos in positions for i in range(8)))
            hashes.append(hashlib.sha256(direct.tobytes()).hexdigest())
        expected.append(dict(bytes=[256*axes*16,sorted(n for n,_ in seq)[-1]*axes*16],hashes=hashes))
    return result==dict(rows=expected)

def implement(p,ctx):
    results=ctx["parents"]["experiment"]
    if not audit({},results,ctx) or not measure("capacity-transfer",results)["eligible"]:raise ValueError("No transfer gain")
    # Generate a pure sizing helper specialized to the measured element width.
    width=array("H").itemsize*buffers.WIDTH
    code=f"""def batch_payload_bytes(lengths, axes):
    if type(axes) != int or axes not in (1, 3) or not lengths:
        raise ValueError()
    for length in lengths:
        if type(length) != int or length < 0 or length > {buffers.MAX}:
            raise ValueError()
    return max(lengths) * axes * {width}"""
    return dict(code=code,checks=35)

def check_code(p,r,ctx):
    cases=[([n for n,_ in seq],axes) for axes,seq in batches()]
    cases.extend([([0],1),([256],3),([7,103,2],1)])
    bad=[([],1),([-1],3),([257],1),([True],3),([1],2)]
    expected=[dict(value=sorted(ns)[-1]*a*16) for ns,a in cases]+[dict(error="ValueError")]*len(bad)
    return (r==implement(p,ctx) and r["checks"]==len(expected) and
        workshop.child("python",dict(code=r["code"],inputs=cases+bad))==expected)

def register(s,f):
    def pins(p):
        return [Path(__file__),Path(buffers.__file__),Path(workshop.__file__),workshop.HERE/"pycheck.py",
            *reg.intake.inputs(),*reg.research_sources({}),*reg.progress.inputs()]
    s.actions["designer.protocol.v1"]=f.Action({"family":str},{"protocol":dict},pins,
        lambda p,c:dict(protocol=protocol(p["family"])),lambda p,r,c:r==dict(protocol=protocol(p["family"])))
    s.actions["experimenter.capacity.v1"]=f.Action({},{"rows":list},pins,trial,audit)
    s.actions["coding.capacity.v1"]=f.Action({},{"code":str,"checks":int},pins,implement,check_code)

def plan(f,family,done):
    if family=="capacity-transfer":
        base=dict(name=family,objective=sources()[family]["question"],tasks=[
            f.step("experiment","experimenter.capacity.v1"),f.step("creation","coding.capacity.v1",["experiment"])])
    else:
        base=f.recipe("research-progress" if family=="progress" else "research-discovery",done)
        if family!="progress" and reg.intake.plan(done)["selected"]["family"]!=family:raise ValueError("Source mismatch")
    question=sources()[family]["question"]
    base["tasks"][0]["depends"]=["protocol"]
    base["tasks"][:0]=[f.step("knowledge","knowledge.search",params={"query":question}),
        f.step("protocol","designer.protocol.v1",["knowledge"],{"family":family})]
    return dict(version=1,family=family,acceptance=protocol(family),**base)
