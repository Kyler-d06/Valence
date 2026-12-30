"""Owned repository STATIC admission; no repo execution, fetch, install or grant.

Trusted caller must resolve an explicitly approved workspace and persist the
exact grant and independent review digests. Model candidates cannot supply that
authority. Inspect only the selected committed regular files; no raw source is
returned. Pure adapter review is restricted to two existing registered tools.
"""
import hashlib
import types
import json
import ntpath
import os
from pathlib import Path
import re
import stat
import subprocess
import tomllib

HERE=Path(__file__).resolve().parent
CAPS=HERE.parents[1]/"Capabilities"
SOURCE_PINS={
 "registry.py":"0302680dac74d4522c0e865264b886cdcaf3f2fc33f4c90cea0503e93039251c",
 "exact_reasoning.py":"3128a91d9dbb7caf493176f742acbd7956aec3711fd365ac9ffb490377137811",
 "budget_planner.py":"5d778f1589c60e926c5a389da21b337480519d76e953133f261d517810e86a83",
}
CAPABILITIES={
 "reasoning.trace":(dict(initial="int_vector2",matrices="int_matrix2x2_list"),dict(states="int_vector2_list")),
 "experimenter.allocate":(dict(tasks="bounded_task_list",budget="bounded_int"),dict(chosen="task_id_list",cost="bounded_int",value="bounded_int")),
}
GIT=Path("C:/Program Files/Git/cmd/git.exe") if os.name=="nt" else Path("/usr/bin/git")
LICENSES=frozenset(("MIT","Apache-2.0","BSD-2-Clause","BSD-3-Clause","ISC","MPL-2.0"))
LICENSE_FILES=frozenset(("LICENSE","LICENSE.txt","LICENSE.md","COPYING","COPYING.txt","COPYING.md"))
BASE=dict(authority=False,promoted=False,external_calls=0,model_calls=0)
LIMIT=256*1024

def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def sha(b):return hashlib.sha256(b).hexdigest()

def keys(x,n):return type(x) is dict and set(x)==set(n.split())

def match(x,p):return type(x) is str and re.fullmatch(p,x) is not None

def hexsha(x):return match(x,"[a-f0-9]{64}")

def workspace_id(s):return match(s,r"[A-Za-z0-9 _.-]{1,100}") and s.strip()==s and ".." not in s

def plain_stat(p):
    s=p.lstat()
    if stat.S_ISLNK(s.st_mode) or getattr(s,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):
        raise ValueError("Linked or reparse repository path")
    return s

def plain_dir(p):
    if not stat.S_ISDIR(plain_stat(p).st_mode):raise ValueError("Repository directory unavailable")

def root_path(root):
    p=Path(root)
    if not p.is_absolute() or p.resolve(strict=True)!=p:raise ValueError("Noncanonical repository root")
    # No ancestor link/junction redirection; static selected physical folder only.
    for d in (p,*p.parents):plain_dir(d)
    return p

def relpath(name):
    if (not match(name,r"[A-Za-z0-9 _.-]+(?:/[A-Za-z0-9 _.-]+)*") or len(name)>180
        or any(s.startswith(".") or s.endswith((" ",".")) or ntpath.isreserved(s)
               for s in name.split("/"))
        or re.search(r"(?i)(?:^|[/_. -])(?:secrets?|credentials?|passwords?|tokens?|private|id_rsa|api[-_]?key|env)(?:$|[/_. -])",name)):
        raise ValueError("Unsafe or sensitive selected file path")
    if name not in LICENSE_FILES and Path(name).suffix.lower() not in (".md",".txt",".json",".toml",".py",".js",".ts",".csv"):
        raise ValueError("Unsupported selected file type")
    return name

def _identity(s):
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_nlink

