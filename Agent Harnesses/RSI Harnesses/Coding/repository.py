"""RSI Coding. Bounded source index, cross-module diagnostics and detached edits."""
import ast, difflib, hashlib, re, tempfile, warnings, ntpath
from pathlib import Path
from compiler_repair import git

def sha(b):return hashlib.sha256(b).hexdigest()

def validate(name):
    if (not re.fullmatch(r"[\w .-]+(?:/[\w .-]+)*\.py",name) or len(name)>180 or
        any(s.startswith(".") or s.endswith((" ",".")) or ntpath.isreserved(s)
            for s in name.split("/"))):raise ValueError("Unsafe module path")

def read(repo,rev):
    # Read committed blobs only. Never invoke repository filters, import or run tests from the target.
    if not re.fullmatch("[a-f0-9]{40,64}",rev):raise ValueError("Revision")
    paths=[]
    total=0
    for line in git(repo,"ls-tree","-rlz",rev).split(b"\0"):
        if not line.endswith(b".py"):continue
        meta,name=line.split(b"\t",1)
        mode,kind,h,size=meta.split()
        if mode not in (b"100644",b"100755"):continue
        name=name.decode()
        validate(name)
        total+=int(size)
        paths.append((name,h))
    if not paths or len(paths)>1200 or total>12_000_000:raise ValueError("Select 1–1200 Python files, up to 12 MB")
    import subprocess,os
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull)
    buf=subprocess.run(["git","-c","core.fsmonitor=false","cat-file","--batch"],cwd=repo,env=env,
        input=b"".join(h+b"\n" for _,h in paths),capture_output=True,check=True,timeout=25,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout
    result={}
    pos=0
    for name,h in paths:
        end=buf.index(b"\n",pos)
        obj,kind,n=buf[pos:end].split()
        if h!=obj or kind!=b"blob":raise ValueError("Unexpected object")
        result[name]=buf[end+1:end+1+int(n)]
        pos=end+2+int(n)
    return result

def parse(data):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(data.decode("utf8"))

def module(path):return path[:-3].replace("/",".").removesuffix(".__init__")

def resolve(source,node,modules):
    name=node.module or ""
    if node.level:
        prefix=source[:-3].replace("/",".").split(".")[:-node.level]
        name=".".join([*prefix,name]).rstrip(".")
    if name in modules:return modules[name]
    options=[path for key,path in modules.items() if key.endswith("."+name)]
    if len(options)==1:return options[0]

def index(files,query=""):
    trees={}
    skipped=[]
    symbols={}
    modules={module(p):p for p in files}
    terms=set(re.findall(r"\w{3,}",query.lower()))
    ranked=[]
    for path,data in files.items():
        try:tree=parse(data)
        except (SyntaxError,UnicodeError,ValueError,RecursionError):
            skipped.append(path)
            continue
        trees[path]=tree
        symbols[path]={n.name:n.lineno for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))}
        words=set(re.findall(r"\w+",(path+" "+" ".join(symbols[path])).lower()))
        ranked.append((-len(terms&words),path))
    edges=[]
    issues=[]
    for path,tree in trees.items():
        used={n.id for n in ast.walk(tree) if isinstance(n,ast.Name) and isinstance(n.ctx,ast.Load)}
        for node in ast.walk(tree):
            if isinstance(node,ast.Import):
                for a in node.names:
                    if a.name in modules:edges.append([path,modules[a.name]])
            if not isinstance(node,ast.ImportFrom) or not node.module:continue
            target=resolve(path,node,modules)
            if target not in trees:continue
            edges.append([path,target])
            defs=symbols[target]
            for alias in node.names:
                old=alias.name
                if old in defs or old=="*" or alias.asname:continue
                candidates=difflib.get_close_matches(old,defs,n=3,cutoff=.78)
                for new in candidates:
                    if old in used or new not in used:continue
                    if re.search(rb"\b"+re.escape(old.encode())+rb"\b",files[target]):continue
                    issues.append(dict(path=path,line=alias.lineno,col=alias.col_offset,
                        old=old,new=new,provider=target,definition=defs[new]))
    return dict(symbols=symbols,edges=edges,issues=issues,skipped=skipped,context=[p for _,p in sorted(ranked)[:12]])

def replace(files,edits):
    out=dict(files)
    for e in sorted(edits,key=lambda e:(e["path"],e["line"],e["col"]),reverse=True):
        path=e["path"]
        lines=out[path].splitlines(True)
        i=e["line"]-1
        a=e["col"]
        b=a+len(e["old"].encode())
        if lines[i][a:b]!=e["old"].encode():raise ValueError("Source drift")
        lines[i]=lines[i][:a]+e["new"].encode()+lines[i][b:]
        out[path]=b"".join(lines)
    return out

