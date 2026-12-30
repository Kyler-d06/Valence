"""Read-only dependency witnesses. Incomplete or ambiguous bindings are never patch authority."""
import ast, re
from collections import defaultdict,deque
from pathlib import PurePosixPath
import repository as repo

def module_name(path,node):
    if isinstance(node,ast.Import):return ""
    prefix=node.module or ""
    if node.level:
        parts=path[:-3].split("/")
        if node.level>=len(parts):return None
        prefix=".".join([*parts[:-node.level],prefix]).rstrip(".")
    return prefix

def facts(path,data):
    """Immutable local observations. Binding to a provider is deliberately deferred."""
    tree=repo.parse(data)
    imports=[]
    uses=[]
    for n in ast.walk(tree):
        if isinstance(n,(ast.Import,ast.ImportFrom)):
            prefix=module_name(path,n) if isinstance(n,ast.ImportFrom) else False
            for alias in n.names:
                imports.append((n.lineno,prefix,n in tree.body,alias.name,alias.asname))
        if isinstance(n,ast.Constant) and isinstance(n.value,str) and re.fullmatch(r"[\w.-]{1,80}\.(?:json|toml|yaml|ini|csv)",n.value):
            uses.append((n.lineno,n.value,None))
        if isinstance(n,ast.Call):
            fn=n.func
            name=fn.id if isinstance(fn,ast.Name) else fn.attr if isinstance(fn,ast.Attribute) else ""
            binding=fn.value.id if isinstance(fn,ast.Attribute) and isinstance(fn.value,ast.Name) else name
            uses.append((n.lineno,name,binding))
    return tuple(imports),tuple(uses)


class SessionIndex:
    """One authorized batch. No disk persistence, global entries, judgments or AST references."""
    version="impact-facts/1"

    def __init__(self):
        self._entries={}
        self.hits=self.misses=self.size=0

    def stats(self):
        return dict(hits=self.hits,misses=self.misses,entries=len(self._entries),payload_bytes=self.size)

    def read(self,path,data):
        key=(self.version,path,repo.sha(data))
        if key in self._entries:
            self.hits+=1
            return self._entries[key]
        self.misses+=1
        result=facts(path,data)
        size=len(repr((key,result)).encode())
        if len(self._entries)<1200 and self.size+size<=6_000_000:
            self._entries[key]=result
            self.size+=size
        return result