def read_plain(root,name,limit=LIMIT):
    # Check every parent before accessing a selected file.
    p=root.joinpath(*name.split("/"))
    for d in p.parents:
        if d==root:break
        plain_dir(d)
    a=plain_stat(p)
    if not stat.S_ISREG(a.st_mode) or a.st_nlink!=1 or a.st_size>limit or p.resolve()!=p:
        raise ValueError("Selected file not a bounded regular file")
    with p.open("rb") as f:
        b=os.fstat(f.fileno())
        if _identity(b)!=_identity(a):raise ValueError("Selected file identity changed")
        raw=f.read(limit+1);c=os.fstat(f.fileno())
    if len(raw)>limit or _identity(b)!=_identity(c) or _identity(a)!=_identity(plain_stat(p)):
        raise ValueError("Selected file changed during read")
    return raw

def git_meta(root):
    g=root/".git"
    plain_dir(g)
    # Reject worktree indirection, alternate stores, promisor/replace paths and
    # metadata links before any fixed local Git query. Bound metadata walk.
    count=0
    def walk_error(exc):raise exc
    for d,dirs,files in os.walk(g,followlinks=False,onerror=walk_error):
        for name in (*dirs,*files):
            count+=1
            if count>12000:raise ValueError("Repository metadata inspection limit")
            p=Path(d)/name;s=plain_stat(p)
            if not (stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode)):
                raise ValueError("Unsupported Git metadata type")
            if name.endswith(".promisor"):raise ValueError("Partial/lazy repository object store")
    for p in ("commondir","gitdir","objects/info/alternates","objects/info/http-alternates","refs/replace"):
        if (g/p).exists():raise ValueError("Git object store or worktree indirection unsupported")
    # Do not let in-repo config include external config or point to another
    # worktree/object store. Fixed no-fetch command args below are still enforced.
    config=read_plain(g,"config",32768).decode("utf-8")
    if re.search(r"(?im)^\s*\[\s*(?:include(?:if)?|extensions)\b|^\s*(?:worktree|promisor|partialclonefilter)\s*=",config):
        raise ValueError("Git configuration indirection unsupported")
    read_plain(g,"HEAD",4096)
    return g

def _git(root,*args):
    """Fixed built-in Git read operations only. No repository shell/hooks."""
    if not GIT.is_absolute() or not GIT.is_file() or GIT.resolve()!=GIT:raise ValueError("Trusted local Git unavailable")
    # Keep the established compiler_repair.git read-only environment discipline
    # but use an absolute Git executable, one bounded command allowlist and
    # explicitly deny protocol access and replace objects.
    allowed=(args==("rev-parse","--verify","HEAD^{commit}") or
             (len(args)==4 and args[:3]==("ls-tree","-r","-lz") and match(args[3],"[a-f0-9]{40}")) or
             (len(args)==3 and args[:2]==("cat-file","blob") and match(args[2],"[a-f0-9]{40}")))
    if not allowed:raise ValueError("Unsupported Git read operation")
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0",
               GIT_NO_LAZY_FETCH="1",GIT_NO_REPLACE_OBJECTS="1",GIT_OPTIONAL_LOCKS="0")
    cmd=[str(GIT),"-c","core.hooksPath="+os.devnull,"-c","core.fsmonitor=false","-c","protocol.allow=never",
         "-c","core.autocrlf=false","--no-pager","--git-dir="+str(root/".git"),"--work-tree="+str(root),*args]
    return subprocess.run(cmd,executable=str(GIT),cwd=root,env=env,timeout=10,check=True,capture_output=True,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout

def _head(root):
    h=_git(root,"rev-parse","--verify","HEAD^{commit}").decode().strip()
    if not match(h,"[a-f0-9]{40}"):raise ValueError("Unsupported repository revision")
    return h

def _tree(root,commit):
    raw=_git(root,"ls-tree","-r","-lz",commit)
    if len(raw)>2*1024*1024:raise ValueError("Repository tree metadata limit")
    out={}
    for row in raw.split(b"\0"):
        if not row:continue
        meta,name=row.split(b"\t",1);mode,kind,oid,size=meta.decode().split()
        name=name.decode("utf-8")
        if mode in ("120000","160000"):raise ValueError("Repository contains symbolic link or submodule")
        if mode not in ("100644","100755") or kind!="blob" or not match(oid,"[a-f0-9]{40}") or not size.isdecimal():
            raise ValueError("Unsupported committed entry")
        if name.casefold() in out:raise ValueError("Case-colliding committed paths")
        out[name.casefold()]=(name,oid,int(size))
    return out

def strict_json(raw):
    def pairs(items):
        o={}
        for k,v in items:
            if k in o:raise ValueError("Duplicate manifest key")
            o[k]=v
        return o
    def bad(_):raise ValueError("Nonfinite manifest value")
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=bad)

