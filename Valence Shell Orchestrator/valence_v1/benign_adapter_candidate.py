"""Build inert declarative adapter candidates from separately approved snapshots.

No project import, code reading, execution, dependency installation, filesystem
discovery, network, registration or promotion. The caller must obtain the
snapshot through repository_admission.snapshot using the independently stored
grant digest. The independent admission gate rechecks source, approval and
held-out results. This module is not that gate.
"""
from pathlib import Path
import hashlib
import json
import re

DESCRIPTOR="repository-adapter-descriptor/1"
CANDIDATE="repository-adapter-candidate/1"
PROPOSAL="repository-adapter-proposal/1"
DESCRIPTOR_FILES={"adapter.json","valence-adapter.json"}
MAX_DESCRIPTOR=4096
MAX_FILES=32
LICENSES={"MIT","Apache-2.0","BSD-2-Clause","BSD-3-Clause","ISC","MPL-2.0"}
LICENSE_FILES={"LICENSE","LICENSE.txt","LICENSE.md","COPYING","COPYING.txt","COPYING.md"}
MANIFESTS={"pyproject.toml","package.json","requirements.txt","Cargo.toml"}
ENTRYPOINTS={"main.py","app.py","index.js","main.js","index.ts","main.ts"}
OPERATIONS={
 "reasoning.trace":{
    "inputs":{"initial":"int_vector2","matrices":"int_matrix2x2_list"},
    "outputs":{"states":"int_vector2_list"},
    "source":"Capabilities/exact_reasoning.py",
    "source_sha256":"3128a91d9dbb7caf493176f742acbd7956aec3711fd365ac9ffb490377137811",
    "functions":["trace","verify_trace"],
    "limitations":["Two bounded integer entries; 1–16 bounded 2×2 integer matrices.",
                   "Reject out-of-domain values and oversized intermediate states.",
                   "Replays the native matrix arithmetic only, not repository code."],
    "cases":["Check matrix transition outcomes with nontrivial signs and zero entries.",
             "Check multiple successive stages against an independent coordinate calculation.",
             "Hold malformed matrices, oversized values and changed source pins."]},
 "experimenter.allocate":{
    "inputs":{"tasks":"bounded_task_list","budget":"bounded_int"},
    "outputs":{"chosen":"task_id_list","cost":"bounded_int","value":"bounded_int"},
    "source":"Capabilities/budget_planner.py",
    "source_sha256":"5d778f1589c60e926c5a389da21b337480519d76e953133f261d517810e86a83",
    "functions":["optimize","verify"],
    "limitations":["1–16 synthetic tasks, bounded integer costs and values, one bounded integer resource budget.",
                   "Solves only the fixed local allocation calculation, not actual spending, scheduling or external work.",
                   "Native verifier checks feasible optimal value and minimum cost; ties may have more than one valid ID set."],
    "cases":["Check optimum independently by enumerating a small owned task set.",
             "Check tied value/minimum-cost cases and zero remaining budget.",
             "Hold duplicate task IDs, invalid costs, changed source or unapproved input."]},
}
REGISTRY="Capabilities/registry.py"
REGISTRY_SHA="0302680dac74d4522c0e865264b886cdcaf3f2fc33f4c90cea0503e93039251c"
ROOT=Path(__file__).resolve().parents[2]
SNAPSHOT_FIELDS={"schema","status","workspace","root","commit","files","license","source_sha",
                 "metadata","authority","external_calls","model_calls","promoted","grant_sha","approved"}
SOURCE_FIELDS=("workspace","root","commit","files","license")

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf8")).hexdigest()

def sha256(raw):
    return hashlib.sha256(raw).hexdigest()

def _hash(x):
    return type(x) is str and bool(re.fullmatch(r"[a-f0-9]{64}",x))

def _path(x):
    # Exact relative identity only, never resolved or opened by this module.
    return (type(x) is str and 1<=len(x)<=240 and not x.startswith("/")
            and not any(c in x for c in ("\\",":","\x00","\r","\n"))
            and all(p not in ("",".","..") for p in x.split("/")))

