"""Read-only repository onboarding front door.

Only explicitly selected existing workspace grants and a small fixed set of
committed metadata candidates are considered. A GitHub descriptor is supplied
by the user; it never resolves, fetches, clones or authenticates. No report
creates a library capability, adapter, approval, scheduler plan or job.
"""
import hashlib
import json
import re
import stat
import subprocess
from pathlib import Path
import boundary
import discovery

SCHEMA="repository-onboarding-preview/1"
PURPOSES=("data-analysis","calculation","documentation","education","local-utility","workflow")
LICENSES=("MIT","Apache-2.0","BSD-2-Clause","BSD-3-Clause","ISC","MPL-2.0","GPL-3.0-only","LGPL-3.0-only","Unlicense","CC0-1.0","unknown")
FILES=("README.md","README.txt","LICENSE","LICENSE.txt","LICENSE.md","COPYING","COPYING.txt","COPYING.md",
       "pyproject.toml","requirements.txt","package.json","Cargo.toml",
       "main.py","app.py","__main__.py","index.js","index.ts","main.js","main.ts","adapter.json","valence-adapter.json")
MANIFESTS={"pyproject.toml","requirements.txt","package.json","Cargo.toml"}
ENTRYPOINTS={"main.py","app.py","__main__.py","index.js","index.ts","main.js","main.ts"}
DESCRIPTORS={"adapter.json","valence-adapter.json"}
_HASH=re.compile(r"[0-9a-f]{64}")
_COMMIT=re.compile(r"[0-9a-f]{40}")
_SLUG=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}/[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
_LABEL=re.compile(r"[A-Za-z0-9][A-Za-z0-9_ .-]{0,79}")
_DEP=re.compile(r"[A-Za-z0-9@][A-Za-z0-9@/_.-]{0,79}")
_RESTRICTED=re.compile(r"(?i)(?:^|[^A-Za-z0-9])(?:artex|malware|exploit\w*|phishing|ransomware|keylogger|credential\w*|botnet|offensive|pentest\w*|recon\w*|red[-_ ]?team|weapon\w*|payload\w*)(?:$|[^A-Za-z0-9])")
_LOCAL=re.compile(r"(?i)(?:preview|review|inspect|prepare) (?:the )?(?:(?:selected |approved )?(?:local )?(?:repository|repo) (?:onboarding|integration)(?: (?:metadata|preview|plan))?|(?:onboarding|integration) (?:of|for) (?:the )?(?:selected|approved) (?:local )?(?:repository|repo))(?: for (data-analysis|calculation|documentation|education|local-utility|workflow))?")
_GITHUB=re.compile(r"(?is)preview github (?:repository )?(?:onboarding|integration) (\{.*\})")


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()).hexdigest()


def _unique(rows):
    value={}
    for key,item in rows:
        if key in value:raise ValueError("Duplicate descriptor field")
        value[key]=item
    return value