def declared_license(blobs):
    rows=[]
    for name,raw in blobs.items():
        if name not in LICENSE_FILES:continue
        text=raw.decode("utf-8-sig")
        ids=re.findall(r"(?im)^\s*SPDX-License-Identifier:\s*([A-Za-z0-9.-]+)\s*$",text)
        if len(ids)==1 and ids[0] in LICENSES and all(
            not line.strip() or re.fullmatch(r"(?i)\s*(?:SPDX-License-Identifier:\s*[A-Za-z0-9.-]+|Copyright\b[^\r\n]{0,160})\s*",line)
            for line in text.splitlines()):
            # A narrow stated SPDX declaration, not legal provenance.
            spdx=ids[0]
        elif (re.search(r"(?im)^\s*MIT License\s*$",text) and
            "Permission is hereby granted, free of charge" in text and
            'THE SOFTWARE IS PROVIDED "AS IS"' in text):spdx="MIT"
        else:return None
        rows.append(dict(path=name,sha256=sha(raw),spdx=spdx))
    if len(rows)!=1:return None
    return rows[0]

def _name(x):
    return x if match(x,r"(?:@[A-Za-z0-9_.-]+/)?[A-Za-z0-9_.-]{1,100}") else None

# Root dependency manifests which must not silently disappear from the approved
# selection. Metadata-only names from the committed tree, never read an
# omitted file. Unsupported formats deliberately hold adapter admission.
ROOT_MANIFESTS=frozenset((
    "pyproject.toml","package.json","requirements.txt","setup.py","setup.cfg",
    "pipfile","pipfile.lock","poetry.lock","pdm.lock","uv.lock","environment.yml","environment.yaml",
    "package-lock.json","npm-shrinkwrap.json","yarn.lock","pnpm-lock.yaml","bun.lock","bun.lockb",
    "cargo.toml","cargo.lock","go.mod","go.sum","gemfile","gemfile.lock","pom.xml",
    "build.gradle","build.gradle.kts","composer.json","composer.lock","deno.json","deno.jsonc",
    "mix.exs","mix.lock","pubspec.yaml","pubspec.lock","packages.config","conanfile.py","conanfile.txt",
    "vcpkg.json","vcpkg-configuration.json","cmakelists.txt","makefile",
))

def root_manifest(name):
    if "/" in name:return False
    low=name.casefold()
    return low in ROOT_MANIFESTS or bool(re.fullmatch(r"requirements[-_.][a-z0-9_.-]+\.txt",low)) or low.endswith((".csproj",".fsproj",".vbproj"))

DEP_NAME=r"[A-Za-z0-9_.-]+"
PY_DEP=rf"{DEP_NAME}(?:\[[A-Za-z0-9_,.-]+\])?(?:\s*[<>=!~]+\s*[A-Za-z0-9.*+.-]+)?"
JS_VERSION=r"[0-9vV.xX*~^<>= |+-]{1,80}|latest"

def py_deps(values):
    if type(values) is not list or len(values)>64:
        raise ValueError("Unsupported dependency list")
    result=[]
    for v in values:
        if not match(v,PY_DEP):raise ValueError("Unsupported dependency declaration")
        result.append(re.match(DEP_NAME,v)[0])
    return result

