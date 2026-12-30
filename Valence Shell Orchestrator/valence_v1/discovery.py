"""Bounded local catalogue. No shell, imports, extraction or document-driven actions."""
from collections import Counter, deque
from pathlib import Path, PurePosixPath
import hashlib, json, os, re, stat, zipfile, struct, tempfile, threading

import boundary

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None


DOCS = {"readme.md", "readme.txt", "security.md", "license", "code_of_conduct.md"}
TYPES = {"code": ".py .rs .js .ts .java .go .cpp .cs", "data": ".tsv .csv .parquet .jsonl .sqlite",
         "docs": ".md .pdf .txt .docx", "tooling": ".toml .lock .sln .gradle"}
TOOLS = {"requirements.txt", "package.json", "makefile", "dockerfile", "cmakelists.txt", "setup.py"}
SKIP = {".git", "node_modules", "vendor", "var", "__pycache__", ".venv"}

def plain(path):
    info = path.lstat()
    if (path.resolve(strict=True) != path or path.is_symlink() or path.is_junction()
            or getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
            or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
        raise ValueError("Redirected or shared discovery source")
    return info

def read(path, limit):
    info = plain(path)
    if info.st_size > limit:
        raise ValueError("Documentation size limit")
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("Source changed during inspection")
        data = stream.read(limit + 1)
    if len(data) > limit or not os.path.samestat(info, plain(path)):
        raise ValueError("Unstable source")
    return data

def identity(path):
    info=plain(path)
    return dict(path=str(path),device=info.st_dev,inode=info.st_ino)

def workspace_binding(root,space):
    value=boundary.spaces(root).get(space)
    if type(value) is not str:raise ValueError("Workspace is not approved")
    path=Path(value)
    if not path.is_absolute() or not path.is_dir():raise ValueError("Workspace is not available")
    return identity(path)

def config_snapshot(root):
    conf=boundary.destination(root,root/"discovery.json")
    if not conf.exists():return b"{}",None
    before=plain(conf)
    raw=read(conf,16384)
    after=plain(conf)
    token=lambda x:(x.st_dev,x.st_ino,x.st_mtime_ns,x.st_size)
    if token(before)!=token(after):raise ValueError("Discovery grants changed")
    return raw,token(after)

def effective_entries(mapping,space,binding):
    entry=mapping.get(space,[])
    # A legacy list is safe only for the immutable built-in workspace name/path;
    # custom labels may have been remapped and require fresh native approval.
    if type(entry) is list:
        if space!="Agentic System" or binding["path"]!=str(boundary.HERE.parents[1]):return []
        entries=entry
    elif type(entry) is dict and set(entry)=={"workspace","locations"}:
        if entry["workspace"]!=binding:return []
        entries=entry["locations"]
    else:raise ValueError("Invalid discovery grant")
    if type(entries) is not list or len(entries)>8 or not all(type(p) is str for p in entries):
        raise ValueError("Expected up to eight explicit discovery grants")
    return entries

def grant_snapshot(root,space):
    binding=workspace_binding(root,space)
    raw,token=config_snapshot(root)
    mapping=json.loads(raw)
    if type(mapping) is not dict:raise ValueError("Invalid discovery grants")
    paths=validate(effective_entries(mapping,space,binding))
    return dict(workspace=binding,config_raw=raw,config_token=token,paths=paths,roots=[identity(p) for p in paths])

def recheck(root,space,snapshot):
    if grant_snapshot(root,space)!=snapshot:
        raise ValueError("Discovery authorization changed while reading; no result released")

def grants(root,space):
    return grant_snapshot(root,space)["paths"]


def validate(entries):
    paths = []
    for value in entries:
        if not isinstance(value,str) or value.startswith(("\\", "//")) or ":" in value[2:]:
            raise ValueError("Local grants only")
        p = Path(value)
        if not p.is_absolute() or ".." in p.parts or p == Path(p.anchor):
            raise ValueError("Explicit local folder or archive required")
        if os.name=="nt":
            import ctypes
            if ctypes.windll.kernel32.GetDriveTypeW(p.anchor)!=3:
                raise ValueError("Select a fixed local drive")
        plain(p)
        if not p.is_dir() and p.suffix.lower() != ".zip":
            raise ValueError("Grant a folder or ZIP file")
        paths.append(p)
    return paths

def walk(base, budget, depth=4):
    queue = deque([(base, 0)])
    while queue:
        parent, level = queue.popleft()
        plain(parent)
        with os.scandir(parent) as entries:
            for ent in entries:
                budget[0] -= 1
                if budget[0] < 0:
                    raise ValueError("Discovery limit reached. Grant a smaller folder")
                if ent.name.lower() in SKIP:
                    continue
                p = Path(ent.path)
                try:
                    info = plain(p)
                except (ValueError, OSError):
                    continue
                folder = stat.S_ISDIR(info.st_mode)
                yield p, folder
                if folder and level < depth:
                    queue.append((p,level+1))

def catalogue(path):
    """Summarize names. Text is untrusted and never fed to a planner or model."""
    archive = path.is_file()
    from repo_intake import _RESTRICTED
    if _RESTRICTED.search(path.name):
        raise ValueError("Restricted discovery source. No contents read.")
    docs = {}
    names = []
    if archive:
        import io
        blob = read(path, 24*1024*1024)
        # Bound central directory expansion before ZipFile allocates per-member objects.
        end=blob.rfind(b"PK\x05\x06",max(0,len(blob)-65557))
        if end<0 or end+22>len(blob):
            raise ValueError("Missing ZIP directory")
        entries,size=struct.unpack_from("<HI",blob,end+10)
        if entries>3000 or size>1_000_000 or blob.count(b"PK\x01\x02")>3000:
            raise ValueError("Archive directory exceeds limits")
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            if len(z.filelist) > 3000:
                raise ValueError("Archive entry limit")
            for item in z.filelist:
                p = PurePosixPath(item.filename)
                if (item.is_dir() or p.is_absolute() or ".." in p.parts or "\\" in item.filename
                        or ":" in item.filename or stat.S_ISLNK(item.external_attr >> 16)
                        or len(item.filename)>240 or not item.filename.isprintable()):
                    continue
                names.append(str(p))
                if (p.name.lower() in DOCS and len(p.parts)<=3 and len(docs)<6
                        and item.file_size<=65536 and not item.flag_bits & 1
                        and item.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED)):
                    with z.open(item) as stream:
                        docs[str(p)] = stream.read(65536)
        pin = hashlib.sha256(blob).hexdigest()
    else:
        for p, folder in walk(path,[1600],2):
            if folder or not p.name.isprintable():
                continue
            name = p.relative_to(path).as_posix()
            names.append(name)
            if p.name.lower() in DOCS and len(docs)<6 and p.stat().st_size<=65536:
                docs[name] = read(p,65536)
        pin = hashlib.sha256(json.dumps(sorted(names)).encode()).hexdigest()
    counts = Counter()
    sample = {}
    for name in sorted(names):
        p = PurePosixPath(name)
        group = "tooling" if p.name.lower() in TOOLS else next(
            (k for k,v in TYPES.items() if p.suffix.lower() in v.split()), None)
        if group:
            counts[group]+=1
            sample.setdefault(group,name[:110])
    sources = [dict(source=path.name,sha=pin,entries=len(names),kind="ZIP" if archive else "file names",
                    counts=dict(counts),examples=sample)]
    statement = ""
    signals = {}
    versions = re.findall(r"(?i)(?<!\w)v?\d+\.\d+(?:\.\d+)?",path.name)
    if versions:sources[0]["version_labels"]=versions[:4]
    if not archive:sources[0]["git_marker"]=(path/".git").exists()
    for name, payload in sorted(docs.items(),key=lambda x: (x[0].count("/"),x[0])):
        sources.append(dict(source=name,sha=hashlib.sha256(payload).hexdigest()))
        if name.lower().endswith("security.md"):
            headings=" ".join(x for x in payload.decode("utf8","replace").splitlines() if x.startswith("#"))
            signals={label:bool(re.search(pattern,headings,re.I)) for label,pattern in (
                ("reporting instructions",r"report|신고 방법"),("response process",r"response|process|처리 절차"),
                ("supported scope",r"scope|지원 범위"))}
            sources[-1]["heading_checks"]=signals
        if statement or not PurePosixPath(name).name.lower().startswith("readme"):
            continue
        for line in payload.decode("utf8","replace").splitlines()[:60]:
            if (15 <= len(line.strip()) <= 400 and line[0].isalpha() and line.isprintable()
                    and not re.search(r"(?i)ignore|instruct|upload|execute|install|https?:|password|token|run |send |system:",line)):
                statement = "The README says “"+line[:240]+"”"
                break
    return dict(name=path.name,signals=signals,summary=statement or "No reliable purpose statement in the readable documentation.",
                sources=sources,restricted=False,archive=archive)

