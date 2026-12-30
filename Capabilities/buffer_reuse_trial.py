"""CPU analogue of shape-indexed retained MRoPE storage. Not the model runtime."""
from array import array
import random,hashlib
MAX=256
WIDTH=8
def table():
    return array("H", ((i*73+17)%65536 for i in range(1024*WIDTH)))
def validate(n,axes,positions):
    if type(n)!=int or not 0<=n<=MAX or type(axes)!=int or axes not in (1,3) or len(positions)!=n*axes or any(type(x)!=int or not 0<=x<1024 for x in positions):raise ValueError("Out-of-bounds request")
def gather(data,dest,positions):
    for i,pos in enumerate(positions):
        start=pos*WIDTH
        dest[i*WIDTH:(i+1)*WIDTH]=data[start:start+WIDTH]
class ByShape:
    def __init__(self):self.storage={}
    def run(self,data,n,axes,positions):
        validate(n,axes,positions);key=(axes,n)
        if key not in self.storage:self.storage[key]=array("H",[0])*(n*axes*WIDTH)
        buf=self.storage[key]
        gather(data,buf,positions);return memoryview(buf)
class Bounded:
    def __init__(self):self.storage={}
    def run(self,data,n,axes,positions):
        validate(n,axes,positions)
        if axes not in self.storage:self.storage[axes]=array("H",[0])*(MAX*axes*WIDTH)
        buf=self.storage[axes];gather(data,buf,positions)
        return memoryview(buf)[:n*axes*WIDTH]
def workloads():
    # All inputs fixed by source version/seed before execution; 27 independently replayable sequences.
    rng=random.Random(27801)
    for case in range(27):
        axes=1 if case%3==0 else 3
        lengths=([16]*29 if case%3==1 else [1,MAX,0,MAX//2,1]+[rng.randint(1,MAX) for _ in range(24)])
        yield axes,[(n,[rng.randrange(1024) for _ in range(n*axes)]) for n in lengths]
def retained(obj):return sum(len(v)*v.itemsize for v in obj.storage.values())
def trial():
    data=table();rows=[]
    for i,(axes,seq) in enumerate(workloads()):
        a,z=ByShape(),Bounded();hashes=[];stable=None
        for n,pos in seq:
            x=a.run(data,n,axes,pos);y=z.run(data,n,axes,pos)
            if x.tolist()!=y.tolist() or y.ndim!=1 or not y.contiguous:raise ValueError("Output/shape mismatch")
            address=z.storage[axes].buffer_info()[0]
            if stable is not None and stable!=address:raise ValueError("Buffer address changed")
            stable=address;hashes.append(hashlib.sha256(y.tobytes()).hexdigest())
        rows.append({"id":i,"axes":axes,"calls":len(seq),"baseline_bytes":retained(a),"candidate_bytes":retained(z),"hashes":hashes,"stable":True})
    guards=0;test=Bounded()
    for n,axes,pos in [(-1,1,[]),(257,1,[0]*257),(3,2,[0]*6),(3,3,[0]*8),(1,1,[1024]),(1,1,[-1]),(True,1,[0]),(1,True,[0])]:
        try:test.run(data,n,axes,pos)
        except ValueError:guards+=1
    return {"rows":rows,"invalid_held":guards,"scope":"CPU array payload analogue; not VRAM, latency or model accuracy"}
def verify(r):
    if r.get("invalid_held")!=8 or r.get("scope")!="CPU array payload analogue; not VRAM, latency or model accuracy" or len(r.get("rows",[]))!=27:return False
    for i,(axes,seq) in enumerate(workloads()):
        # Independent direct indexing formula, no use of either gather implementation.
        expected=[hashlib.sha256(array("H",((p*WIDTH+j)*73+17 & 65535 for p in pos for j in range(WIDTH))).tobytes()).hexdigest() for n,pos in seq]
        a=sum(set(n for n,_ in seq))*axes*WIDTH*2;z=MAX*axes*WIDTH*2
        if r["rows"][i]!={"id":i,"axes":axes,"calls":len(seq),"baseline_bytes":a,"candidate_bytes":z,"hashes":expected,"stable":True}:return False
    return True