def unknown_dependency_fields(doc,path=(),allowed=()):
    """Reject unsupported nested dependency-bearing declarations conservatively.
    The allowed paths are parsed separately with finite schemas; no values at
    those paths are interpreted as commands or dependency sources.
    """
    if type(doc) is dict:
        for k,val in doc.items():
            if type(k) is not str:raise ValueError("Invalid manifest key")
            here=(*path,k)
            if here in allowed:continue
            compact=re.sub(r"[^a-z]","",k.casefold())
            if (("dependenc" in compact or "requirement" in compact or
                 compact in ("requires","dynamic","workspaces","overrides","resolutions","backendpath","buildsystem","bundled","bundle","dependencygroups")
                 or (here[0]=="tool" and compact in ("source","sources","index","indexes","registry","registries","repository","repositories","package","packages"))
                 or here[0] in ("pnpm","yarn","npm"))
                and here not in allowed):
                raise ValueError("Unsupported dependency-bearing manifest field")
            unknown_dependency_fields(val,here,allowed)
    elif type(doc) is list:
        for val in doc:unknown_dependency_fields(val,path,allowed)

def manifest_metadata(blobs,tracked=()):
    manifests=[]
    for path,raw in blobs.items():
        if not root_manifest(path):continue
        low=path.casefold()
        row=dict(path=path,name=None,dependencies=[],status="static_metadata_only")
        try:
            if low=="pyproject.toml":
                doc=tomllib.loads(raw.decode("utf-8"))
                project=doc.get("project",{})
                if type(project) is not dict:raise ValueError("Unsupported project table")
                row["name"]=_name(project.get("name"))
                if "dynamic" in project and project["dynamic"]!=[]:
                    raise ValueError("Dynamic project metadata not statically established")
                row["dependencies"].extend(py_deps(project.get("dependencies",[])))
                optional=project.get("optional-dependencies",{})
                if type(optional) is not dict or not all(_name(k) is not None for k in optional):
                    raise ValueError("Unsupported optional dependency groups")
                for group in optional.values():row["dependencies"].extend(py_deps(group))
                build=doc.get("build-system",{})
                if (type(build) is not dict or not set(build)<={"requires","build-backend"}
                    or ("build-backend" in build and not match(build["build-backend"],r"[A-Za-z0-9_.:]{1,100}"))):
                    raise ValueError("Unsupported build-system metadata")
                if "build-system" in doc and "requires" not in build:raise ValueError("Missing build requirements")
                row["dependencies"].extend(py_deps(build.get("requires",[])))
                unknown_dependency_fields(doc,allowed=(
                    ("project","dependencies"),("project","optional-dependencies"),
                    ("project","dynamic"),("project","requires-python"),("build-system",)))
            elif low=="package.json":
                doc=strict_json(raw)
                if type(doc) is not dict:raise ValueError("Invalid package manifest")
                row["name"]=_name(doc.get("name"))
                groups=("dependencies","devDependencies","optionalDependencies","peerDependencies")
                for k in groups:
                    deps=doc.get(k,{})
                    if (type(deps) is not dict or not all(_name(x) is not None for x in deps)
                        or not all(match(v,JS_VERSION) for v in deps.values())):
                        raise ValueError("Unsupported dependency names or source declarations")
                    row["dependencies"].extend(deps)
                # Bundled/peer overrides/workspaces/manager-specific nested
                # dependency fields are not covered by this simple policy.
                unknown_dependency_fields(doc,allowed=tuple((k,) for k in groups))
            elif low=="requirements.txt" or re.fullmatch(r"requirements[-_.][a-z0-9_.-]+\.txt",low):
                for line in raw.decode("utf-8").splitlines():
                    line=line.strip()
                    if not line or line.startswith("#"):continue
                    if not re.fullmatch(PY_DEP,line):raise ValueError("Unsupported dependency directive")
                    row["dependencies"].append(re.match(DEP_NAME,line)[0])
            else:raise ValueError("Unsupported dependency manifest type")
            if len(row["dependencies"])>64:raise ValueError("Dependency metadata limit")
            row["dependencies"]=sorted(set(row["dependencies"]))
        except (ValueError,TypeError,KeyError,AttributeError,UnicodeError,RecursionError):
            row=dict(path=path,name=None,dependencies=[],status="unsupported_manifest_held")
        manifests.append(row)
    for path in sorted(set(tracked)-set(blobs)):
        if root_manifest(path):
            manifests.append(dict(path=path,name=None,dependencies=[],status="unapproved_manifest_held"))
    return dict(manifests=sorted(manifests,key=lambda x:x["path"]),
                entrypoint_candidates=sorted(set(blobs)&{"main.py","app.py","index.js","main.js","index.ts","main.ts"}))