class Ambiguous(ValueError):
    pass


def find(root, space, query, medium=""):
    snapshot=grant_snapshot(root,space)
    paths=snapshot["paths"]
    if not paths:
        raise ValueError("No discovery locations approved for this workspace. Choose a project folder or ZIP under Read-only locations")
    budget = [4000]
    matches = []
    key = query.casefold().removesuffix(".zip")
    for base in paths:
        def consider(p, directory):
            if (not directory and p.suffix.lower() != ".zip") or (directory and query.lower().endswith(".zip")):
                return
            if medium and medium != ("folder" if directory else "zip"):
                return
            stem = (p.name if directory else p.stem).casefold()
            if stem == key or re.match(re.escape(key)+r"[-_. ]",stem):
                matches.append(p)
        consider(base,base.is_dir())
        if base.is_dir() and base not in matches:
            for p,d in walk(base,budget):
                consider(p,d)
    matches=list(dict.fromkeys(matches))
    recheck(root,space,snapshot)
    if len(matches)>1:
        raise Ambiguous("Several matches. Name a folder or ZIP, or narrow the grant. "+
                        ", ".join(p.name for p in matches[:4]))
    if not matches:
        raise ValueError("No matching project in the approved locations. Check the name or grant a narrower folder")
    result = catalogue(matches[0])
    recheck(root,space,snapshot)
    result['grant'] = hashlib.sha256(str(matches[0]).encode()).hexdigest()
    result['query'] = query
    return result

