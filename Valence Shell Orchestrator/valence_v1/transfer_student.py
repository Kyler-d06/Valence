"""Public source-only manifest teaching interface. Private provenance and receipt pins are not distributed."""
import hashlib,json,re
TEACHERS=("local-teacher","independent-reviewer","document","tutorial","video","desktop-teacher","fixture")
FAMILIES={"manual":"latest","file":"route","classifier":"classifier"}

def require(value):
    if not value:
        raise ValueError("Contract held")


def calculator_source(tp,other):
    # The exact calculator proof hashes the exact compact JSON evidence text.
    a,b=str(tp),str(other)
    evidence=dict(steps=[dict(id="den",op="add",left=a,right=b),
                         dict(id="ratio",op="divide",left=a,right=dict(ref="den"))],result="ratio")
    return hashlib.sha256(json.dumps(evidence,separators=(",",":")).encode()).hexdigest()


def hexhash(v):
    return type(v) is str and re.fullmatch("[a-f0-9]{64}",v) is not None


def unique_json(raw):
    def pairs(xs):
        obj={}
        for k,v in xs:
            require(k not in obj)
            obj[k]=v
        return obj
    return json.loads(raw,object_pairs_hook=pairs)


def _held(*args,**kwargs):
    raise ValueError("Manifest teaching requires independent reviewed source evidence not admitted in this public release")

teach=checked_lesson=lookup=binding_current=answer=_held