def inspect(repo_root,workspace,paths,*,expected_commit=None):
    """Read static metadata from trusted user-selected bounded scope (no grant)."""
    try:
        root=root_path(repo_root)
        if not workspace_id(workspace) or type(paths) is not list or not 1<=len(paths)<=32 or not all(type(x) is str for x in paths):
            raise ValueError("Explicit selected file scope required")
        names=sorted(relpath(x) for x in paths)
        if len({x.casefold() for x in names})!=len(names):raise ValueError("Duplicate selected file")
        if expected_commit is not None and not match(expected_commit,"[a-f0-9]{40}"):
            raise ValueError("Invalid expected repository revision")
        git_meta(root);commit=_head(root)
        if expected_commit is not None and commit!=expected_commit:
            raise ValueError("Repository revision differs from approved selection")
        tree=_tree(root,commit);blobs={};total=0
        for name in names:
            entry=tree.get(name.casefold())
            if not entry or entry[0]!=name or entry[2]>LIMIT:raise ValueError("Selected file not bounded committed entry")
            total+=entry[2]
            if total>2*1024*1024:raise ValueError("Selected repository source budget exceeded")
            # A caller-bound commit is checked before each approved content
            # boundary, not just after an already-stale read. This remains a
            # sampled guard, not an OS-enforced immutable filesystem snapshot.
            if expected_commit is not None and _head(root)!=commit:
                raise ValueError("Repository revision changed before selected file read")
            disk=read_plain(root,name)
            if expected_commit is not None and _head(root)!=commit:
                raise ValueError("Repository revision changed before committed blob read")
            committed=_git(root,"cat-file","blob",entry[1])
            if len(committed)!=entry[2] or disk!=committed:raise ValueError("Selected file differs from committed bytes")
            blobs[name]=disk
        if _head(root)!=commit:raise ValueError("Repository revision changed")
        # Second pass current bytes and selected metadata. This is a sampled
        # recheck, not OS-enforced immutable snapshots or license legal advice.
        git_meta(root)
        for k,v in blobs.items():
            if expected_commit is not None and _head(root)!=commit:
                raise ValueError("Repository revision changed before source recheck")
            if read_plain(root,k)!=v:
                raise ValueError("Selected source changed")
        if _head(root)!=commit:
            raise ValueError("Selected source changed")
        source=dict(workspace=workspace,root=str(root),commit=commit,
                    files=[dict(path=k,sha256=sha(v)) for k,v in blobs.items()],
                    license=declared_license(blobs))
        return dict(BASE,schema="repository-inspection/1",status="review_only",**source,
                    source_sha=digest(source),metadata=manifest_metadata(blobs,[entry[0] for entry in tree.values()]))
    except (ValueError,TypeError,KeyError,IndexError,UnicodeError,OSError,subprocess.SubprocessError,RecursionError) as e:
        return dict(BASE,status="held",reason=str(e) if isinstance(e,ValueError) else "Static repository scope unavailable")