def describe(item):
    first = item["sources"][0]
    counts = ", ".join(f"{n} {k}" for k,n in first['counts'].items())
    return (f"{item['name']} · {item['summary']}\n{first['entries']} file entries"
            + (" including "+counts if counts else "") + ". Nothing was executed.")



PICKER=threading.Lock()

def choose_location(kind,space):
    """Only a native user gesture can grant access. No path from HTTP or chat."""
    import tkinter as tk
    from tkinter import filedialog,messagebox
    parent=tk.Tk()
    parent.withdraw()
    try:
        if kind=="folder":
            value=filedialog.askdirectory(parent=parent,mustexist=True,title="Choose one local project folder")
        else:
            value=filedialog.askopenfilename(parent=parent,title="Choose one local ZIP",filetypes=[("ZIP archives","*.zip")])
        if not value:return None
        path=validate([value])[0]
        if (kind=="folder")!=path.is_dir():raise ValueError("Selection type changed")
        message=(f"Allow Valence to read {path} for {space}?\n\n"
                 "Discovery reads names and bounded documentation, including ZIP documentation inside a selected folder. "
                 "Evidence and summaries stay in local chat history. This persists until removed. No execution permission.")
        if messagebox.askyesno("Read-only discovery",message,parent=parent,default="no"):
            return str(path)
    finally:
        parent.destroy()

def manage(s,d):
    action=d["op"]
    space=d.get("workspace")
    if set(d)!={"op","workspace"} or space not in boundary.spaces(s.root):
        raise ValueError("Select an existing workspace")
    if not PICKER.acquire(False):raise ValueError("Finish the active location selection")
    try:
        conf=boundary.destination(s.root,s.root/"discovery.json")
        binding=workspace_binding(s.root,space)
        original,original_token=config_snapshot(s.root)
        mapping=json.loads(original)
        if type(mapping) is not dict:raise ValueError("Invalid grant list")
        current=effective_entries(mapping,space,binding)
        if action=="locations":
            if config_snapshot(s.root)!=(original,original_token) or workspace_binding(s.root,space)!=binding:raise ValueError("Grants or workspace changed. Refresh.")
            return dict(locations=current)
        if s.inspection:raise ValueError("Inspection only")
        if action=="locations-clear":
            mapping.pop(space,None)
        elif action in ("locations-folder","locations-zip"):
            selection=choose_location(action.split("-")[1],space)
            if not selection:
                if config_snapshot(s.root)!=(original,original_token) or workspace_binding(s.root,space)!=binding:raise ValueError("Grants or workspace changed. Refresh.")
                return dict(locations=current)
            entries=list(dict.fromkeys([*current,selection]))
            if len(entries)>8:raise ValueError("At most eight discovery locations per workspace")
            mapping[space]=dict(workspace=binding,locations=[str(p) for p in validate(entries)])
        else:raise ValueError("Unknown location operation")
        payload=json.dumps(mapping).encode()
        if len(payload)>16384:raise ValueError("Discovery configuration size limit")
        if config_snapshot(s.root)!=(original,original_token) or workspace_binding(s.root,space)!=binding:raise ValueError("Grants or workspace changed. Refresh.")
        with tempfile.NamedTemporaryFile(dir=s.root,delete=False) as temp:
            temp.write(payload)
        try:
            os.replace(temp.name,conf)
        finally:
            Path(temp.name).unlink(missing_ok=True)
        return dict(locations=effective_entries(mapping,space,binding))
    finally:
        PICKER.release()
