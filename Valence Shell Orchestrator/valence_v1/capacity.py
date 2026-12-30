"""Shared laptop admission and optional, explicitly scoped worker requests."""
from contextlib import contextmanager, closing
from pathlib import Path
import sys, time
import resources
import ordinary_advice_prompt, ordinary_advice_output

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1]
SHARED = HERE/"var/demo"
sys.path[:0] = [str(BASE/x) for x in ("Goal Engine","Capabilities","Agent Harnesses/RSI Harnesses/Coding")]
from coding import models, ideation, workshop
import record_tool_v2

TWO = models.MODELS/"Ternary-Bonsai-2-2B-PTQ1_0.gguf"
models.PINS.update({TWO:"36061ad406df8a4903a6db005be350c50fabfaf717f9ef0acf4b76adcd9929fa",
                    ideation.MODEL:ideation.PIN})
models.PROFILES.update({"2b":(TWO,None),"4b":(ideation.MODEL,None)})
PROFILES = ("2b","4b","9b","27b")

def meters(path, gpu=True):
    vals = resources.readings(path)
    if gpu:
        vals["vram"] = None
    return vals

class AdmissionPressure(resources.Occupied):
    """Typed, measured shortage; never used for absent readings or lease busy."""
    def __init__(self, metric, value, minimum, reason):
        super().__init__(reason)
        self.metric, self.value, self.minimum = metric, value, minimum


def check_admission(values, limits, gpu, *, scoped=False):
    reason=resources.shortage(values,limits,gpu)
    if not reason:
        return
    for key in ("ram","disk","vram"):
        if key=="vram" and not gpu:
            continue
        value=values.get(key)
        if type(value) is not int or value<0:
            break
        if value<limits[key]:
            if scoped and key in ("ram","vram"):
                raise AdmissionPressure(key,value,limits[key],reason)
            break
    raise resources.Occupied(reason)


def profile_limits(profile):
    import advice_resources
    return advice_resources.limits(profile,models)


def admit(root, gpu=False, parallel=1, background=True, *, profile=None):
    if gpu or profile is not None:
        raise resources.Occupied("Local model runtime is not admitted in this public source distribution")
    if profile is not None and not gpu:
        raise ValueError("Local advice admission requires GPU")
    limits = profile_limits(profile) if profile is not None else dict(
        ram=7400 if gpu else 2048+256*parallel,vram=7000,disk=512)
    # Read CPU resources first; do not probe a GPU on a held request.
    vals = meters(root,False)
    check_admission(vals,limits,False,scoped=profile is not None)
    if gpu:
        vals = meters(root,True)
    check_admission(vals,limits,gpu,scoped=profile is not None)
    if background and SHARED.exists():
        with resources.reserve(SHARED,"foreground","admission"): pass
    return vals

def inventory():
    return {k:dict(present=False,pin=models.PINS[models.PROFILES[k][0]]) for k in PROFILES}

def choose(task, results, preference="auto", minimum=.9):
    return None  # No private calibration is distributed or admitted.

@contextmanager
def lease(owner, *, profile=None):
    raise resources.Occupied("Local model runtime is not admitted")
    yield None

@contextmanager
def inference(profile, budget):
    raise resources.Occupied("Local model runtime is not admitted")
    yield None

def remote_request(allow, worker, capability, digest):
    """Offline envelope only. No credentials, pooled capacity or outbound transport."""
    if capability not in allow.get(worker,()) or not worker:
        raise PermissionError("No worker grant")
    return dict(version=1,worker=worker,capability=capability,input_sha=digest,
                requires_local_replay=True)