def snapshot(repo_root,grant,expected_grant_sha):
    """Exact prior operator-approved grant digest; never creates permissions."""
    try:
        if (not keys(grant,"schema workspace root commit files license scope approved") or
            grant["schema"]!="repository-source-grant/1" or grant["scope"]!="static_read_only"
            or grant["approved"] is not True or not hexsha(expected_grant_sha)
            or digest(grant)!=expected_grant_sha or str(root_path(repo_root))!=grant["root"]
            or not match(grant["commit"],"[a-f0-9]{40}")
            or type(grant["files"]) is not list or not 1<=len(grant["files"])<=32
            or not all(keys(x,"path sha256") and hexsha(x["sha256"]) for x in grant["files"])
            or not keys(grant["license"],"path sha256 spdx") or grant["license"]["spdx"] not in LICENSES):
            raise ValueError("No exact trusted repository source approval")
        r=inspect(repo_root,grant["workspace"],[x["path"] for x in grant["files"]],expected_commit=grant["commit"])
        if r["status"]!="review_only":return r
        source={k:r[k] for k in ("workspace","root","commit","files","license")}
        if any(grant[k]!=source[k] for k in source) or r["license"] is None:
            raise ValueError("Repository source, revision or declared license drift")
        return dict(r,grant_sha=expected_grant_sha,approved=True)
    except (ValueError,TypeError,KeyError,OSError,RecursionError) as e:
        return dict(BASE,status="held",reason=str(e) if isinstance(e,ValueError) else "Repository source approval unavailable")

def describe(repo_root,grant,expected_grant_sha):
    return snapshot(repo_root,grant,expected_grant_sha)

def _modules():
    """Fixed reviewed source modules; never import broad registry or project."""
    for f,pin in SOURCE_PINS.items():
        if sha(read_plain(CAPS,f,LIMIT))!=pin:raise ValueError("Reviewed capability source changed")
    # Registry source is pinned above; these exact reviewed implementations
    # supply the registered pure execute/independent verify operations.
    mods=[]
    for f in ("exact_reasoning.py","budget_planner.py"):
        path=CAPS/f
        raw=read_plain(CAPS,f,LIMIT)
        if sha(raw)!=SOURCE_PINS[f]:raise ValueError("Reviewed implementation changed before load")
        mod=types.ModuleType("_valence_repo_review_"+path.stem)
        mod.__file__=str(path)
        # Execute only exact fixed bundled reviewed source bytes, never target
        # repository code, descriptor strings, or cached bytecode.
        exec(compile(raw,str(path),"exec",dont_inherit=True),mod.__dict__)
        if sha(read_plain(CAPS,f,LIMIT))!=SOURCE_PINS[f]:raise ValueError("Reviewed implementation changed")
        mods.append(mod)
    return mods

def candidate_check(s,c):
    if (s.get("status")!="review_only" or s.get("approved") is not True
        or not keys(c,"schema source_sha grant_sha capability files inputs outputs mode")
        or c["schema"]!="repository-adapter-candidate/1" or c["mode"]!="declarative_review_only"
        or c["source_sha"]!=s["source_sha"] or c["grant_sha"]!=s["grant_sha"]
        or c["files"]!=s["files"] or type(c["capability"]) is not str or c["capability"] not in CAPABILITIES):
        raise ValueError("Declarative candidate source or capability mismatch")
    expected=CAPABILITIES[c["capability"]]
    if (c["inputs"],c["outputs"])!=expected:raise ValueError("Candidate typed input/output contract differs from reviewed registered tool")
    return True


def descriptor_check(root,s,c):
    """Require independently re-read exact approved inert descriptor bytes.
    A model cannot turn arbitrary README/code or repository instructions into
    a capability claim. Only the fixed declared safe mapping is admissible.
    """
    selected=[x for x in s["files"] if x["path"] in ("adapter.json","valence-adapter.json")]
    if len(selected)!=1:raise ValueError("Exactly one approved adapter descriptor required")
    row=selected[0];raw=read_plain(root_path(root),row["path"])
    if sha(raw)!=row["sha256"]:raise ValueError("Approved adapter descriptor changed")
    d=strict_json(raw)
    if (not keys(d,"schema capability inputs outputs") or d["schema"]!="repository-adapter-descriptor/1"
        or any(d[k]!=c[k] for k in ("capability","inputs","outputs"))):
        raise ValueError("Approved adapter descriptor does not match the candidate")
    return dict(path=row["path"],sha256=row["sha256"])