def analyze(files,query,base,*,cache=None):
    # Index full module paths and unique suffixes for local source roots.
    modules=defaultdict(set)
    for path in files:
        bits=repo.module(path).split(".")
        for i in range(len(bits)):modules[".".join(bits[i:])].add(path)
    reverse=defaultdict(set)
    aliases=defaultdict(list)
    unresolved=[]
    unknown=[]
    calls=[]
    config=[]
    for path in base["symbols"]:
        imports,uses=cache.read(path,files[path]) if cache is not None else facts(path,files[path])
        local={}
        for line,prefix,top,name,alias in imports:
            if name in ("__import__", "import_module", "getattr", "importlib", "runpy", "builtins"):
                unknown.append([path,line,"dynamic binding "+name])
            if prefix is None:
                unknown.append([path,line,"relative escape"])
                continue
            target=name
            if prefix is not False:
                target=(prefix+"."+name).strip(".")
                if not modules.get(target):target=prefix
            providers=modules.get(target,set())
            if not providers:
                unknown.append([path,line,"unresolved "+target])
            if len(providers)>1:
                unresolved.append([path,line,target,len(providers)])
            if len(providers)!=1:continue
            provider=next(iter(providers))
            if path==provider:continue
            local[alias or name]=provider
            if name=="*" or not top:unknown.append([path,line,"conditional or star"])
            reverse[provider].add(path)
            aliases[provider].append(dict(caller=path,line=line,binding=alias or name,
                symbol=name,top_level=top))
        for line,name,binding in uses:
            if binding is None:
                config.append([path,line,name])
                continue
            if name in ("__import__","import_module","getattr","exec","eval","globals","locals","vars","setattr"):
                unknown.append([path,line,name])
            if binding in local:calls.append([path,line,binding,name,local[binding]])
    tokens=set(re.findall(r"[a-z0-9_]{3,}",query.lower()))-{"the","and","test","tests","map","repository","show","impact","project"}
    def score(path):
        words=set(re.findall(r"[a-z0-9_]+",PurePosixPath(path).stem.lower()))
        defs={key.lower() for key in base["symbols"][path]}
        return 6*len(tokens&words)+4*len(tokens&defs)+len(tokens&set("_".join(words|defs).split("_")))
    scores={path:score(path) for path in base["symbols"]}
    focus=sorted((p for p,v in scores.items() if v),key=lambda p:(-scores[p],p))[:5] or base["context"][:5]
    chains={p:[p] for p in focus}
    queue=deque(focus)
    while queue:
        dep=queue.popleft()
        for caller in sorted(reverse[dep]):
            if caller not in chains:
                chains[caller]=chains[dep]+[caller]
                queue.append(caller)
    tests={p:c for p,c in chains.items() if re.search(r"(^|/)tests?[/_]|_test\.py$",p)}
    packed=[]
    remaining=6000
    for p in dict.fromkeys(focus+list(tests)+list(chains)):
        item=dict(path=p,sha=repo.sha(files[p]),symbols=[list(pair) for pair in list(base["symbols"][p].items())[:10]],chain=chains[p])
        size=len(str(item).encode())
        if size>remaining:continue
        packed.append(item)
        remaining-=size
    broad=bool(unknown or unresolved or base["skipped"])
    return dict(focus=focus,affected=sorted(chains),tests=tests,context=packed,
        callsites=[x for x in calls if x[-1] in chains][:120],config=[x for x in config if x[0] in chains][:30],
        unknown=unknown[:40],unknown_count=len(unknown),scope="review all tests" if broad else "selected candidates",
        inspect_tests=sorted(p for p in files if re.search(r"(^|/)tests?[/_]|_test\.py$",p)) if broad else sorted(tests),
        bindings={p:aliases[p][:30] for p in focus},ambiguous=unresolved[:30],ambiguities=len(unresolved),
        edges=sum(map(len,reverse.values())),fallback=not any(scores.values()))