def _json(raw):
    return json.loads(raw,object_pairs_hook=_unique,parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Invalid numeric constant")))


def intent(text):
    """Exact review intent or a bounded hold; never treat generic work as approval."""
    if type(text) is not str or not 1<=len(text)<=5000:return None
    stripped=text.strip().removesuffix("?").removesuffix(".").strip()
    if m:=_LOCAL.fullmatch(stripped):
        return {"kind":"local","purpose":m[1].lower() if m[1] else None}
    if m:=_GITHUB.fullmatch(stripped):
        try:
            if len(m[1].encode())>1024:raise ValueError("Descriptor size")
            d=_json(m[1])
            if (type(d) is not dict or set(d)!={"repository","commit","license","purpose"}
                    or type(d["repository"]) is not str or not _SLUG.fullmatch(d["repository"])
                    or any(x in (".","..") or x.endswith((".","-")) for x in d["repository"].split("/"))
                    or _RESTRICTED.search(d["repository"]) or d["purpose"] not in PURPOSES
                    or d["license"] not in LICENSES
                    or (d["commit"] is not None and (type(d["commit"]) is not str or not _COMMIT.fullmatch(d["commit"])))):
                raise ValueError("Descriptor fields")
            return {"kind":"github","descriptor":d}
        except (ValueError,TypeError,KeyError,UnicodeError):
            return {"kind":"held"}
    # Broad requests to install/integrate/onboard repositories are not a
    # license to fetch or execute. Leave existing registered code/records
    # syntax and ordinary repo-map questions to their existing routes.
    if (not stripped.lower().startswith(("engineer {","workflow ","search ","find evidence "))
            and re.search(r"(?i)\b(?:github|repo|repository|repositories)\b",stripped)
            and re.search(r"(?i)\b(?:onboard\w*|integrat\w*|adapter\w*|clone\w*|install\w*)\b",stripped)):
        return {"kind":"held"}
    return None


def held(reason="Choose an explicitly registered local repository workspace and one read-only onboarding preview."):
    return dict(schema=SCHEMA,status="held",answer=reason+" Nothing fetched, installed, imported, registered, executed or started.",
                authority=False,job=None,model_calls=0,external_calls=0,promoted=False)


def _scope(ledger_root,workspace):
    # Do not treat the default broad built-in workspace as explicit selection.
    # Existing user-approved custom workspace mapping only; no grant writes.
    if (type(workspace) is not str or workspace=="Agentic System" or not workspace
            or len(workspace)>260 or _RESTRICTED.search(workspace)):
        raise ValueError("Select an explicit approved benign repository workspace")
    ledger_root=Path(ledger_root)
    config=boundary.destination(ledger_root,ledger_root/"workspaces.json")
    if not config.is_file():raise ValueError("No existing workspace authorization")
    before=discovery.plain(config)
    raw=discovery.read(config,32768)
    after=discovery.plain(config)
    token=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns)
    if token(before)!=token(after):raise ValueError("Workspace grants changed")
    mapping=_json(raw.decode("utf-8-sig"))
    if type(mapping) is not dict or type(mapping.get(workspace)) is not str:
        raise ValueError("Selected workspace not registered")
    binding=discovery.workspace_binding(ledger_root,workspace)
    if binding.get("path")!=mapping[workspace]:raise ValueError("Workspace mapping changed")
    path=Path(binding["path"])
    if (not path.is_absolute() or str(path).startswith(("\\\\","//")) or _RESTRICTED.search(str(path))
            or path==Path(path.anchor) or not path.is_dir()):
        raise ValueError("Not an approved benign repository root")
    # No redirected .git folder/worktree indirection. Admission separately
    # checks Git object scope, committed snapshot and exact source bytes.
    gitdir=path/".git"
    if not stat.S_ISDIR(discovery.plain(gitdir).st_mode):raise ValueError("Select a standalone Git repository")
    if token(discovery.plain(config))!=token(after):raise ValueError("Workspace grant changed")
    scope_id=digest([workspace,binding,hashlib.sha256(raw).hexdigest(),token(after)])
    return path,scope_id


def _candidate_paths(repo):
    rows=[]
    for name in FILES:
        path=repo/name
        try:path.lstat()
        except FileNotFoundError:continue
        info=discovery.plain(path)
        if not stat.S_ISREG(info.st_mode):raise ValueError("A fixed metadata candidate is not a regular file")
        if info.st_size>262144:raise ValueError("Metadata candidate exceeds the bounded size")
        rows.append(name)
    if not rows:raise ValueError("No fixed metadata candidates are present")
    return rows