def _strict(raw):
    if type(raw) is not bytes or not 1<=len(raw)<=MAX_DESCRIPTOR:
        raise ValueError("Supply a bounded approved descriptor as bytes")
    def pairs(items):
        out={}
        for k,v in items:
            if k in out:raise ValueError("Duplicate descriptor field")
            out[k]=v
        return out
    def bad(_):raise ValueError("Nonfinite descriptor data")
    try:return json.loads(raw.decode("utf8"),object_pairs_hook=pairs,parse_constant=bad)
    except (UnicodeError,json.JSONDecodeError,RecursionError) as exc:
        raise ValueError("Invalid declarative descriptor JSON") from exc

def _checked_metadata(metadata,paths):
    """Validate the finite admission metadata schema and exact covered paths.

    This is a structural proof only: the independent gate derives metadata
    again from the approved bytes; these caller-supplied rows are not trusted
    as authentication.
    """
    if type(metadata) is not dict or set(metadata)!={"manifests","entrypoint_candidates"}:
        raise ValueError("Invalid static metadata")
    manifests=metadata["manifests"]
    if type(manifests) is not list or len(manifests)>len(MANIFESTS):
        raise ValueError("Invalid manifest metadata list")
    seen=set()
    name_pattern=r"(?:@[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]{1,100}"
    for row in manifests:
        if (type(row) is not dict or set(row)!={"path","name","dependencies","status"}
            or type(row["path"]) is not str or row["path"] not in MANIFESTS
            or row["path"] in seen or row["path"] not in paths
            or row["status"]!="static_metadata_only" or row["path"]=="Cargo.toml"):
            raise ValueError("Unsupported dependency or manifest metadata")
        if row["name"] is not None and (type(row["name"]) is not str
            or re.fullmatch(name_pattern,row["name"]) is None):
            raise ValueError("Invalid static package name")
        deps=row["dependencies"]
        if (type(deps) is not list or len(deps)>64
            or not all(type(d) is str and re.fullmatch(name_pattern,d) for d in deps)
            or deps!=sorted(set(deps))):
            raise ValueError("Unsupported dependency metadata")
        seen.add(row["path"])
    if seen!=paths & MANIFESTS:
        raise ValueError("Selected manifest metadata coverage changed")
    entries=metadata["entrypoint_candidates"]
    if type(entries) is not list or entries!=sorted(paths & ENTRYPOINTS):
        raise ValueError("Invalid or incomplete static entrypoint metadata")


def _checked_snapshot(snapshot,expected_grant_sha):
    if (type(snapshot) is not dict or set(snapshot)!=SNAPSHOT_FIELDS
        or snapshot["schema"]!="repository-inspection/1" or snapshot["status"]!="review_only"
        or snapshot["approved"] is not True or snapshot["authority"] is not False
        or snapshot["promoted"] is not False or type(snapshot["external_calls"]) is not int
        or snapshot["external_calls"]!=0 or type(snapshot["model_calls"]) is not int
        or snapshot["model_calls"]!=0 or not _hash(expected_grant_sha) or snapshot["grant_sha"]!=expected_grant_sha):
        raise ValueError("Require a verified repository snapshot and its separately approved grant digest")
    if (type(snapshot["workspace"]) is not str or not 1<=len(snapshot["workspace"])<=300
        or type(snapshot["root"]) is not str or not 1<=len(snapshot["root"])<=1024
        or type(snapshot["commit"]) is not str or not re.fullmatch(r"[a-f0-9]{40}",snapshot["commit"])
        or not _hash(snapshot["source_sha"])):
        raise ValueError("Invalid pinned source identity")
    files=snapshot["files"]
    if type(files) is not list or not 1<=len(files)<=MAX_FILES:raise ValueError("Invalid approved file list")
    seen=set()
    for f in files:
        if (type(f) is not dict or set(f)!={"path","sha256"} or not _path(f["path"])
            or not _hash(f["sha256"]) or f["path"].casefold() in seen):
            raise ValueError("Invalid or duplicate approved file pin")
        seen.add(f["path"].casefold())
    license=snapshot["license"]
    if (type(license) is not dict or set(license)!={"path","sha256","spdx"} or not _path(license["path"])
        or not _hash(license["sha256"]) or type(license["spdx"]) is not str
        or license["spdx"] not in LICENSES or license["path"] not in LICENSE_FILES
        or sum(f["path"] in LICENSE_FILES for f in files)!=1
        or {"path":license["path"],"sha256":license["sha256"]} not in files):
        raise ValueError("Missing exact license pin")
    _checked_metadata(snapshot["metadata"],{f["path"] for f in files})
    if digest({k:snapshot[k] for k in SOURCE_FIELDS})!=snapshot["source_sha"]:
        raise ValueError("Source snapshot digest changed")