def migration(files, target, old, new):
    """Close over imports of a module or one of its exported names.

    An export is a dotted expression relative to the importing module. A
    symbol import preserves its local spelling. A module binding still
    requires rewriting the terminal attribute at every forwarding call.
    """
    modules = defaultdict(set)
    for path in files:
        bits = repo.module(path).split(".")
        for i in range(len(bits)):
            modules[".".join(bits[i:])].add(path)
    if len(modules[repo.module(target)]) != 1:
        raise ValueError("Duplicate provider")
    incoming = defaultdict(list)
    trees = {}
    suspect = {}
    for path, data in files.items():
        tree = trees[path] = repo.parse(data)
        if path == target:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in (old, new):
                suspect[path] = node.lineno
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            for alias in node.names:
                symbol = ""
                module = alias.name
                if isinstance(node, ast.ImportFrom):
                    package = module_name(path, node)
                    if not package or alias.name == "*":
                        raise ValueError(f"Unresolved import {path}:{node.lineno}")
                    module = package + "." + alias.name
                    if module not in modules:
                        module, symbol = package, alias.name
                    if alias.name in (old, new):
                        suspect[path] = node.lineno
                choices = modules.get(module, set())
                if len(choices) > 1:
                    raise ValueError(f"Ambiguous module {module} at {path}:{node.lineno}")
                if choices:
                    origin = next(iter(choices))
                    incoming[origin].append((path, node, symbol, alias.asname or alias.name, module))
    queue = deque([(target, old, True)])
    bindings = {}
    while queue:
        origin, exported, via_provider = queue.popleft()
        for path, node, symbol, local, module in incoming[origin]:
            if symbol and exported.split(".")[0] != symbol:
                continue
            if path in bindings or path == target:
                raise ValueError(f"Conflicting or cyclic bindings at {path}:{node.lineno}")
            body = trees[path].body
            if node is not body[0] or len(node.names) != 1:
                raise ValueError(f"Conditional or multiple imports at {path}:{node.lineno}")
            suffix = exported[len(symbol):] if symbol else "." + exported
            expression = local + suffix
            direct = via_provider and not suffix
            style = "symbol" if direct else "qualified" if via_provider and len(body)>1 else "witness"
            if (repo.module(path) + "." + local) in modules:
                raise ValueError(f"Export conflicts with submodule {path}:{node.lineno}")
            root = local.split(".")[0]
            declared=set()
            for fn in body[1:]:
                if isinstance(fn,ast.FunctionDef) and len(fn.args.args)==1:
                    name=fn.name
                    if root in (name,fn.args.args[0].arg):
                        raise ValueError(f"Shadowed caller {path}:{fn.lineno}")
                elif (isinstance(fn,ast.Assign) and len(fn.targets)==1
                      and isinstance(fn.targets[0],ast.Name) and isinstance(fn.value,ast.Call)):
                    name=fn.targets[0].id
                    call=fn.value
                    operands=call.args+[k.value for k in call.keywords]
                    if (root==name or len(operands)!=1 or any(k.arg is None for k in call.keywords)
                        or not isinstance(operands[0],ast.Constant)
                        or type(operands[0].value) not in (str,int,bool,type(None))):
                        raise ValueError(f"Unsupported literal consumer {path}:{fn.lineno}")
                else:
                    raise ValueError(f"Unsupported consumer {path}:{fn.lineno}")
                if name in declared:
                    raise ValueError(f"Duplicate caller binding {path}:{fn.lineno}")
                declared.add(name)
            bindings[path] = dict(origin=origin, module=module, symbol=symbol, local=local,
                                  expression=expression, style=style, line=node.lineno)
            if len(bindings)>23:
                raise ValueError("Too many bindings")
            queue.append((path, expression, via_provider and not direct))
    for path, line in suspect.items():
        if path not in bindings:
            raise ValueError(f"Unresolved API use {path}:{line}")
    # Importing a package can run its initializer first. Reject unmodeled
    # rebinding of the provider or dynamic package attributes.
    for path, tree in trees.items():
        if path.endswith("/__init__.py") and tree.body and path not in bindings:
            if any(p.startswith(path[:-11]) for p in [target, *bindings]):
                raise ValueError(f"Unresolved package initialization {path}")
    return dict(sorted(bindings.items()))


def intake(root, revision, files, result):
    """Read only names and object IDs for build manifests, never their contents."""
    manifest = []
    names = {"pyproject.toml", "setup.cfg", "setup.py", "tox.ini", "requirements.txt",
             "pytest.ini", "poetry.lock", "uv.lock", "package.json", "package-lock.json"}
    for record in repo.git(root, "ls-tree", "-rz", revision).split(b"\0"):
        if not record:continue
        info, raw = record.split(b"\t",1)
        path = raw.decode("utf8", errors="replace")
        if PurePosixPath(path).name.lower() in names:
            manifest.append(dict(path=path, blob=info.split()[-1].decode()))
    selected = [item["path"] for item in result["context"]]
    hints = []
    for path in selected:
        for i,line in enumerate(files[path].splitlines(),1):
            if b"__main__" in line or b"ArgumentParser(" in line:
                hints.append([path,i])
    return dict(manifests=manifest[:32], manifest_count=len(manifest),cli_hints=hints[:32],
                selected_bytes=sum(len(files[p]) for p in selected), scanned_bytes=sum(map(len,files.values())),
                candidates=selected, revision=revision,
                hypotheses=["Definition differs from expected behavior", "Caller binds a different implementation"],
                next_check="Compare a failing input at the provider and the first affected caller. Require a behavior contract before editing.")