def worktree(before,after,guard=lambda:None):
    if set(before)!=set(after):raise ValueError("Path changes prohibited")
    if len({p.casefold() for p in before})!=len(before):raise ValueError("Path collision")
    guard()
    with tempfile.TemporaryDirectory(prefix="rsi-") as d:
        seed=Path(d)/"seed"
        seed.mkdir()
        tree=Path(d)/"candidate"
        git(seed,"init","-q")
        for name,data in before.items():
            validate(name)
            path=seed/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        git(seed,"add","-f","--",".")
        git(seed,"-c","user.name=RSI","-c","user.email=local@invalid","commit","-qm","Pinned source")
        git(seed,"worktree","add","-q","--detach",str(tree),"HEAD")
        guard()
        for name,data in after.items():
            if before[name]!=data:
                if (tree/name).read_bytes()!=before[name]:raise ValueError("Checkout drift")
                (tree/name).write_bytes(data)
        git(tree,"-c","core.whitespace=cr-at-eol","diff","--check")
        return git(tree,"diff","--no-ext-diff","--no-textconv","--binary","HEAD")

def apply(files,patch):
    with tempfile.TemporaryDirectory(prefix="grade-") as d:
        path=Path(d)
        for name,data in files.items():
            validate(name)
            p=path/name
            p.parent.mkdir(exist_ok=True,parents=True)
            p.write_bytes(data)
        (path/"edit.diff").write_bytes(patch)
        git(path,"apply","--whitespace=nowarn","edit.diff")
        return {p.relative_to(path).as_posix():p.read_bytes() for p in path.rglob("*") if p.is_file() and p.name!="edit.diff"}


class AttemptSeed:
    """Private, bounded Git object reuse for two alternatives in one action."""
    def __init__(self,folder,before,scope,guard):
        self.folder=folder
        self.seed=folder/"seed"
        self.original=dict(before)
        self.guard=guard
        self.used=0
        self._validate(before)
        self.guard()
        version=git(folder,"--version").decode().strip()
        import json
        self.key=sha(json.dumps(["seed/1",version,scope,{k:sha(v) for k,v in before.items()}],sort_keys=True).encode())
        self.seed.mkdir()
        git(self.seed,"init","-q")
        for name,data in before.items():
            path=self.seed/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        git(self.seed,"add","-f","--",".")
        git(self.seed,"-c","user.name=RSI","-c","user.email=local@invalid","commit","-qm","Pinned source")
        self.revision=git(self.seed,"rev-parse","HEAD").decode().strip()
        self.seal=self._inventory()

    def _validate(self,files):
        if (not 1<=len(files)<=24 or set(files)!=set(self.original)
            or sum(map(len,files.values()))>120000 or len({p.casefold() for p in files})!=len(files)):
            raise ValueError("Seed envelope")
        for p,v in files.items():
            validate(p)
            if type(v)!=bytes:raise ValueError("Non-byte content")

    def _inventory(self):
        if self.folder.resolve()!=self.folder or self.folder.is_junction():raise ValueError("Redirected seed")
        sealed={}
        size=0
        for p in self.folder.rglob("*"):
            st=p.lstat()
            if (getattr(st,"st_file_attributes",0)&1024 or p.is_symlink() or p.is_junction()
                or p.resolve()!=p or (p.is_file() and st.st_nlink!=1)):
                raise ValueError("Redirected seed member")
            if p.is_file():
                size+=st.st_size
                if size>8_000_000 or len(sealed)>=512:raise ValueError("Seed disk bound")
                sealed[p.relative_to(self.folder).as_posix()]=sha(p.read_bytes())
        self.bytes=size
        return sealed

    def patch(self,before,after):
        self.guard()
        self._validate(after)
        if before!=self.original or self.used>=2 or self._inventory()!=self.seal:
            raise ValueError("Stale or exhausted seed")
        self.used+=1
        tree=self.folder/("trial-"+str(self.used))
        git(self.seed,"worktree","add","-q","--detach",str(tree),self.revision)
        self.guard()
        current=self._inventory()
        def compare(data):
            observed={k.split("/",1)[1]:h for k,h in current.items() if k.startswith(tree.name+"/") and k!=tree.name+"/.git"}
            if observed!={k:sha(v) for k,v in data.items()}:raise ValueError("Unexpected checkout")
            for k,h in self.seal.items():
                if current.get(k)!=h:raise ValueError("Seed drift")
        compare(before)
        pointer=(tree/".git").read_text().strip()
        if pointer!="gitdir: "+(self.seed/".git"/"worktrees"/tree.name).as_posix():
            raise ValueError("Unexpected Git pointer")
        for path,data in after.items():
            if data!=before[path]:(tree/path).write_bytes(data)
        git(tree,"-c","core.whitespace=cr-at-eol","diff","--check")
        patch=git(tree,"diff","--no-ext-diff","--no-textconv","--binary",self.revision)
        self.guard()
        current=self._inventory()
        compare(after)
        self.seal=current
        return patch