def _descriptor(snapshot,path,raw,approved_sha):
    if type(path) is not str or path not in DESCRIPTOR_FILES or not _hash(approved_sha):
        raise ValueError("Choose a separately reviewed root-level adapter descriptor")
    if type(raw) is not bytes or len(raw)>MAX_DESCRIPTOR or sha256(raw)!=approved_sha:
        raise ValueError("Descriptor bytes do not match the separately approved digest")
    matches=[f for f in snapshot["files"] if f["sha256"]==approved_sha]
    if len(matches)!=1 or matches[0]["path"]!=path:
        raise ValueError("Descriptor must be uniquely pinned in the exact approved file set")
    item=_strict(raw)
    if type(item) is not dict or set(item)!={"schema","capability","inputs","outputs"} or item["schema"]!=DESCRIPTOR:
        raise ValueError("Only the exact declarative descriptor fields are accepted")
    key=item["capability"]
    if type(key) is not str or key not in OPERATIONS:raise ValueError("Capability is not in the reviewed data-only allowlist")
    spec=OPERATIONS[key]
    if (type(item["inputs"]) is not dict or type(item["outputs"]) is not dict
        or item["inputs"]!=spec["inputs"] or item["outputs"]!=spec["outputs"]):
        raise ValueError("Descriptor must match the existing reviewed input and output schema exactly")
    return item

def _native_binding(key):
    """Static proof of the native binding, never import the full registry."""
    spec=OPERATIONS[key]
    paths={REGISTRY:REGISTRY_SHA,spec["source"]:spec["source_sha256"]}
    for rel,expected in paths.items():
        f=ROOT/rel
        if f.resolve()!=f or not f.is_file() or sha256(f.read_bytes())!=expected:
            raise ValueError("Reviewed native registry or pure operation source drifted")
    return {"capability":key,"native_source_pins":paths,"pure_functions":list(spec["functions"]),
            "status":"static native binding only; full registry not imported"}

def build(snapshot,expected_grant_sha,descriptor_path,descriptor_bytes,approved_descriptor_sha):
    """Return exact repository_admission candidate schema, never an approval.

    An approved snapshot and descriptor hash are data supplied by the trusted
    caller, not authentication by this function. Independent admit() must
    re-read the source and approval state before any candidate is considered.
    """
    _checked_snapshot(snapshot,expected_grant_sha)
    item=_descriptor(snapshot,descriptor_path,descriptor_bytes,approved_descriptor_sha)
    _native_binding(item["capability"])
    return {"schema":CANDIDATE,"source_sha":snapshot["source_sha"],"grant_sha":expected_grant_sha,
            "capability":item["capability"],"files":[dict(x) for x in snapshot["files"]],
            "inputs":dict(item["inputs"]),"outputs":dict(item["outputs"]),"mode":"declarative_review_only"}

def proposal(snapshot,expected_grant_sha,descriptor_path,descriptor_bytes,approved_descriptor_sha):
    """Inert review packet; no access to repository or user data beyond pins."""
    c=build(snapshot,expected_grant_sha,descriptor_path,descriptor_bytes,approved_descriptor_sha)
    spec=OPERATIONS[c["capability"]]
    return {"schema":PROPOSAL,"status":"candidate_review_only","candidate":c,"candidate_sha":digest(c),
            "descriptor_pin":{"path":descriptor_path,"sha256":approved_descriptor_sha},
            "native_binding":_native_binding(c["capability"]),
            "limitations":list(spec["limitations"])+[
                "This is a declarative mapping to a fixed benign native operation, not a claim about the repository implementation.",
                "No repository code, instructions, dependency, process, browser, system setting, network or credentials were executed or accessed.",
                "No capability has been registered, published, approved or promoted."],
            "review_tests_required":list(spec["cases"]),
            "proposed_integration_steps":[
                "Recheck the exact stored source grant, source snapshot and descriptor pin.",
                "Review the intended data contract against the existing native capability.",
                "Use an independently approved owned fixture with distinct input/expected-output cases in the admission gate.",
                "Retain only verified review-only evidence; any separate promotion needs explicit approval."],
            "authority":False,"execution":False,"approval":False,"promoted":False}