def _safe_report(snapshot,scope,paths,purpose):
    keys={"schema","workspace","root","commit","files","license","source_sha","status","metadata","authority","external_calls","model_calls","promoted"}
    if (type(snapshot) is not dict or set(snapshot)!=keys or snapshot.get("schema")!="repository-inspection/1"
            or snapshot.get("status")!="review_only" or snapshot.get("workspace")!=scope
            or snapshot.get("authority") is not False or snapshot.get("promoted") is not False
            or type(snapshot.get("external_calls")) is not int or snapshot["external_calls"]!=0
            or type(snapshot.get("model_calls")) is not int or snapshot["model_calls"]!=0
            or type(snapshot.get("commit")) is not str or not _COMMIT.fullmatch(snapshot["commit"])
            or type(snapshot.get("source_sha")) is not str or not _HASH.fullmatch(snapshot["source_sha"])
            or type(snapshot.get("files")) is not list or not 1<=len(snapshot["files"])<=len(FILES)
            or type(snapshot.get("metadata")) is not dict):
        raise ValueError("Unbound source inspection")
    files=[]
    for row in snapshot["files"]:
        if (type(row) is not dict or set(row)!={"path","sha256"} or row["path"] not in paths
                or type(row["sha256"]) is not str or not _HASH.fullmatch(row["sha256"])):
            raise ValueError("Unexpected source path or digest")
        files.append({"path":row["path"],"sha256":row["sha256"]})
    if len({x["path"] for x in files})!=len(files) or set(x["path"] for x in files)!=set(paths):
        raise ValueError("Metadata candidate set changed")
    license=snapshot["license"]
    if license is not None:
        if (type(license) is not dict or set(license)!={"path","sha256","spdx"}
                or license["spdx"] not in LICENSES or license["spdx"]=="unknown"
                or {"path":license["path"],"sha256":license["sha256"]} not in files):
            raise ValueError("Unknown or unbound license metadata")
        license=dict(license)
    expected_source=digest({key:snapshot[key] for key in ("workspace","root","commit","files","license")})
    if snapshot["source_sha"]!=expected_source:raise ValueError("Source receipt digest mismatch")
    metadata=snapshot["metadata"]
    if set(metadata)!={"manifests","entrypoint_candidates"} or type(metadata["manifests"]) is not list or type(metadata["entrypoint_candidates"]) is not list:
        raise ValueError("Unbounded source metadata")
    manifests=[]
    for row in metadata["manifests"]:
        if (type(row) is not dict or set(row)!={"path","name","dependencies","status"}
                or row["path"] not in MANIFESTS or row["path"] not in paths
                or row["name"] is not None and (type(row["name"]) is not str or not _DEP.fullmatch(row["name"]) or _RESTRICTED.search(row["name"]))
                or type(row["dependencies"]) is not list or len(row["dependencies"])>64
                or any(type(x) is not str or not _DEP.fullmatch(x) or _RESTRICTED.search(x) for x in row["dependencies"])
                or row["status"] not in ("static_metadata_only","unsupported_manifest_held")):
            raise ValueError("Unsupported manifest metadata")
        manifests.append(dict(row))
    candidates=metadata["entrypoint_candidates"]
    if (any(type(x) is not str or x not in paths or x not in ENTRYPOINTS for x in candidates)
            or len(set(candidates))!=len(candidates)):
        raise ValueError("Unsupported entrypoint candidate")
    missing=[]
    if not purpose:missing.append("State one benign intended use from the supported purpose list.")
    if license is None:missing.append("A recognized source-bound license declaration is missing; review the exact license separately.")
    if not manifests:missing.append("No supported package or dependency manifest was found in the fixed root candidates.")
    if any(row["status"]!="static_metadata_only" for row in manifests):missing.append("A manifest contains unsupported declarations; review them separately without installing dependencies.")
    if not candidates:missing.append("No fixed entrypoint candidate found; specify a reviewed, benign interface contract.")
    descriptors=[row for row in files if row["path"] in DESCRIPTORS]
    if not descriptors:missing.append("No fixed declarative adapter descriptor candidate found; provide one after review.")
    elif len(descriptors)>1:missing.append("Multiple descriptor candidates exist; choose one exact separately approved descriptor.")
    else:missing.append("A descriptor filename and digest are present only. Its contents and mapping are not validated; exact separate source approval is required.")
    # All integration is intentionally held until independent review/approval
    # and a matching existing typed capability. Never invent an adapter.
    missing.extend(("Review the exact committed source and license with the owner.",
                    "Choose a registered, pure typed capability; supply a bounded input/output contract and independent synthetic acceptance examples.",
                    "Only a separately reviewed admission may propose a declarative adapter. No automatic integration or promotion here."))
    return dict(schema=SCHEMA,status="review_only",source_sha=snapshot["source_sha"],commit=snapshot["commit"],
                workspace_sha=scope,purpose=purpose,files=files,license=license,manifests=manifests,
                entrypoint_candidates=list(candidates),descriptor_candidates=descriptors,requirements=missing,
                authority=False,job=None,model_calls=0,external_calls=0,promoted=False)