def _execute(tool,params,expected,mods):
    x,b=mods
    if tool=="reasoning.trace":
        if not keys(params,"initial matrices") or not keys(expected,"states"):raise ValueError("Trace contract mismatch")
        got=dict(states=x.trace(params["initial"],params["matrices"]))
        verified=x.verify_trace(params["initial"],params["matrices"],got["states"])
    elif tool=="experimenter.allocate":
        if not keys(params,"tasks budget") or not keys(expected,"chosen cost value"):raise ValueError("Allocation contract mismatch")
        # Only harmless fixture identifiers, no arbitrary path/network/command strings.
        if type(params["tasks"]) is not list or any(not keys(t,"id cost value") or not match(t["id"],r"[A-Za-z][A-Za-z0-9_]{0,31}") for t in params["tasks"]):
            raise ValueError("Unsafe allocation input identifiers")
        got=b.optimize(params["tasks"],params["budget"])
        verified=b.verify(params["tasks"],params["budget"],got)
    else:raise ValueError("Unsupported registered pure capability")
    if verified is not True or digest(got)!=digest(expected):raise ValueError("Independent expected result or registered verifier disagrees")
    return got

def admit(repo_root,grant,expected_grant_sha,candidate,review,expected_review_sha):
    """Review-only adapter evidence using exact independent pinned assertions.
    The target repository is never interpreted or executed; this only proves
    mapping to an existing trusted pure registry implementation.
    """
    try:
        s=snapshot(repo_root,grant,expected_grant_sha)
        if s["status"]!="review_only":return s
        if any(m["status"]!="static_metadata_only" for m in s["metadata"]["manifests"]):
            raise ValueError("Unsupported or unapproved dependency manifest; review before adapter admission")
        candidate_check(s,candidate)
        descriptor=descriptor_check(repo_root,s,candidate)
        ch=digest(candidate)
        if (not keys(review,"schema candidate_sha source_sha reviewer independent cases authority")
            or review["schema"]!="repository-adapter-review/1" or review["candidate_sha"]!=ch
            or review["source_sha"]!=s["source_sha"] or not match(review["reviewer"],r"[A-Za-z0-9_.-]{1,64}")
            or review["independent"] is not True or review["authority"] is not False
            or not hexsha(expected_review_sha) or digest(review)!=expected_review_sha
            or type(review["cases"]) is not list or not 3<=len(review["cases"])<=16):
            raise ValueError("No exact pinned independent adapter assertions")
        mods=_modules();ids=set();inputs=set();receipts=[]
        for case in review["cases"]:
            if not keys(case,"id inputs expected") or not match(case["id"],r"[A-Za-z0-9_-]{1,40}") or case["id"] in ids:
                raise ValueError("Duplicate or malformed independent assertion")
            inp=digest(case["inputs"])
            if inp in inputs:raise ValueError("Duplicate independent test input")
            ids.add(case["id"]);inputs.add(inp)
            got=_execute(candidate["capability"],case["inputs"],case["expected"],mods)
            receipts.append(dict(id=case["id"],input_sha=inp,expected_sha=digest(case["expected"]),result_sha=digest(got),independent_verified=True))
        if snapshot(repo_root,grant,expected_grant_sha).get("source_sha")!=s["source_sha"]:
            raise ValueError("Source changed before review receipt")
        return dict(BASE,status="verified_review_only",candidate_sha=ch,source_sha=s["source_sha"],
                    grant_sha=expected_grant_sha,review_sha=expected_review_sha,capability=candidate["capability"],
                    case_count=len(receipts),receipts=receipts,descriptor=descriptor,registry_source_pins=dict(SOURCE_PINS),
                    scope="existing_pure_tool_mapping_only_not_repository_behavior")
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,OSError,RecursionError,AttributeError) as e:
        return dict(BASE,status="held",reason=str(e) if isinstance(e,ValueError) else "Repository adapter review unavailable")