def local(ledger_root,workspace,purpose=None):
    if purpose not in PURPOSES:
        return held("Choose a benign purpose first: "+", ".join(PURPOSES)+". Example: Preview repository onboarding for local-utility.")
    try:
        repo,scope=_scope(ledger_root,workspace)
        paths=_candidate_paths(repo)
        import repository_admission
        snapshot=repository_admission.inspect(repo,scope,paths)
        if type(snapshot) is not dict or snapshot.get("root")!=str(repo):raise ValueError("Source root mismatch")
        report=_safe_report(snapshot,scope,paths,purpose)
        # Recheck same authorization, current root identity, committed source
        # and candidate set before returning any metadata. No caller-grant.
        if _scope(ledger_root,workspace)!=(repo,scope) or _candidate_paths(repo)!=paths:
            raise ValueError("Repository scope changed")
        again=repository_admission.inspect(repo,scope,paths)
        if again!=snapshot or _scope(ledger_root,workspace)!=(repo,scope):
            raise ValueError("Repository or grant changed during review")
        return report
    except (ImportError,ValueError,KeyError,TypeError,OSError,RuntimeError,TimeoutError,UnicodeError,subprocess.SubprocessError):
        return held("The selected repository, exact committed metadata, scope or licence could not be safely bound. Review the existing workspace and committed metadata first.")


def github(descriptor):
    # Input was exactly parsed by intent; reparse to reject untrusted direct
    # calls, arbitrary URLs/credentials and added fields.
    try:
        check=intent("Preview GitHub onboarding "+json.dumps(descriptor,ensure_ascii=True))
        if check!={"kind":"github","descriptor":descriptor}:return held("Use the exact typed GitHub descriptor.")
    except (ValueError,TypeError):return held("Use the exact typed GitHub descriptor.")
    return dict(schema=SCHEMA,status="descriptor_only",descriptor=dict(descriptor),
                descriptor_sha=digest(descriptor),requirements=[
                    "This repository identity, revision and license are user-supplied claims only; no repository was accessed.",
                    "Provide an existing explicitly approved local standalone checkout, exact commit and recognized license for static review.",
                    "No external source, adapter registration or execution is authorized by this descriptor."],
                authority=False,job=None,model_calls=0,external_calls=0,promoted=False)


def render(report):
    if report["status"]=="held":return report["answer"]
    if report["status"]=="descriptor_only":
        d=report["descriptor"]
        lines=["GitHub onboarding descriptor (unverified; no access): "+d["repository"],
               "Commit: "+(d["commit"] or "not supplied"),"License claim: "+d["license"],"Intended use: "+d["purpose"]]
    else:
        lines=["Read-only repository onboarding review. Exact committed metadata only; no code was imported or run.",
               "Commit: "+report["commit"],"Source receipt: "+report["source_sha"],
               "Declared license: "+(report["license"]["spdx"] if report["license"] else "unknown"),
               "Fixed root metadata (SHA-256 prefixes):"]
        lines.extend(x["path"]+" "+x["sha256"][:12] for x in report["files"])
        lines.append("Manifest declarations (not installed or verified dependencies):")
        for m in report["manifests"]:
            lines.append(m["path"]+": "+(m["name"] or "unnamed")+"; "+str(len(m["dependencies"]))+" declared dependencies")
        lines.append("Entrypoint candidates (filenames only): "+(", ".join(report["entrypoint_candidates"]) or "none"))
        lines.append("Adapter descriptor candidates (filenames and hashes only, not functional or admitted): "+
                     (", ".join(x["path"]+" "+x["sha256"][:12] for x in report["descriptor_candidates"]) or "none"))
    lines.append("Requirements before any integration:")
    lines.extend("- "+item for item in report["requirements"])
    lines.append("No job, grant, installation, network access, adapter activation or promotion.")
    return "\n".join(lines)
